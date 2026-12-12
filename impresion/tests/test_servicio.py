"""El servicio completo con piezas falsas: Telegram, botones, seguimiento de trabajos y Nextcloud."""
import json

import pytest

from conftest import GRUPO, HAY_PDFINFO, LALO, TEMA, archivo_tg, boton
from impresion.config import Lugar
from impresion.cups import ErrorCups
from impresion.ha import ErrorHa
from muestras import jpg, pdf, png

pytestmark = pytest.mark.skipif(not HAY_PDFINFO, reason="falta pdfinfo (poppler-utils)")


def imprimir_tg(mundo, datos=None, **kw):
    d = archivo_tg(mundo, datos if datos is not None else pdf(3), **kw)
    mundo.srv.procesar("archivo", d)
    return d


# ---------------------------------------------------------------- Telegram
def test_pdf_con_opciones(mundo):
    d = imprimir_tg(mundo, pdf(3), nombre="Contrato final.pdf", texto="bn doble cara 2 copias")
    t = mundo.cups.ultimo()
    assert t["opciones"] == {"media": "na_letter_8.5x11in", "sides": "two-sided-long-edge",
                             "print-color-mode": "monochrome"}
    assert t["copias"] == 2 and t["titulo"] == "Contrato final"
    assert t["datos"].startswith(b"%PDF") and t["datos"] != pdf(3)   # la copia en gris
    numero, m = mundo.ha.ultimo()
    assert m["texto"] == "🖨️ Imprimiendo «Contrato final» — 3 págs · blanco y negro · doble cara · 2 copias"
    assert m["responder_a"] == d["id"] and m["tema"] == TEMA and not m["sonido"]
    assert m["botones"][0][1].startswith("/impr_cancelar ")
    assert list(mundo.carpeta.iterdir()) == []            # el archivo bajado ya se borró

    mundo.cups.ultimo()["estado"] = 9
    mundo.srv.seguir()
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"] == \
        "✅ Impreso «Contrato final» — 3 págs · blanco y negro · doble cara · 2 copias"
    assert mundo.ha.mensajes[(GRUPO, numero)]["botones"] == []
    assert mundo.estado.d["trabajos"] == {}


def test_foto_sin_nombre(mundo):
    imprimir_tg(mundo, jpg(), mime="image/jpeg")
    t = mundo.cups.ultimo()
    assert t["opciones"]["print-scaling"] == "fit" and "page-ranges" not in t["opciones"]
    assert t["datos"].startswith(b"%PDF")               # la foto va como una hoja PDF
    assert mundo.ha.ultimo()[1]["texto"] == "🖨️ Imprimiendo la foto — 1 hoja · color"
    assert list(mundo.carpeta.iterdir()) == []            # ni la foto ni el PDF se quedan


def test_rango_en_blanco_y_negro(mundo, tmp_path):
    imprimir_tg(mundo, pdf(6), nombre="a.pdf", texto="bn págs 2-3,5")
    t = mundo.cups.ultimo()
    assert "page-ranges" not in t["opciones"]           # el PDF en gris ya trae solo esas páginas
    copia = tmp_path / "copia.pdf"
    copia.write_bytes(t["datos"])
    from impresion.archivos import paginas_pdf
    assert paginas_pdf(str(copia)) == 3


def test_el_comentario_vale_solo_para_su_archivo(mundo):
    """Mandados uno tras otro, el segundo no hereda «bn» ni las páginas del primero."""
    imprimir_tg(mundo, pdf(5), nombre="a.pdf", texto="bn págs 2-3")
    imprimir_tg(mundo, png(), nombre="b.png", mime="image/png")
    imprimir_tg(mundo, pdf(1), nombre="c.pdf")
    colores = [t["opciones"]["print-color-mode"] for t in mundo.cups.trabajos.values()]
    assert colores == ["monochrome", "color", "color"]
    assert [t["opciones"].get("page-ranges") for t in mundo.cups.trabajos.values()] == [None, None, None]


def test_solo_lalo_y_solo_el_tema(mundo):
    imprimir_tg(mundo, usuario=111)                      # otro usuario en el tema
    imprimir_tg(mundo, tema=98)                          # Lalo en otro tema del grupo
    imprimir_tg(mundo, chat=LALO, tema=None)             # Lalo en su chat privado (no configurado)
    assert mundo.cups.trabajos == {} and mundo.ha.visibles() == []


def test_chat_privado_si_esta_configurado(mundo):
    mundo.servicio(lugares=[Lugar(LALO)])
    imprimir_tg(mundo, chat=LALO, tema=None)
    assert len(mundo.cups.trabajos) == 1
    assert mundo.ha.ultimo()[1]["tema"] is None


def test_mismo_mensaje_dos_veces(mundo):
    d = archivo_tg(mundo, pdf(1))
    mundo.srv.procesar("archivo", d)
    mundo.srv.procesar("archivo", d)
    assert len(mundo.cups.trabajos) == 1


@pytest.mark.parametrize("datos, nombre, mime, esperado", [
    (b"PK\x03\x04 docx", "Tabla.xlsx", "application/vnd.ms-excel", "solo imprimo PDF, JPG y PNG"),
    (pdf(1), "foto.jpg", "image/jpeg", "dice ser JPG pero por dentro es PDF"),
    (b"%PDF-1.4\nbasura\n", "malo.pdf", "application/pdf", "no pude"),
])
def test_rechazos(mundo, datos, nombre, mime, esperado):
    imprimir_tg(mundo, datos, nombre=nombre, mime=mime)
    assert mundo.cups.trabajos == {}
    texto = mundo.ha.ultimo()[1]["texto"]
    assert texto.startswith("❌ No imprimí «") and esperado in texto


def test_muy_pesado(mundo):
    d = archivo_tg(mundo, pdf(1), nombre="a.pdf")
    d["file_size"] = 25 * 1024 * 1024
    mundo.srv.procesar("archivo", d)
    assert "pesa 25.0 MB y el máximo es 20 MB" in mundo.ha.ultimo()[1]["texto"]


def test_paginas_que_no_existen(mundo):
    imprimir_tg(mundo, pdf(3), nombre="a.pdf", texto="pag 5")
    assert mundo.cups.trabajos == {}
    assert "pediste la página 5 y el documento tiene 3" in mundo.ha.ultimo()[1]["texto"]


def test_no_se_pudo_bajar(mundo):
    d = archivo_tg(mundo, pdf(1), nombre="a.pdf")
    del mundo.ha.archivos[d["file_id"]]
    mundo.srv.procesar("archivo", d)
    assert mundo.ha.ultimo()[1]["texto"] == "❌ No pude bajar «a» de Telegram; vuelve a mandarlo en un rato."


def test_impresora_desconocida_y_apagada(mundo):
    mundo.cups.cola_ok = False
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    assert "la impresora no responde y todavía no la conozco" in mundo.ha.ultimo()[1]["texto"]


def test_cups_no_lo_acepta(mundo):
    mundo.cups.falla_enviar = ErrorCups("lp: Unsupported document-format")
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    assert mundo.ha.ultimo()[1]["texto"] == "❌ No imprimí «a»: la cola de impresión no lo aceptó."


def test_telegram_caido_no_rompe(mundo):
    d = archivo_tg(mundo, pdf(1), nombre="a.pdf")
    mundo.ha.falla = ErrorHa("sin red")
    mundo.srv.procesar("archivo", d)        # no truena
    assert mundo.cups.trabajos == {}


# ---------------------------------------------------------------- muchas páginas y botones
def test_muchas_paginas_pregunta_y_si(mundo):
    imprimir_tg(mundo, pdf(15), nombre="Tesis.pdf", texto="2 copias")
    assert mundo.cups.trabajos == {}
    numero, m = mundo.ha.ultimo()
    assert m["texto"] == ("📄 «Tesis» son 15 páginas × 2 copias = 30 páginas. ¿Lo imprimo? — "
                          "15 págs · color · una cara · 2 copias")
    assert [b[0] for b in m["botones"]] == ["🖨️ Sí, 30 págs", "No"]
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 0)))
    t = mundo.cups.ultimo()
    assert t["copias"] == 2 and t["datos"] == pdf(15)
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"].startswith("🖨️ Imprimiendo «Tesis» — 15 págs")
    assert mundo.estado.d["espera"] == {}
    # el mismo botón otra vez ya no hace nada
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 0), cb="cb2"))
    assert len(mundo.cups.trabajos) == 1


def test_muchas_paginas_no(mundo):
    imprimir_tg(mundo, pdf(25), nombre="Tesis.pdf")
    numero, _ = mundo.ha.ultimo()
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 1)))
    assert mundo.cups.trabajos == {}
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"] == "🚫 No imprimí «Tesis»."


def test_rango_dentro_del_limite_no_pregunta(mundo):
    imprimir_tg(mundo, pdf(40), nombre="Libro.pdf", texto="páginas 3-5")
    assert mundo.cups.ultimo()["opciones"]["page-ranges"] == "3-5"
    assert "págs 3-5 de 40" in mundo.ha.ultimo()[1]["texto"]


def test_boton_de_otro(mundo):
    imprimir_tg(mundo, pdf(25), nombre="Tesis.pdf")
    numero, _ = mundo.ha.ultimo()
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 0), usuario=111))
    assert mundo.cups.trabajos == {}
    assert mundo.ha.botones_contestados[-1][1] == "Este botón no es para ti."


def test_la_pregunta_caduca(mundo):
    imprimir_tg(mundo, pdf(25), nombre="Tesis.pdf")
    numero, _ = mundo.ha.ultimo()
    mundo.reloj.avanzar(25 * 3600)
    mundo.srv.seguir()
    assert mundo.estado.d["espera"] == {}
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"].startswith("⌛ Ya no esperé más: no imprimí «Tesis»")


def test_la_pregunta_sobrevive_un_reinicio(mundo):
    imprimir_tg(mundo, pdf(25), nombre="Tesis.pdf")
    numero, _ = mundo.ha.ultimo()
    mundo.servicio()                                      # se reinicia el add-on
    mundo.srv.arrancar()
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 0)))
    assert mundo.cups.ultimo()["datos"] == pdf(25)


# ---------------------------------------------------------------- seguimiento
def test_cancelar(mundo):
    imprimir_tg(mundo, pdf(2), nombre="a.pdf")
    numero, _ = mundo.ha.ultimo()
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 0)))
    assert mundo.cups.cancelados == [1]
    mundo.srv.seguir()
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"] == "🚫 Cancelado «a»."
    assert mundo.estado.d["trabajos"] == {}


def test_sin_papel_avisa_una_vez_y_luego_sale(mundo):
    imprimir_tg(mundo, pdf(2), nombre="a.pdf")
    primero, _ = mundo.ha.ultimo()
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["media-empty-error", "marker-supply-low-warning"]
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[0] == primero                 # todavía no: tiene que durar 20 s
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    aviso, m = mundo.ha.ultimo()
    assert m["texto"] == "⏳ «a» está esperando: la impresora no tiene papel. Si en 30 min no sale, lo cancelo."
    assert m["sonido"] and m["botones"][0][1].startswith("/impr_cancelar ")
    assert mundo.ha.mensajes[(GRUPO, primero)]["borrado"]
    mundo.reloj.avanzar(60)
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[0] == aviso                   # no repite
    mundo.cups.razones_cola = []
    mundo.cups.ultimo()["estado"] = 9
    mundo.srv.seguir()
    final, m = mundo.ha.ultimo()
    assert m["texto"].startswith("✅ Impreso «a»") and m["sonido"] and mundo.ha.mensajes[(GRUPO, aviso)]["borrado"]


def test_apagada_mucho_tiempo_se_cancela(mundo):
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["connecting-to-device"]
    for _ in range(4):
        mundo.reloj.avanzar(10 * 60)
        mundo.srv.seguir()
    assert mundo.cups.cancelados == [1]
    mundo.srv.seguir()
    m = mundo.ha.ultimo()[1]
    assert m["texto"] == "❌ No se imprimió «a»: la impresora no lo sacó en 30 min y lo cancelé."
    assert m["sonido"]


def test_apagada_aunque_cups_no_lo_diga(mundo):
    """Con la impresora apagada, CUPS deja el trabajo «imprimiendo» sin ninguna razón: se le pregunta a ella."""
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.apagada = True
    mundo.srv.seguir()
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()                    # ya pasaron 20 s: le pregunta y no contesta
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[1]["texto"].startswith("⏳ «a» está esperando: la impresora no responde")
    mundo.reloj.avanzar(31 * 60)
    mundo.srv.seguir()
    assert mundo.cups.cancelados == [1]


def test_imprimiendo_largo_no_se_cancela(mundo):
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.reloj.avanzar(45 * 60)
    mundo.srv.seguir()
    assert mundo.cups.cancelados == []


def test_fallo_de_conversion(mundo):
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    t = mundo.cups.ultimo()
    t["estado"], t["razones"] = 8, ["document-format-error"]
    mundo.srv.seguir()
    m = mundo.ha.ultimo()[1]
    assert m["texto"] == "❌ No se imprimió «a»: no pude convertir el archivo para la impresora." and m["sonido"]


def test_reinicio_con_trabajo_a_medias(mundo):
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")
    mundo.servicio()
    mundo.srv.arrancar()
    assert mundo.estado.d["trabajos"] == {}
    assert mundo.ha.ultimo()[1]["texto"].startswith("⚠️ No sé si se imprimió completo «a»: perdí la cuenta")
    guardado = json.load(open(mundo.estado_ruta, encoding="utf-8"))
    assert guardado["trabajos"] == {}


def test_cups_que_no_contesta(mundo):
    from impresion.ipp import ErrorIpp
    imprimir_tg(mundo, pdf(1), nombre="a.pdf")

    def no_contesta(numero):
        raise ErrorIpp("Connection refused")
    mundo.cups.estado_trabajo = no_contesta
    for _ in range(99):
        mundo.srv.seguir()
    assert mundo.srv.hay_trabajos()
    mundo.srv.seguir()
    assert not mundo.srv.hay_trabajos()
    assert mundo.ha.ultimo()[1]["texto"].startswith("⚠️ No sé si se imprimió completo «a»")


def test_arranque_borra_restos(mundo):
    (mundo.carpeta / "tg_viejo.pdf").write_bytes(b"x")
    (mundo.carpeta / "otro.txt").write_bytes(b"x")
    mundo.srv.arrancar()
    assert [p.name for p in mundo.carpeta.iterdir()] == ["otro.txt"]


# ---------------------------------------------------------------- simulación
def test_simulacion_telegram(mundo):
    mundo.servicio(simular=True)
    imprimir_tg(mundo, pdf(3), nombre="a.pdf", texto="bn")
    assert mundo.cups.trabajos == {}
    assert mundo.ha.ultimo()[1]["texto"] == ("🧪 Simulación: imprimiría «a» — 3 págs · blanco y negro · una cara. "
                                             "No mandé nada a la impresora.")
    imprimir_tg(mundo, pdf(30), nombre="b.pdf")
    numero, m = mundo.ha.ultimo()
    assert m["texto"].startswith("🧪 Simulación: 📄 «b» son 30 páginas")
    mundo.srv.procesar("boton", boton(mundo.ha.boton(numero, 0)))
    assert mundo.cups.trabajos == {}
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"].startswith("🧪 Simulación: imprimiría «b» — 30 págs")


# ---------------------------------------------------------------- Nextcloud
def test_nextcloud_imprime_y_mueve(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Contrato [bn].pdf", pdf(2))
    mundo.srv.revisar_nextcloud()
    t = mundo.cups.ultimo()
    assert t["opciones"]["print-color-mode"] == "monochrome" and t["titulo"] == "Contrato"
    assert mundo.nc.nombres("Imprimir") == []
    assert mundo.nc.nombres("Imprimir/Impresos") == ["2025-12-12 10.00 Contrato [bn].pdf"]
    numero, m = mundo.ha.ultimo()
    assert m["texto"].startswith("🖨️ Imprimiendo «Contrato» (de Nextcloud) — 2 págs · blanco y negro")
    assert m["tema"] == TEMA and m["responder_a"] is None
    t["estado"] = 9
    mundo.srv.seguir()
    assert mundo.ha.mensajes[(GRUPO, numero)]["texto"].startswith("✅ Impreso «Contrato» (de Nextcloud)")
    mundo.srv.revisar_nextcloud()
    assert len(mundo.cups.trabajos) == 1                  # no lo vuelve a imprimir


def test_nextcloud_espera_a_que_termine_de_subir(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("a.pdf", pdf(1), modificado=mundo.reloj() - 5)
    mundo.srv.revisar_nextcloud()
    assert mundo.cups.trabajos == {}
    mundo.reloj.avanzar(20)
    mundo.srv.revisar_nextcloud()
    assert len(mundo.cups.trabajos) == 1


def test_nextcloud_rechaza_y_aparta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Notas.docx", b"PK\x03\x04 docx")
    mundo.nc.poner(".oculto.pdf", pdf(1))
    mundo.nc.poner("subiendo.pdf.part", pdf(1))
    mundo.srv.revisar_nextcloud()
    assert mundo.cups.trabajos == {}
    assert mundo.nc.nombres("Imprimir/No impresos") == ["Notas.docx"]
    assert mundo.nc.nombres("Imprimir") == [".oculto.pdf", "subiendo.pdf.part"]
    assert mundo.ha.ultimo()[1]["texto"].endswith("Lo dejé en «Imprimir/No impresos».")


def test_nextcloud_muchas_paginas(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Tesis.pdf", pdf(30))
    mundo.nc.poner("Otra.pdf", pdf(30))
    mundo.srv.revisar_nextcloud()
    assert mundo.nc.nombres("Imprimir/En espera") == ["Otra.pdf", "Tesis.pdf"]
    preguntas = [(n, m) for (_, n), m in mundo.ha.mensajes.items() if "¿Lo imprimo?" in m["texto"]]
    (n_otra, _), (n_tesis, _) = sorted(preguntas, key=lambda x: x[1]["texto"])
    mundo.srv.procesar("boton", boton(mundo.ha.boton(n_tesis, 0)))
    assert mundo.cups.ultimo()["datos"] == pdf(30)
    assert mundo.nc.nombres("Imprimir/Impresos") == ["2025-12-12 10.00 Tesis.pdf"]
    mundo.srv.procesar("boton", boton(mundo.ha.boton(n_otra, 1), cb="cb2"))
    assert mundo.nc.nombres("Imprimir/No impresos") == ["Otra.pdf"]
    assert mundo.nc.nombres("Imprimir/En espera") == []


def test_nextcloud_falla_y_aparta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    t = mundo.cups.ultimo()
    t["estado"], t["razones"] = 8, ["job-aborted-by-system"]
    mundo.srv.seguir()
    assert mundo.nc.nombres("Imprimir/Impresos") == []
    assert mundo.nc.nombres("Imprimir/No impresos") == ["2025-12-12 10.00 a.pdf"]
    assert mundo.ha.ultimo()[1]["texto"].endswith("Lo dejé en «Imprimir/No impresos».")


def test_nextcloud_mismo_nombre(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("2025-12-12 10.00 a.pdf", b"viejo", carpeta="Imprimir/Impresos")
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    assert mundo.nc.nombres("Imprimir/Impresos") == ["2025-12-12 10.00 a (2).pdf", "2025-12-12 10.00 a.pdf"]


def test_nextcloud_sin_carpeta_avisa_una_vez_al_dia(mundo):
    mundo.servicio(con_nc=True)
    del mundo.nc.carpetas["Imprimir"]
    for _ in range(3):
        mundo.srv.revisar_nextcloud()
    avisos = [t for t in mundo.ha.visibles() if "no encuentro la carpeta «Imprimir»" in t]
    assert len(avisos) == 1
    assert "Imprimir" not in mundo.nc.carpetas            # no la crea


def test_nextcloud_simulacion_no_mueve_ni_repite(mundo):
    mundo.servicio(simular=True, con_nc=True)
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    mundo.srv.revisar_nextcloud()
    assert mundo.nc.movidos == [] and mundo.cups.trabajos == {}
    assert sum("🧪 Simulación: imprimiría «a» (de Nextcloud)" in t for t in mundo.ha.visibles()) == 1


def test_nextcloud_sin_telegram(mundo):
    mundo.servicio(con_nc=True, lugares=[])
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    assert len(mundo.cups.trabajos) == 1 and mundo.ha.visibles() == []


# ---------------------------------------------------------------- prueba
def test_probar(mundo):
    mundo.servicio(con_nc=True)
    texto = mundo.srv.probar()
    assert "Impresora: Brother MFC-T910DW, lista." in texto
    assert "Nextcloud: veo la carpeta «Imprimir»." in texto
    assert mundo.cups.trabajos == {}
    mundo.cups.cola_ok = False
    assert "Impresora: no responde" in mundo.srv.probar()
