"""El servicio completo con piezas falsas: la tarjeta de botones, el seguimiento de los trabajos y Nextcloud."""
import json
import logging
import shutil

import pytest

from conftest import GRUPO, HAY_PDFINFO, LALO, TEMA, archivo_tg, boton, texto_tg
from impresion import archivos
from impresion.config import Lugar
from impresion.cups import ErrorCups
from impresion.ha import ErrorHa
from impresion.servicio import NO_TIPO
from muestras import forma, jpg, jpg_marcado, parada, pdf, pdf_marcado

pytestmark = pytest.mark.skipif(not HAY_PDFINFO, reason="falta pdfinfo (poppler-utils)")


def mandar(mundo, datos=None, **kw):
    """Manda un archivo al bot y devuelve el número de la tarjeta que contestó."""
    d = archivo_tg(mundo, datos if datos is not None else pdf(3), **kw)
    mundo.srv.procesar("archivo", d)
    return mundo.ha.ultimo()[0] if mundo.ha.visibles() else None


def apretar(mundo, numero, accion, usuario=LALO, cb="cb"):
    mundo.srv.procesar("boton", boton(mundo.ha.comando(numero, accion), usuario=usuario, cb=cb))
    return mundo.ha.botones_contestados[-1][1] if mundo.ha.botones_contestados else None


def imprimir(mundo, datos=None, **kw):
    """Manda un archivo y aprieta «Imprimir»; devuelve el número del mensaje que queda (el de la tarjeta)."""
    numero = mandar(mundo, datos, **kw)
    apretar(mundo, numero, "ok")
    return numero


def texto(mundo, numero):
    return mundo.ha.mensaje(numero)["texto"]


# ---------------------------------------------------------------- la tarjeta
def test_tarjeta_de_un_pdf(mundo):
    d = archivo_tg(mundo, pdf(3), nombre="Contrato final.pdf", texto="bn")
    mundo.srv.procesar("archivo", d)
    numero, m = mundo.ha.ultimo()
    assert m["texto"] == ("📄 «Contrato final» · PDF de 3 páginas\n"
                          "Va a salir: 3 págs · blanco y negro · una cara · papel carta")
    assert m["responder_a"] == d["id"] and m["tema"] == TEMA and not m["sonido"]
    assert mundo.ha.etiquetas(numero) == ["🎨 Color", "⚫ Blanco y negro ✓", "📄 Una cara ✓", "📑 Doble cara", "➖",
                                          "1 copia", "➕", "Carta ✓", "Oficio", "A4", "🔄 Orientación: automática",
                                          "🔢 Páginas: todas",
                                          "✨ Calidad alta", "🖨️ Imprimir", "✖️ Cancelar"]
    assert mundo.cups.trabajos == {}                     # nada sale hasta «Imprimir»
    assert list(mundo.carpeta.iterdir()) == []           # el archivo bajado ya se borró


def test_botones_cambian_la_tarjeta_y_luego_imprime(mundo):
    numero = mandar(mundo, pdf(3), nombre="Contrato.pdf")
    assert apretar(mundo, numero, "doble") == "Doble cara"
    assert apretar(mundo, numero, "mas") == "2 copias"
    assert apretar(mundo, numero, "oficio") == "Papel oficio: ponlo en la bandeja"
    assert apretar(mundo, numero, "calidad") == "Calidad alta"
    assert texto(mundo, numero) == ("📄 «Contrato» · PDF de 3 páginas\n"
                                    "Va a salir: 3 págs · color · doble cara · 2 copias · papel oficio · calidad alta\n"
                                    "En total: 6 páginas en 4 hojas\n"
                                    "📏 Pon papel oficio en la bandeja.")
    assert "📑 Doble cara ✓" in mundo.ha.etiquetas(numero) and "2 copias" in mundo.ha.etiquetas(numero)
    assert mundo.cups.trabajos == {}
    assert apretar(mundo, numero, "ok") == "Va."
    t = mundo.cups.ultimo()
    assert t["opciones"] == {"media": "na_oficio_8.5x13.4in", "sides": "two-sided-long-edge",
                             "print-color-mode": "color", "print-quality": "5"}
    assert t["copias"] == 2 and t["titulo"] == "Contrato" and t["datos"] == pdf(3)
    assert texto(mundo, numero).startswith("🖨️ Imprimiendo «Contrato» — 3 págs · color · doble cara · 2 copias")
    assert mundo.ha.mensaje(numero)["botones"][0][0][1].startswith("/impr_cancelar ")
    mundo.cups.ultimo()["estado"] = 9
    mundo.srv.seguir()
    assert texto(mundo, numero).startswith("✅ Impreso «Contrato» — 3 págs")
    assert mundo.ha.mensaje(numero)["botones"] == [] and mundo.estado.d["trabajos"] == {}
    assert mundo.estado.d["espera"] == {}


def test_boton_ya_marcado_no_cambia_nada(mundo):
    numero = mandar(mundo, pdf(2), nombre="a.pdf")
    antes = getattr(mundo.ha, "ediciones", 0)
    assert apretar(mundo, numero, "color") == "A color"            # ya estaba a color
    assert apretar(mundo, numero, "menos") == "1 copia"            # no baja de 1
    assert getattr(mundo.ha, "ediciones", 0) == antes


def test_blanco_y_negro_se_manda_en_gris(mundo):
    numero = mandar(mundo, pdf(3), nombre="a.pdf")
    apretar(mundo, numero, "bn")
    apretar(mundo, numero, "ok")
    t = mundo.cups.ultimo()
    assert t["opciones"]["print-color-mode"] == "monochrome"
    assert t["datos"].startswith(b"%PDF") and t["datos"] != pdf(3)     # la copia en gris


def test_escribir_las_paginas(mundo, tmp_path):
    numero = mandar(mundo, pdf(6), nombre="Libro.pdf")
    assert apretar(mundo, numero, "paginas") == "Escríbeme las páginas, por ejemplo 1-3,5"
    assert texto(mundo, numero).endswith("✍️ Escríbeme las páginas que quieres, por ejemplo 1-3,5 (o «todas»).")
    t = texto_tg(mundo, "págs 2 a 3 y 5")
    mundo.ha.mensajes[(GRUPO, t["id"])] = {"texto": "págs 2 a 3 y 5", "botones": [], "borrado": False}
    mundo.srv.procesar("texto", t)
    assert mundo.ha.mensajes[(GRUPO, t["id"])]["borrado"]          # el chat queda solo con la tarjeta
    assert texto(mundo, numero) == ("📄 «Libro» · PDF de 6 páginas\n"
                                    "Va a salir: págs 2-3, 5 de 6 · color · una cara · papel carta")
    assert "🔢 Páginas: 2-3, 5" in mundo.ha.etiquetas(numero)
    apretar(mundo, numero, "ok")
    assert mundo.cups.ultimo()["opciones"]["page-ranges"] == "2-3,5"


def test_paginas_mal_escritas(mundo):
    numero = mandar(mundo, pdf(3), nombre="a.pdf")
    apretar(mundo, numero, "paginas")
    mundo.srv.procesar("texto", texto_tg(mundo, "9"))
    assert mundo.ha.ultimo()[1]["texto"] == ("Pediste la página 9 y el documento tiene 3. Escríbelas como 1-3,5, "
                                             "o «todas».")
    mundo.srv.procesar("texto", texto_tg(mundo, "hola"))
    assert mundo.ha.ultimo()[1]["texto"].startswith("No entendí las páginas «hola»")
    mundo.srv.procesar("texto", texto_tg(mundo, "1-2"))
    assert "Va a salir: págs 1-2 de 3" in texto(mundo, numero)
    apretar(mundo, numero, "paginas")
    mundo.srv.procesar("texto", texto_tg(mundo, "Todas"))
    assert "Va a salir: 3 págs" in texto(mundo, numero)


def test_texto_sin_tarjeta_esperando_se_ignora(mundo):
    numero = mandar(mundo, pdf(3), nombre="a.pdf")
    mundo.srv.procesar("texto", texto_tg(mundo, "2-3"))            # no apretó «Páginas»
    assert "Va a salir: 3 págs" in texto(mundo, numero)
    apretar(mundo, numero, "paginas")
    mundo.srv.procesar("texto", texto_tg(mundo, "2-3", usuario=111))   # otro usuario
    mundo.srv.procesar("texto", texto_tg(mundo, "2-3", tema=98))       # otro tema
    assert "Va a salir: 3 págs" in texto(mundo, numero)
    mundo.reloj.avanzar(11 * 60)                                       # ya se le pasó
    mundo.srv.procesar("texto", texto_tg(mundo, "2-3"))
    assert "Va a salir: 3 págs" in texto(mundo, numero) and "✍️" not in texto(mundo, numero)


def test_foto(mundo):
    numero = mandar(mundo, jpg(), mime="image/jpeg", texto="2 copias")
    assert texto(mundo, numero) == ("🖼️ la foto · JPG\nVa a salir: 1 hoja · color · 2 copias · papel carta\n"
                                    "En total: 2 páginas en 2 hojas")
    assert mundo.ha.etiquetas(numero) == ["🎨 Color ✓", "⚫ Blanco y negro", "➖", "2 copias", "➕", "Carta ✓",
                                          "Oficio", "A4", "🔄 Orientación: automática", "✨ Calidad alta",
                                          "🖨️ Imprimir", "✖️ Cancelar"]
    apretar(mundo, numero, "ok")
    t = mundo.cups.ultimo()
    assert t["opciones"]["print-scaling"] == "fit" and t["opciones"]["sides"] == "one-sided"
    assert t["datos"].startswith(b"%PDF")                # la foto va como una hoja PDF
    assert texto(mundo, numero) == "🖨️ Imprimiendo la foto — 1 hoja · color · 2 copias"
    assert list(mundo.carpeta.iterdir()) == []


necesita_acomodar = pytest.mark.skipif(not (shutil.which("gs") and shutil.which("pdftoppm")),
                                       reason="falta ghostscript o pdftoppm")


def como_salio(mundo, tmp_path):
    """La forma del último documento que le llegó a la impresora (ver muestras.forma)."""
    ruta = tmp_path / "llego.pdf"
    ruta.write_bytes(mundo.cups.ultimo()["datos"])
    return forma(ruta)


@necesita_acomodar
def test_orientacion_en_la_tarjeta(mundo, tmp_path):
    pytest.importorskip("pypdf")
    numero = mandar(mundo, pdf_marcado(612, 792, paginas=2), nombre="Tabla.pdf")
    assert apretar(mundo, numero, "orientacion") == "Orientación vertical"
    assert "↕️ Orientación: vertical" in mundo.ha.etiquetas(numero)
    assert texto(mundo, numero).endswith("Va a salir: 2 págs · color · una cara · vertical · papel carta")
    assert apretar(mundo, numero, "doble") == "Doble cara"
    assert apretar(mundo, numero, "orientacion") == "Orientación horizontal; a doble cara, vuelta por el lado corto"
    assert {"↔️ Orientación: horizontal", "📑 Doble cara (lado corto) ✓"} <= set(mundo.ha.etiquetas(numero))
    assert "Va a salir: 2 págs · color · doble cara (vuelta por el lado corto) · horizontal" in texto(mundo, numero)
    apretar(mundo, numero, "ok")
    t = mundo.cups.ultimo()
    assert t["opciones"] == {"media": "na_letter_8.5x11in", "sides": "two-sided-short-edge",
                             "print-color-mode": "color"}
    f = como_salio(mundo, tmp_path)
    assert f["hoja"] == (204, 264) and (parada(f), f["marca"]) == ("acostado", "abajo-izq")   # girada a la izquierda
    assert texto(mundo, numero).startswith("🖨️ Imprimiendo «Tabla» — 2 págs · color · doble cara (vuelta por el "
                                           "lado corto) · horizontal")
    assert list(mundo.carpeta.iterdir()) == []


@necesita_acomodar
def test_orientacion_con_paginas_y_gris(mundo, tmp_path):
    pytest.importorskip("pypdf")
    numero = mandar(mundo, pdf_marcado(792, 612, paginas=4), nombre="Plano.pdf", texto="vertical bn págs 2-3")
    assert "↕️ Orientación: vertical" in mundo.ha.etiquetas(numero)
    apretar(mundo, numero, "ok")
    t = mundo.cups.ultimo()
    assert "page-ranges" not in t["opciones"] and t["opciones"]["print-color-mode"] == "monochrome"
    ruta = tmp_path / "llego.pdf"
    ruta.write_bytes(t["datos"])
    from impresion.archivos import paginas_pdf
    assert paginas_pdf(str(ruta)) == 2                               # ya solo trae esas páginas
    f = forma(ruta)
    assert f["hoja"] == (204, 264) and (parada(f), f["marca"]) == ("acostado", "arriba-izq")   # sin girar


def test_vuelve_a_automatica(mundo):
    numero = mandar(mundo, pdf(2), nombre="a.pdf", texto="doble cara horizontal")
    assert {"↔️ Orientación: horizontal", "📑 Doble cara (lado corto) ✓"} <= set(mundo.ha.etiquetas(numero))
    assert apretar(mundo, numero, "orientacion") == "Orientación automática"
    assert {"🔄 Orientación: automática", "📑 Doble cara ✓"} <= set(mundo.ha.etiquetas(numero))
    apretar(mundo, numero, "ok")
    t = mundo.cups.ultimo()
    assert t["datos"] == pdf(2) and t["opciones"]["sides"] == "two-sided-long-edge"   # como siempre: CUPS la acomoda


@necesita_acomodar
def test_foto_vertical(mundo, tmp_path):
    pytest.importorskip("pypdf")
    numero = mandar(mundo, jpg_marcado(1200, 900), mime="image/jpeg", texto="vertical")
    assert texto(mundo, numero) == "🖼️ la foto · JPG\nVa a salir: 1 hoja · color · vertical · papel carta"
    apretar(mundo, numero, "ok")
    assert mundo.cups.ultimo()["opciones"]["print-scaling"] == "fit"
    f = como_salio(mundo, tmp_path)
    assert f["hoja"] == (204, 264) and (parada(f), f["marca"]) == ("acostado", "arriba-izq")   # acostada, sin girar
    assert list(mundo.carpeta.iterdir()) == []


def test_tarjeta_igual_no_llena_el_registro(mundo, caplog):
    """Telegram no deja «cambiar» la tarjeta por la misma (por ejemplo, «Páginas» dos veces): no es un error."""
    numero = mandar(mundo, pdf(3), nombre="a.pdf")
    apretar(mundo, numero, "paginas")
    with caplog.at_level(logging.WARNING, logger="impresion"):
        apretar(mundo, numero, "paginas")
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_cancelar_la_tarjeta(mundo):
    numero = mandar(mundo, pdf(2), nombre="a.pdf")
    assert apretar(mundo, numero, "no") == "No se imprime."
    assert texto(mundo, numero) == "🚫 No imprimí «a»." and mundo.ha.mensaje(numero)["botones"] == []
    assert mundo.estado.d["espera"] == {} and mundo.cups.trabajos == {}


def test_la_tarjeta_caduca(mundo):
    numero = mandar(mundo, pdf(2), nombre="a.pdf")
    mundo.reloj.avanzar(25 * 3600)
    mundo.srv.seguir()
    assert mundo.estado.d["espera"] == {}
    assert texto(mundo, numero).startswith("⌛ Ya no esperé más: no imprimí «a»")


def test_la_tarjeta_sobrevive_un_reinicio(mundo):
    numero = mandar(mundo, pdf(4), nombre="a.pdf")
    apretar(mundo, numero, "bn")
    mundo.servicio()
    mundo.srv.arrancar()
    apretar(mundo, numero, "ok")
    assert mundo.cups.ultimo()["opciones"]["print-color-mode"] == "monochrome"


def test_el_boton_otra_vez_ya_no_hace_nada(mundo):
    numero = mandar(mundo, pdf(2), nombre="a.pdf")
    comando = mundo.ha.comando(numero, "ok")
    mundo.srv.procesar("boton", boton(comando))
    mundo.srv.procesar("boton", boton(comando, cb="cb2"))
    assert len(mundo.cups.trabajos) == 1
    assert mundo.ha.botones_contestados[-1] == ("cb2", "Eso ya no está pendiente.")


def test_boton_de_otro(mundo):
    numero = mandar(mundo, pdf(2), nombre="a.pdf")
    assert apretar(mundo, numero, "ok", usuario=111) == "Este botón no es para ti."
    assert mundo.cups.trabajos == {}


def test_comentario_imposible(mundo):
    numero = mandar(mundo, pdf(3), nombre="a.pdf", texto="bn pag 9")
    assert texto(mundo, numero).endswith("⚠️ Pediste la página 9 y el documento tiene 3; dejé todas.")
    assert "⚫ Blanco y negro ✓" in mundo.ha.etiquetas(numero)
    numero = mandar(mundo, pdf(3), nombre="b.pdf", texto="200 copias")
    assert texto(mundo, numero).endswith("⚠️ No usé lo que escribiste: 200 copias es demasiado (máximo 99).")


def test_muchas_paginas_avisa(mundo):
    numero = mandar(mundo, pdf(15), nombre="Tesis.pdf", texto="2 copias")
    assert "⚠️ Son 30 páginas: revisa antes de imprimir." in texto(mundo, numero)


def test_pregunta_de_la_version_anterior(mundo):
    """Una pregunta que dejó la 0.1.0 («¿Lo imprimo?») todavía se puede contestar."""
    d = archivo_tg(mundo, pdf(25), nombre="Tesis.pdf")
    mundo.estado.d["espera"]["abcd1234"] = {"origen": "telegram", "chat": GRUPO, "tema": TEMA, "msg": d["id"],
                                            "etiqueta": "«Tesis»", "msg_pregunta": 77, "creado": mundo.reloj(),
                                            "file_id": d["file_id"], "tipo": "pdf", "texto": "bn"}
    mundo.ha.mensajes[(GRUPO, 77)] = {"texto": "📄 «Tesis» son 25 páginas. ¿Lo imprimo?", "botones": [],
                                      "borrado": False}
    mundo.srv.procesar("boton", boton("/impr_si abcd1234"))
    t = mundo.cups.ultimo()
    assert t["opciones"]["print-color-mode"] == "monochrome"
    assert texto(mundo, 77).startswith("🖨️ Imprimiendo «Tesis» — 25 págs")


# ---------------------------------------------------------------- lo que no se imprime
def test_solo_lalo_y_solo_el_lugar(mundo):
    mandar(mundo, usuario=111)                             # otro usuario en el tema
    mandar(mundo, tema=98)                                 # Lalo en otro tema del grupo
    mandar(mundo, chat=LALO, tema=None)                    # Lalo en su chat privado (no configurado)
    assert mundo.ha.visibles() == [] and mundo.estado.d["espera"] == {}


def test_chat_privado(mundo):
    mundo.servicio(lugares=[Lugar(LALO)])
    numero = mandar(mundo, chat=LALO, tema=None)
    assert mundo.ha.mensaje(numero)["tema"] is None
    mundo.srv.procesar("boton", boton(mundo.ha.comando(numero, "ok"), chat=LALO))
    assert len(mundo.cups.trabajos) == 1


def test_mismo_mensaje_dos_veces(mundo):
    d = archivo_tg(mundo, pdf(1))
    mundo.srv.procesar("archivo", d)
    mundo.srv.procesar("archivo", d)
    assert len(mundo.estado.d["espera"]) == 1


@pytest.mark.parametrize("datos, nombre, mime, esperado", [
    (b"PK\x03\x04 docx", "Tabla.xlsx", "application/vnd.ms-excel", "solo imprimo PDF, JPG y PNG"),
    (pdf(1), "foto.jpg", "image/jpeg", "dice ser JPG pero por dentro es PDF"),
    (b"%PDF-1.4\nbasura\n", "malo.pdf", "application/pdf", "no pude"),
])
def test_rechazos(mundo, datos, nombre, mime, esperado):
    mandar(mundo, datos, nombre=nombre, mime=mime)
    assert mundo.estado.d["espera"] == {}
    msg = mundo.ha.ultimo()[1]["texto"]
    assert msg.startswith("❌ No imprimí «") and esperado in msg


def test_muy_pesado(mundo):
    d = archivo_tg(mundo, pdf(1), nombre="a.pdf")
    d["file_size"] = 25 * 1024 * 1024
    mundo.srv.procesar("archivo", d)
    assert "pesa 25.0 MB y el máximo es 20 MB" in mundo.ha.ultimo()[1]["texto"]


def test_no_se_pudo_bajar(mundo):
    d = archivo_tg(mundo, pdf(1), nombre="a.pdf")
    del mundo.ha.archivos[d["file_id"]]
    mundo.srv.procesar("archivo", d)
    assert mundo.ha.ultimo()[1]["texto"] == "❌ No pude bajar «a» de Telegram; vuelve a mandarlo en un rato."


def test_impresora_desconocida_y_apagada(mundo):
    numero = mandar(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.cola_ok = False
    apretar(mundo, numero, "ok")
    assert "la impresora no responde y todavía no la conozco" in texto(mundo, numero)


def test_cups_no_lo_acepta(mundo):
    numero = mandar(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.falla_enviar = ErrorCups("lp: Unsupported document-format")
    apretar(mundo, numero, "ok")
    assert texto(mundo, numero) == "❌ No imprimí «a»: la cola de impresión no lo aceptó."


def test_telegram_caido_no_rompe(mundo):
    d = archivo_tg(mundo, pdf(1), nombre="a.pdf")
    mundo.ha.falla = ErrorHa("sin red")
    mundo.srv.procesar("archivo", d)        # no truena
    assert mundo.cups.trabajos == {}


# ---------------------------------------------------------------- seguimiento
def test_cancelar_el_trabajo(mundo):
    numero = imprimir(mundo, pdf(2), nombre="a.pdf")
    apretar(mundo, numero, "/impr_cancelar")
    assert mundo.cups.cancelados == [1]
    mundo.srv.seguir()
    assert texto(mundo, numero) == "🚫 Cancelado «a»."
    assert mundo.estado.d["trabajos"] == {}


def test_sin_papel_avisa_una_vez_y_luego_sale(mundo):
    primero = imprimir(mundo, pdf(2), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["media-empty-error", "marker-supply-low-warning"]
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[0] == primero                 # todavía no: tiene que durar 20 s
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    aviso, m = mundo.ha.ultimo()
    assert m["texto"] == "⏳ «a» está esperando: la impresora no tiene papel. Si en 30 min no sale, lo cancelo."
    assert not m["sonido"] and m["botones"][0][0][1].startswith("/impr_cancelar ")
    assert mundo.ha.mensaje(primero)["borrado"]
    mundo.reloj.avanzar(60)
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[0] == aviso                   # no repite
    mundo.cups.razones_cola = []
    mundo.cups.ultimo()["estado"] = 9
    mundo.srv.seguir()
    final, m = mundo.ha.ultimo()
    assert m["texto"].startswith("✅ Impreso «a»") and mundo.ha.mensaje(aviso)["borrado"]


def test_impresora_trabada_no_dice_impreso(mundo):
    """29 dic de 2026: la Brother llevaba horas «imprimiendo» con other-error; CUPS se rindió a los 10 min y dio el
    trabajo por terminado. La tarjeta decía «✅ Impreso» y no salió nada."""
    imprimir(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["other-error"]
    mundo.srv.seguir()
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    aviso, m = mundo.ha.ultimo()
    assert m["texto"] == ("⏳ «a» está esperando: la impresora tiene un error (revisa su pantalla). Si en 30 min no "
                          "sale, lo cancelo.")
    mundo.reloj.avanzar(10 * 60)
    mundo.cups.ultimo()["estado"] = 9                      # CUPS se rindió y lo dio por terminado
    mundo.srv.seguir()
    m = mundo.ha.ultimo()[1]
    assert m["texto"] == ("⚠️ No sé si salió «a»: cuando terminó el envío, la impresora tiene un error (revisa su "
                          "pantalla). Revisa la impresora; si no salió, vuelve a mandarlo.")
    assert mundo.ha.mensaje(aviso)["borrado"] and mundo.estado.d["trabajos"] == {}


def test_terminado_con_errores_no_dice_impreso(mundo):
    imprimir(mundo, pdf(1), nombre="a.pdf")
    t = mundo.cups.ultimo()
    t["estado"], t["razones"] = 9, ["job-completed-with-errors"]
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[1]["texto"].startswith(
        "⚠️ No sé si salió «a»: cuando terminó el envío, la impresora avisó de un error.")


def test_problema_que_se_quita_antes_de_terminar_si_es_impreso(mundo):
    imprimir(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["other-error"]
    mundo.srv.seguir()
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    mundo.cups.razones_cola = []                            # le quitaron el error en la impresora
    mundo.reloj.avanzar(20)
    mundo.cups.ultimo()["estado"] = 9
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[1]["texto"].startswith("✅ Impreso «a»")


def test_apagada_mucho_tiempo_se_cancela(mundo):
    imprimir(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["connecting-to-device"]
    for _ in range(4):
        mundo.reloj.avanzar(10 * 60)
        mundo.srv.seguir()
    assert mundo.cups.cancelados == [1]
    mundo.srv.seguir()
    m = mundo.ha.ultimo()[1]
    assert m["texto"] == "❌ No se imprimió «a»: la impresora no lo sacó en 30 min y lo cancelé."
    assert not m["sonido"]


def test_apagada_aunque_cups_no_lo_diga(mundo):
    """Con la impresora apagada, CUPS deja el trabajo «imprimiendo» sin ninguna razón: se le pregunta a ella."""
    imprimir(mundo, pdf(1), nombre="a.pdf")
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
    imprimir(mundo, pdf(1), nombre="a.pdf")
    mundo.cups.ultimo()["estado"] = 5
    mundo.reloj.avanzar(45 * 60)
    mundo.srv.seguir()
    assert mundo.cups.cancelados == []


def test_fallo_de_conversion(mundo):
    imprimir(mundo, pdf(1), nombre="a.pdf")
    t = mundo.cups.ultimo()
    t["estado"], t["razones"] = 8, ["document-format-error"]
    mundo.srv.seguir()
    assert mundo.ha.ultimo()[1]["texto"] == "❌ No se imprimió «a»: no pude convertir el archivo para la impresora."


def test_reinicio_con_trabajo_a_medias(mundo):
    imprimir(mundo, pdf(1), nombre="a.pdf")
    mundo.servicio()
    mundo.srv.arrancar()
    assert mundo.estado.d["trabajos"] == {}
    assert mundo.ha.ultimo()[1]["texto"].startswith("⚠️ No sé si se imprimió completo «a»: perdí la cuenta")
    guardado = json.load(open(mundo.estado_ruta, encoding="utf-8"))
    assert guardado["trabajos"] == {}


def test_cups_que_no_contesta(mundo):
    from impresion.ipp import ErrorIpp
    imprimir(mundo, pdf(1), nombre="a.pdf")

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
def test_simulacion(mundo):
    mundo.servicio(simular=True)
    numero = mandar(mundo, pdf(3), nombre="a.pdf", texto="bn")
    assert texto(mundo, numero).startswith("🧪 Simulación · 📄 «a» · PDF de 3 páginas")
    apretar(mundo, numero, "doble")
    apretar(mundo, numero, "ok")
    assert mundo.cups.trabajos == {}
    assert texto(mundo, numero) == ("🧪 Simulación: imprimiría «a» — 3 págs · blanco y negro · doble cara. "
                                    "No mandé nada a la impresora.")


# ---------------------------------------------------------------- Nextcloud
def test_nextcloud_tarjeta_e_imprime(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Contrato [bn].pdf", pdf(2))
    mundo.srv.revisar_nextcloud()
    assert mundo.nc.nombres("Imprimir") == [] and mundo.nc.nombres("Imprimir/En espera") == ["Contrato [bn].pdf"]
    numero, m = mundo.ha.ultimo()
    assert m["texto"].startswith("📄 «Contrato» (de Nextcloud) · PDF de 2 páginas\nVa a salir: 2 págs · blanco y negro")
    assert m["tema"] == TEMA and m["responder_a"] is None
    assert mundo.cups.trabajos == {}
    mundo.srv.revisar_nextcloud()
    assert len(mundo.estado.d["espera"]) == 1               # no la vuelve a anunciar
    apretar(mundo, numero, "ok")
    t = mundo.cups.ultimo()
    assert t["opciones"]["print-color-mode"] == "monochrome" and t["titulo"] == "Contrato"
    assert mundo.nc.nombres("Imprimir/En espera") == []
    assert mundo.nc.nombres("Imprimir/Impresos") == ["2025-12-12 10.00 Contrato [bn].pdf"]
    t["estado"] = 9
    mundo.srv.seguir()
    assert texto(mundo, numero).startswith("✅ Impreso «Contrato» (de Nextcloud)")


def test_nextcloud_cancelar_la_tarjeta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Otra.pdf", pdf(3))
    mundo.srv.revisar_nextcloud()
    numero = mundo.ha.ultimo()[0]
    apretar(mundo, numero, "no")
    assert mundo.nc.nombres("Imprimir/No impresos") == ["Otra.pdf"] and mundo.nc.nombres("Imprimir/En espera") == []
    assert texto(mundo, numero) == "🚫 No imprimí «Otra» (de Nextcloud). Lo dejé en «Imprimir/No impresos»."


def test_nextcloud_espera_a_que_termine_de_subir(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("a.pdf", pdf(1), modificado=mundo.reloj() - 5)
    mundo.srv.revisar_nextcloud()
    assert mundo.estado.d["espera"] == {}
    mundo.reloj.avanzar(20)
    mundo.srv.revisar_nextcloud()
    assert len(mundo.estado.d["espera"]) == 1


def test_nextcloud_rechaza_y_aparta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Notas.docx", b"PK\x03\x04 docx")
    mundo.nc.poner(".oculto.pdf", pdf(1))
    mundo.nc.poner("subiendo.pdf.part", pdf(1))
    mundo.srv.revisar_nextcloud()
    assert mundo.estado.d["espera"] == {}
    assert mundo.nc.nombres("Imprimir/No impresos") == ["Notas.docx"]
    assert mundo.nc.nombres("Imprimir") == [".oculto.pdf", "subiendo.pdf.part"]
    assert mundo.ha.ultimo()[1]["texto"].endswith("Lo dejé en «Imprimir/No impresos».")


def test_nextcloud_falla_y_aparta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    apretar(mundo, mundo.ha.ultimo()[0], "ok")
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
    apretar(mundo, mundo.ha.ultimo()[0], "ok")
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
    assert mundo.nc.movidos == [] and len(mundo.estado.d["espera"]) == 1
    apretar(mundo, mundo.ha.ultimo()[0], "ok")
    assert mundo.nc.movidos == [] and mundo.cups.trabajos == {}
    assert "🧪 Simulación: imprimiría «a» (de Nextcloud)" in mundo.ha.ultimo()[1]["texto"]


def test_nextcloud_sin_telegram_imprime_directo(mundo):
    mundo.servicio(con_nc=True, lugares=[])
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    assert len(mundo.cups.trabajos) == 1 and mundo.ha.visibles() == []


# ---------------------------------------------------------------- prueba
def test_probar(mundo):
    mundo.servicio(con_nc=True)
    texto_prueba = mundo.srv.probar()
    assert "Impresora: Brother MFC-T910DW, lista." in texto_prueba
    assert "Nextcloud: veo la carpeta «Imprimir»." in texto_prueba
    assert mundo.cups.trabajos == {}
    mundo.cups.cola_ok = False
    assert "Impresora: no responde" in mundo.srv.probar()


# ---------------------------------------------------------------- «directo» (sin tarjeta: Ventas Mercado Libre)
ETIQUETA_ML = "ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 [horizontal doble cara directo].pdf"


def directo(mundo, nombre=ETIQUETA_ML, datos=None, simular=False, **cambios):
    mundo.servicio(con_nc=True, simular=simular, **cambios)
    mundo.nc.poner(nombre, datos if datos is not None else pdf(2))
    mundo.srv.revisar_nextcloud()
    return archivos.id_aviso(nombre)


def test_directo_imprime_sin_tarjeta_y_avisa_con_eventos(mundo):
    aviso = directo(mundo)
    assert mundo.ha.visibles() == [] and mundo.estado.d["espera"] == {}        # ni tarjeta ni mensajes
    t = mundo.cups.ultimo()
    assert t["opciones"]["sides"] == "two-sided-short-edge" and t["copias"] == 1
    assert mundo.nc.nombres("Imprimir") == []
    assert mundo.nc.nombres("Imprimir/Impresos") == ["2025-12-12 10.00 " + ETIQUETA_ML]
    (tipo, datos), = mundo.ha.eventos
    assert tipo == "impresion_aviso" and datos["id"] == aviso and datos["estado"] == "imprimiendo"
    assert "doble cara" in datos["detalle"] and "Ruiz" not in json.dumps(mundo.ha.eventos)   # sin nombres
    t["estado"] = 9
    mundo.srv.seguir()
    assert mundo.ha.estados() == ["imprimiendo", "impreso"] and mundo.ha.visibles() == []
    assert mundo.estado.d["trabajos"] == {}


def test_directo_sin_papel_y_luego_falla(mundo):
    directo(mundo)
    t = mundo.cups.ultimo()
    t["estado"] = 5
    mundo.cups.razones_cola = ["media-empty-error"]
    mundo.srv.seguir()
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    assert mundo.ha.eventos[-1][1] == {"id": archivos.id_aviso(ETIQUETA_ML), "estado": "esperando",
                                       "detalle": "no tiene papel"}
    t["estado"], t["razones"] = 8, ["job-aborted-by-system"]
    mundo.srv.seguir()
    assert mundo.ha.estados() == ["imprimiendo", "esperando", "fallo"] and mundo.ha.visibles() == []
    assert mundo.nc.nombres("Imprimir/No impresos") == ["2025-12-12 10.00 " + ETIQUETA_ML]


def test_directo_cancelado_por_tiempo_es_falla(mundo):
    directo(mundo)
    mundo.cups.ultimo()["estado"] = 5
    mundo.cups.razones_cola = ["media-jam-error"]
    for _ in range(5):
        mundo.reloj.avanzar(10 * 60)
        mundo.srv.seguir()
    estado, detalle = mundo.ha.eventos[-1][1]["estado"], mundo.ha.eventos[-1][1]["detalle"]
    assert estado == "fallo" and detalle == "no salió en 30 min y se canceló" and mundo.cups.cancelados


def test_directo_terminado_con_la_impresora_trabada_es_falla(mundo):
    directo(mundo)
    t = mundo.cups.ultimo()
    t["estado"] = 5
    mundo.cups.razones_cola = ["other-error"]
    mundo.srv.seguir()
    mundo.reloj.avanzar(25)
    mundo.srv.seguir()
    t["estado"] = 9
    mundo.srv.seguir()
    assert mundo.ha.estados() == ["imprimiendo", "esperando", "fallo"] and mundo.ha.visibles() == []
    assert mundo.ha.eventos[-1][1]["detalle"] == "no sé si salió: la impresora tiene un error (revisa su pantalla)"
    assert mundo.nc.nombres("Imprimir/No impresos") == ["2025-12-12 10.00 " + ETIQUETA_ML]


def test_nextcloud_dudoso_aparta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("a.pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    apretar(mundo, mundo.ha.ultimo()[0], "ok")
    t = mundo.cups.ultimo()
    t["estado"], t["razones"] = 9, ["other-error"]
    mundo.srv.seguir()
    assert mundo.nc.nombres("Imprimir/Impresos") == []
    assert mundo.nc.nombres("Imprimir/No impresos") == ["2025-12-12 10.00 a.pdf"]
    assert mundo.ha.ultimo()[1]["texto"].endswith("Lo dejé en «Imprimir/No impresos».")


def test_directo_que_no_se_puede_imprimir(mundo):
    aviso = directo(mundo, "Notas [directo].docx", b"PK\x03\x04 docx")
    assert mundo.ha.eventos == [("impresion_aviso", {"id": aviso, "estado": "rechazado", "detalle": NO_TIPO})]
    assert mundo.nc.nombres("Imprimir/No impresos") == ["Notas [directo].docx"] and mundo.ha.visibles() == []


def test_directo_con_demasiadas_paginas_no_sale(mundo):
    directo(mundo, datos=pdf(12), max_paginas=10)
    assert mundo.cups.trabajos == {}
    assert mundo.ha.eventos[-1][1]["estado"] == "rechazado"
    assert "son 12 páginas y sin tarjeta imprimo hasta 10" in mundo.ha.eventos[-1][1]["detalle"]


def test_directo_en_simulacion(mundo):
    directo(mundo, simular=True)
    mundo.srv.revisar_nextcloud()                              # no lo repite
    assert mundo.cups.trabajos == {} and mundo.nc.movidos == [] and mundo.ha.visibles() == []
    (_, datos), = mundo.ha.eventos
    assert datos["estado"] == "simulado" and datos["simulacion"] is True


def test_directo_perdido_al_reiniciar(mundo):
    directo(mundo)
    mundo.servicio(con_nc=True)
    mundo.srv.arrancar()
    assert mundo.ha.estados() == ["imprimiendo", "perdido"] and mundo.ha.visibles() == []


def test_directo_aunque_home_assistant_no_conteste(mundo):
    mundo.ha.falla = ErrorHa("evento impresion_aviso: respuesta 500")
    mundo.servicio(con_nc=True)
    mundo.nc.poner(ETIQUETA_ML, pdf(1))
    mundo.srv.revisar_nextcloud()
    assert len(mundo.cups.trabajos) == 1                        # imprime aunque no pueda avisar


def test_sin_directo_sigue_con_tarjeta(mundo):
    mundo.servicio(con_nc=True)
    mundo.nc.poner("Reporte del directorio [bn].pdf", pdf(1))
    mundo.srv.revisar_nextcloud()
    assert len(mundo.estado.d["espera"]) == 1 and mundo.ha.eventos == []
