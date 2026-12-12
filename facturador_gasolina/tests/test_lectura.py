import asyncio
import io

from PIL import Image

from app import extractor
from app.textos import a_numero, contiene_rfc, en_alertas, linea_nueva, total_en
from app.cadenas import detectar
from app.modelos import Ticket

LINK = "HTTP://BR.GASOLINAMEXICO.MX/FACTURACION_GALCDMX/DEFAULTAPP.ASPX?CODEBAR=1234567890123&SIIC=0000123456"


def test_link_del_ticket():
    t = extractor.desde_texto(LINK)
    assert (t.codigo, t.siic, t.origen) == ("1234567890123", "0000123456", "link")
    assert detectar(t).clave == "gal"


def test_link_en_minusculas_y_con_texto_alrededor():
    t = extractor.desde_texto(f"mira: {LINK.lower()}.")
    assert (t.codigo, t.siic) == ("1234567890123", "0000123456")


def test_codigo_escrito_a_mano():
    assert extractor.desde_texto("1234567890123").codigo == "1234567890123"
    t = extractor.desde_texto("1234567890123 0000123456")
    assert (t.codigo, t.siic) == ("1234567890123", "0000123456")
    assert extractor.desde_texto("1234 5678 90123").codigo == "1234567890123"
    assert extractor.desde_texto("hola") is None


def test_codigo_sin_link_usa_la_cadena_predeterminada():
    assert detectar(Ticket(codigo="1234567890123"), "gal").clave == "gal"
    assert detectar(Ticket(codigo="1", url="https://otra-gasolinera.mx/f?codebar=1"), "gal") is None


def test_numeros_y_textos():
    assert a_numero("$915.60") == 915.6
    assert a_numero("1,234.50") == 1234.5
    assert a_numero("915,60") == 915.6
    assert total_en("Total $915.60", 915.6)
    assert total_en("Importe 1,234.50 MXN", 1234.5)
    assert not total_en("Total 1915.60", 915.6)
    assert contiene_rfc("RFC: aaa-010101-aaa", "AAA010101AAA")
    assert not contiene_rfc("RFC: BBB010101BBB", "AAA010101AAA")
    assert linea_nueva(extractor.re.compile("error", 2), "Hola\nError: no existe", "Hola") == "Error: no existe"
    assert linea_nueva(extractor.re.compile("error", 2), "Error viejo", "Error viejo") is None
    assert en_alertas(extractor.re.compile("exito"), [("confirm", "exito?"), ("alert", "exito!")]) == "exito!"


def test_lectura_con_vision_completa_el_ticket():
    lectura = {
        "url_facturacion": "http://br.gasolinamexico.mx/FACTURACION_GALCDM X/DEFAULTAPP.ASPX?CODEBAR=1234567890123&SIIC=0000123456",
        "codigo_facturacion": "1234567890123",
        "siic": "",
        "total": "915.60",
        "fecha": "2026-12-11",
        "estacion": "ESTACION DE PRUEBA SA DE CV",
    }
    t, notas = extractor.ticket_de_vision(lectura)
    assert (t.codigo, t.siic, t.total, t.fecha) == ("1234567890123", "0000123456", 915.6, "2026-12-11")
    assert detectar(t).clave == "gal" and notas == []


def test_qr_en_foto(monkeypatch):
    import zxingcpp

    # Un QR con el link del ticket, como el que trae el ticket impreso
    qr = zxingcpp.create_barcode(LINK, zxingcpp.BarcodeFormat.QRCode).to_image(scale=6)
    lienzo = Image.new("L", (1200, 1600), 255)
    lienzo.paste(Image.fromarray(qr) if not isinstance(qr, Image.Image) else qr, (300, 500))
    salida = io.BytesIO()
    lienzo.save(salida, "JPEG")

    # Sin API key: solo QR
    t, notas = asyncio.run(extractor.desde_imagen(salida.getvalue(), None, "x"))
    assert (t.codigo, t.siic, t.origen) == ("1234567890123", "0000123456", "QR")

    # Con API key: el QR manda el código y la visión agrega total y fecha
    async def falsa_vision(datos, api_key, modelo):
        return {"url_facturacion": "", "codigo_facturacion": "1234567890123", "siic": "",
                "total": "915.60", "fecha": "2026-12-11", "estacion": ""}

    monkeypatch.setattr(extractor, "leer_con_vision", falsa_vision)
    t, notas = asyncio.run(extractor.desde_imagen(salida.getvalue(), "clave", "x"))
    assert (t.codigo, t.total, t.origen) == ("1234567890123", 915.6, "QR") and notas == []
