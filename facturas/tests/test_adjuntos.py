import io
import zipfile

from muestras import RFC_EMPRESA, cfdi, correo, zip_cifrado, zip_con

from facturas import adjuntos


def test_toma_el_xml_e_ignora_el_pdf():
    msg = correo([("F123.xml", cfdi(), "application/xml"), ("F123.pdf", b"%PDF-1.4 x", "application/pdf")])
    rev = adjuntos.revisar_correo(msg)
    assert len(rev.xmls) == 1 and rev.xmls[0][1].startswith(b"<?xml") and rev.peligrosos == []


def test_xml_dentro_de_zip():
    msg = correo([("facturas.zip", zip_con([("a.xml", cfdi()), ("a.pdf", b"%PDF")]), "application/zip")])
    rev = adjuntos.revisar_correo(msg)
    assert len(rev.xmls) == 1 and "a.xml" in rev.xmls[0][0]


def test_el_cuerpo_html_no_es_adjunto_peligroso():
    rev = adjuntos.revisar_correo(correo())
    assert rev.peligrosos == [] and rev.xmls == []


def test_adjuntos_peligrosos():
    msg = correo([("factura.pdf.exe", b"MZ", "application/octet-stream"),
                  ("ver factura.html", b"<html>", "text/html"),
                  ("todo.zip", zip_con([("leeme.js", b"x"), ("f.xml", cfdi())]), "application/zip")])
    rev = adjuntos.revisar_correo(msg)
    texto = " ".join(rev.peligrosos)
    assert "programa de Windows" in texto and "página web" in texto and "script" in texto
    assert "factura[.]pdf[.]exe" in texto       # sin puntos que Telegram vuelva liga
    assert len(rev.xmls) == 1                   # el XML del ZIP se revisa igual (y lo valida el SAT)


def test_zip_con_rutas_raras_no_importa_el_nombre():
    rev = adjuntos.revisar_zip(zip_con([("../../../etc/passwd.xml", cfdi())]), "x.zip")
    assert len(rev.xmls) == 1   # el nombre solo va al registro; nunca se usa para guardar


def test_zip_que_descomprime_demasiado():
    grande = b"<a>" + b" " * (4 * 1024 * 1024) + b"</a>"
    rev = adjuntos.revisar_zip(zip_con([(f"{i}.xml", grande) for i in range(8)]), "bomba.zip")
    assert len(rev.xmls) < 8 and any("demasiado" in n for n in rev.notas)


def test_xml_enorme_dentro_de_zip():
    rev = adjuntos.revisar_zip(zip_con([("a.xml", b" " * (adjuntos.MAX_XML + 1))]), "z.zip")
    assert rev.xmls == [] and any("grande" in n for n in rev.notas)


def test_zip_dentro_de_zip_no_se_abre():
    rev = adjuntos.revisar_zip(zip_con([("otro.zip", zip_con([("a.xml", cfdi())]))]), "z.zip")
    assert rev.xmls == [] and any("otro ZIP" in n for n in rev.notas)


def test_demasiados_archivos_en_el_zip():
    rev = adjuntos.revisar_zip(zip_con([(f"{i}.txt", b"x") for i in range(80)]), "z.zip")
    assert any("solo reviso" in n for n in rev.notas)


def test_xml_con_contrasena_no_se_puede_leer():
    datos = bytearray(zip_con([("a.xml", cfdi())]))
    # marca la entrada como cifrada (bit 0 de las banderas) en el encabezado local y en el directorio central
    datos[6] |= 1
    i = datos.find(b"PK\x01\x02")
    datos[i + 8] |= 1
    rev = adjuntos.revisar_zip(bytes(datos), "z.zip")
    assert rev.xmls == [] and any("contraseña" in n for n in rev.notas)


def test_zip_danado():
    rev = adjuntos.revisar_zip(b"PK\x03\x04 esto no es un zip", "roto.zip")
    assert rev.xmls == [] and any("dañado" in n for n in rev.notas)


def test_extension():
    assert adjuntos.extension("A.XML") == "xml" and adjuntos.extension("factura.pdf.exe") == "exe"
    assert adjuntos.extension("sin_extension") == "" and adjuntos.extension("raro.exe. ") == "exe"
    assert zipfile.is_zipfile(io.BytesIO(zip_con([("a", b"b")])))


CLAVES = [RFC_EMPRESA, RFC_EMPRESA.lower()]


def test_zip_con_contrasena_rfc_se_abre():   # así manda Telcel sus facturas
    datos = zip_cifrado([("a.xml", cfdi()), ("a.pdf", b"%PDF-1.4")], RFC_EMPRESA)
    assert adjuntos.revisar_zip(datos, "z.zip").xmls == []          # sin claves no se puede
    rev = adjuntos.revisar_zip(datos, "telcel.zip", CLAVES)
    assert [x for _, x in rev.xmls] == [cfdi()] and rev.notas == []


def test_zip_con_rfc_en_minusculas():
    rev = adjuntos.revisar_zip(zip_cifrado([("a.xml", cfdi())], RFC_EMPRESA.lower()), "z.zip", CLAVES)
    assert [x for _, x in rev.xmls] == [cfdi()]


def test_zip_aes_con_rfc():
    rev = adjuntos.revisar_zip(zip_cifrado([("a.xml", cfdi())], RFC_EMPRESA, aes=True), "z.zip", CLAVES)
    assert [x for _, x in rev.xmls] == [cfdi()] and rev.notas == []


def test_zip_con_otra_contrasena():
    for aes, tipo in ((False, "ZipCrypto"), (True, "AES")):
        rev = adjuntos.revisar_zip(zip_cifrado([("a.xml", cfdi())], "otra-clave-1234", aes=aes), "banco.zip", CLAVES)
        assert rev.xmls == []
        assert rev.notas == [f"XML con contraseña dentro de banco[.]zip: no abrió con tus RFC (cifrado {tipo})"]


def test_correo_con_zip_cifrado():
    msg = correo([("factura.zip", zip_cifrado([("F.xml", cfdi())], RFC_EMPRESA), "application/zip")])
    assert [x for _, x in adjuntos.revisar_correo(msg, CLAVES).xmls] == [cfdi()]
    assert adjuntos.revisar_correo(msg).xmls == []
