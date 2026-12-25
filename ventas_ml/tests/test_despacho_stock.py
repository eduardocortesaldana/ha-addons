"""El recordatorio de despacho de cada mañana y los avisos de stock, con piezas falsas."""
import logging

from conftest import envio, envio_sin_limite, escribir, orden, plazos, publicacion, sla

from ventas.mercadolibre import ErrorMl
from ventas.servicio import PERMISO_STOCK

HOY = "2026-12-21T00:00:00.000-06:00"
VIERNES = "2026-12-18T00:00:00.000-06:00"
MIERCOLES = "2026-12-23T00:00:00.000-06:00"


def preparar(m, simular=False):
    """Primera vuelta sin ventas: lo que llegue después es nuevo."""
    srv = m.servicio(simular=simular)
    assert srv.ciclo() is True
    m.tg.enviados.clear()
    m.tg.mensajes.clear()
    return srv


def venta(m, numero, envio_id, estado_envio, **kw):
    m.ml.ordenes = [orden(numero, envio=envio_id, **kw)] + m.ml.ordenes
    m.ml.envios[envio_id] = estado_envio


def recordatorios(m):
    return [t for t in m.tg.textos if t.startswith(("📦 Hoy despachas", "⚠️ Tienes"))]


# ------------------------------------------------------------------ el recordatorio de despacho
def test_recordatorio_con_lo_de_hoy_lo_atrasado_y_lo_que_sigue(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY))
    venta(mundo, 2, 502, envio(substatus="printed", limite=HOY), titulo="Filtro Carbon Activado", cantidad=2,
          comprador=("José", "Peña"))
    venta(mundo, 3, 503, envio(substatus="printed", limite=VIERNES), titulo="Sal en grano 25 kg",
          comprador=("Luis", "Mora"))
    retenida = envio(status="pending", substatus="buffered", limite=MIERCOLES)
    venta(mundo, 4, 504, retenida)
    venta(mundo, 5, 505, envio(substatus="dropped_off", limite=HOY))      # ya la dejaste en la agencia
    venta(mundo, 6, 506, envio(status="delivered", substatus=None, limite=VIERNES))
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("07:59")
    srv.recordatorio()
    assert mundo.tg.enviados == []                       # todavía no es hora
    mundo.a_las("08:00")
    srv.recordatorio()
    (texto, sonido, _, botones), = mundo.tg.enviados
    assert sonido is True and botones is None
    assert texto.split("\n") == [
        "📦 Hoy despachas 2 paquetes",
        "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x… × 1 · Ana Ruiz · falta imprimir su etiqueta",
        "• Filtro Carbon Activado × 2 · José Peña · etiqueta impresa",
        "",
        "⚠️ Atrasados: 1",
        "• Sal en grano 25 kg × 1 · Luis Mora · era para el vie 18 dic · etiqueta impresa",
        "",
        "Después: 1 para el mié 23 dic.",
    ]
    mundo.avanzar(30)
    srv.recordatorio()
    assert len(mundo.tg.enviados) == 1                   # una vez al día
    mundo.a_las("08:05", dia=22)
    srv.recordatorio()
    assert len(recordatorios(mundo)) == 2                # al día siguiente, otra vez (lo de ayer ya va atrasado)
    assert mundo.tg.textos[-1].startswith("⚠️ Tienes 3 paquetes sin despachar")


def test_lo_despachado_no_se_vuelve_a_preguntar(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY))
    venta(mundo, 5, 505, envio(substatus="in_hub", limite=HOY))
    srv.ciclo()
    mundo.a_las("08:00")
    srv.recordatorio()
    assert mundo.estado.d["envios"]["505"]["despachado"] is True
    assert "despachado" not in mundo.estado.d["envios"]["501"]
    mundo.ml.vistos.clear()
    mundo.a_las("08:00", dia=22)
    srv.recordatorio()
    assert mundo.ml.vistos == [501]


def test_recordatorio_sin_paquetes_no_manda_nada(mundo, caplog):
    srv = preparar(mundo)
    venta(mundo, 4, 504, envio(limite=MIERCOLES))
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("08:00")
    with caplog.at_level(logging.INFO):
        srv.recordatorio()
    assert mundo.tg.enviados == [] and "hoy no hay paquetes por despachar" in caplog.text
    assert mundo.estado.d["meta"]["recordatorio"] == "2026-12-21"


def test_recordatorio_cuenta_las_ventas_de_antes_del_add_on(mundo):
    mundo.ml.ordenes = [orden(1, envio=501)]
    mundo.ml.envios[501] = envio(substatus="printed", limite=HOY)
    srv = mundo.servicio()
    srv.ciclo()                                           # primera vuelta: solo toma nota de esa venta
    mundo.tg.enviados.clear()
    mundo.a_las("09:30")
    srv.recordatorio()
    assert mundo.tg.textos[0].startswith("📦 Hoy despachas 1 paquete\n• Kit 3 Filtros")


def test_recordatorio_muy_tarde_ya_no_se_manda_ese_dia(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY))
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("19:30")                                  # el add-on arrancó en la noche
    srv.recordatorio()
    assert mundo.tg.enviados == [] and mundo.ml.vistos.count(501) == 1    # ni preguntó otra vez por el envío
    mundo.a_las("08:00", dia=22)
    srv.recordatorio()
    assert mundo.tg.textos[-1].startswith("⚠️ Tienes 1 paquete sin despachar")


def test_recordatorio_si_mercado_libre_no_contesta_lo_intenta_despues(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY))
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("08:00")
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    srv.recordatorio()
    assert mundo.tg.enviados == [] and "recordatorio" not in mundo.estado.d["meta"]
    mundo.ml.caido = None
    mundo.avanzar(5)
    srv.recordatorio()
    assert mundo.tg.enviados == []                       # espera 10 minutos entre intentos
    mundo.avanzar(6)
    srv.recordatorio()
    assert len(recordatorios(mundo)) == 1


def test_recordatorio_con_un_envio_que_no_se_pudo_ver(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY))
    srv.ciclo()
    mundo.ml.ordenes = [orden(2, envio=502)] + mundo.ml.ordenes      # de este envío Mercado Libre no contesta
    mundo.tg.enviados.clear()
    mundo.a_las("08:00")
    srv.recordatorio()
    assert mundo.tg.textos[-1].endswith("⚠️ No pude revisar 1 envío(s); míralos en Mercado Libre.")
    # si lo único que hay es lo que no se pudo ver, no lo da por hecho: lo intenta más tarde
    del mundo.ml.envios[501]
    mundo.tg.enviados.clear()
    mundo.a_las("08:00", dia=22)
    srv.recordatorio()
    assert mundo.tg.enviados == [] and mundo.estado.d["meta"]["recordatorio"] == "2026-12-21"


def test_recordatorio_apagado_y_en_simulacion(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY))
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.cfg.recordatorio_hora = ""
    mundo.a_las("08:00")
    srv.recordatorio()
    assert mundo.tg.enviados == [] and "recordatorio" not in mundo.estado.d["meta"]
    mundo.cfg.recordatorio_hora = "08:00"
    sim = mundo.servicio(simular=True)
    sim.recordatorio()
    assert mundo.tg.enviados == [] and "recordatorio" not in mundo.estado.d["meta"]    # no gasta el de verdad
    mundo.servicio().recordatorio()
    assert len(recordatorios(mundo)) == 1


def test_canceladas_y_de_full_no_entran(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio(limite=HOY), status="cancelled")
    venta(mundo, 2, 502, envio(tipo="fulfillment", substatus=None, limite=HOY))
    mundo.ml.ordenes = [orden(3, envio=None)] + mundo.ml.ordenes          # sin envío de Mercado Libre
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("08:00")
    srv.recordatorio()
    assert mundo.tg.enviados == []


def test_recordatorio_con_el_dia_que_viene_en_los_plazos(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio_sin_limite())
    mundo.ml.plazos_de[501] = plazos(limite=HOY)
    venta(mundo, 2, 502, envio_sin_limite(substatus="printed"), titulo="Filtro Carbon Activado",
          comprador=("José", "Peña"))
    mundo.ml.plazos_de[502] = {"option_id": 7}
    mundo.ml.sla_de[502] = sla("2026-12-23T23:59:59-06:00")
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("08:00")
    srv.recordatorio()
    (texto, _, _, _), = mundo.tg.enviados
    assert texto.split("\n") == [
        "📦 Hoy despachas 1 paquete",
        "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x… × 1 · Ana Ruiz · falta imprimir su etiqueta",
        "",
        "Después: 1 para el mié 23 dic."]


def test_recordatorio_con_el_dia_que_ya_sabia_si_hoy_no_se_lo_dicen(mundo):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio_sin_limite())
    mundo.ml.plazos_de[501] = plazos(limite=HOY)
    srv.ciclo()
    assert mundo.estado.d["envios"]["501"]["dia"] == "2026-12-21"
    mundo.tg.enviados.clear()
    mundo.ml.plazos_de[501] = ErrorMl("no contestó (ConnectionError)")
    mundo.a_las("08:00")
    srv.recordatorio()
    assert mundo.tg.textos[-1].startswith("📦 Hoy despachas 1 paquete\n")


def test_recordatorio_de_una_venta_de_antes_del_add_on(mundo):
    venta(mundo, 1, 501, envio_sin_limite())              # ya estaba cuando arrancó: no se avisó
    mundo.ml.plazos_de[501] = plazos(limite=HOY)
    srv = preparar(mundo)
    mundo.a_las("08:00")
    srv.recordatorio()
    assert mundo.tg.textos[-1].startswith("📦 Hoy despachas 1 paquete\n")


def test_recordatorio_avisa_de_lo_que_no_tiene_fecha(mundo, caplog):
    srv = preparar(mundo)
    venta(mundo, 1, 501, envio_sin_limite())              # Mercado Libre no dice para cuándo, por ningún lado
    srv.ciclo()
    mundo.tg.enviados.clear()
    mundo.a_las("08:00")
    with caplog.at_level(logging.INFO, logger="ventas"):
        srv.recordatorio()
    sin_fecha = ["❓ Sin fecha de despacho: 1 paquete. Mercado Libre no me dijo para cuándo; revísalo allá.",
                 "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x… × 1 · Ana Ruiz · falta imprimir su etiqueta"]
    (texto, sonido, _, _), = mundo.tg.enviados
    assert texto.split("\n") == sin_fecha and sonido is True
    assert "Recordatorio de despacho: 0 para hoy, 0 atrasado(s), 1 sin fecha." in caplog.text
    escribir(mundo, srv, "/despachos")
    assert mundo.tg.textos[-1].split("\n") == sin_fecha   # sin «Hoy no tienes paquetes»: no se sabe
    mundo.ml.envios[501] = envio_sin_limite(substatus="dropped_off")
    mundo.a_las("08:00", dia=22)
    srv.recordatorio()
    assert len(mundo.tg.enviados) == 2                    # ya lo dejaste: no lo repite al día siguiente


def test_comando_despachos(mundo):
    srv = preparar(mundo)
    escribir(mundo, srv, "/despachos")
    assert mundo.tg.textos[-1] == "Hoy no tienes paquetes por despachar."
    venta(mundo, 4, 504, envio(limite=MIERCOLES))
    escribir(mundo, srv, "/despachos")
    assert mundo.tg.textos[-1] == "Hoy no tienes paquetes por despachar.\n\nDespués: 1 para el mié 23 dic."
    venta(mundo, 1, 501, envio(substatus="printed", limite=HOY))
    escribir(mundo, srv, "/despachos")
    assert mundo.tg.textos[-1].startswith("📦 Hoy despachas 1 paquete\n")
    assert "recordatorio" not in mundo.estado.d["meta"]   # preguntar no gasta el recordatorio del día
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    escribir(mundo, srv, "/despachos")
    assert mundo.tg.textos[-1] == "No pude ver tus envíos: no contestó (ConnectionError)"


# ------------------------------------------------------------------ el stock
PP = "Filtro Polipropileno 5 Micras Purikor 2.5x10"
KIT = "Kit 3 Filtros Polipropileno 5 Micras Purikor"
SAL = "Sal en grano 25 kg"


def con_stock(m, **cantidades):
    """Deja las publicaciones PP, KIT y SAL con esas piezas."""
    datos = {"pp": ("MLM1001", PP), "kit": ("MLM1002", KIT), "sal": ("MLM1003", SAL)}
    for clave, n in cantidades.items():
        numero, titulo = datos[clave]
        m.ml.items[numero] = publicacion(numero, titulo, n)


def test_la_primera_revision_dice_lo_que_ya_esta_bajo(mundo):
    srv = preparar(mundo)
    con_stock(mundo, pp=40, kit=3, sal=5)
    mundo.ml.items["MLM1004"] = publicacion("MLM1004", "Plisado 1 micra", 0, status="paused",
                                            sub_status=["out_of_stock"])
    mundo.ml.items["MLM1005"] = publicacion("MLM1005", "Pausada a mano", 2, status="paused")
    actual = srv.revisar_stock()
    assert set(actual) == {"MLM1001", "MLM1002", "MLM1003", "MLM1004"}       # la pausada a mano no cuenta
    (texto, sonido, _, _), = mundo.tg.enviados
    assert sonido is False
    assert texto.split("\n") == ["📉 Publicaciones con 5 piezas o menos:", "• agotada — Plisado 1 micra",
                                 f"• 3 — {KIT}", f"• 5 — {SAL}", "", "Te aviso cuando otra baje a 5."]
    assert mundo.estado.d["stock"]["MLM1002"] == {"nivel": "bajo", "cantidad": 3, "titulo": KIT}
    assert srv.revisar_stock() is None and len(mundo.tg.enviados) == 1       # todavía no toca otra vez
    mundo.avanzar(61)
    assert srv.revisar_stock() is not None and len(mundo.tg.enviados) == 1   # nada cambió: nada que decir


def test_por_una_finalizada_no_pregunta_otra_vez_hasta_el_dia_siguiente(mundo):
    srv = preparar(mundo)
    con_stock(mundo, pp=40)
    mundo.ml.items["MLM0900"] = publicacion("MLM0900", "Publicación vieja", 0, status="closed")
    assert set(srv.revisar_stock()) == {"MLM1001"}
    mundo.avanzar(61)
    srv.revisar_stock()
    assert mundo.ml.consultadas == ["MLM1001", "MLM0900", "MLM1001"]
    mundo.avanzar(24 * 60)
    mundo.ml.items["MLM0900"] = publicacion("MLM0900", "Publicación vieja", 2)      # la reactivaste
    mundo.tg.enviados.clear()
    assert set(srv.revisar_stock()) == {"MLM1001", "MLM0900"}
    assert mundo.tg.textos == ["📉 Quedan 2 piezas de: Publicación vieja"]
    assert mundo.estado.d["meta"]["stock_cerradas"] == {}


def test_avisa_al_bajar_al_minimo_y_al_agotarse(mundo):
    srv = preparar(mundo)
    con_stock(mundo, pp=7)
    srv.revisar_stock()
    assert mundo.tg.enviados == []                       # nada bajo: la primera vez no dice nada
    for piezas, aviso in [(6, None), (5, f"📉 Quedan 5 piezas de: {PP}"), (4, None), (1, None),
                          (0, f"⛔ Se agotó: {PP}"), (0, None), (30, None), (1, f"📉 Queda 1 pieza de: {PP}")]:
        mundo.tg.enviados.clear()
        con_stock(mundo, pp=piezas)
        mundo.avanzar(61)
        srv.revisar_stock()
        assert mundo.tg.textos == ([aviso] if aviso else []), piezas


def test_agotada_y_pausada_por_mercado_libre(mundo):
    srv = preparar(mundo)
    con_stock(mundo, pp=2, kit=9)
    srv.revisar_stock()
    mundo.tg.enviados.clear()
    mundo.ml.items["MLM1001"] = publicacion("MLM1001", PP, 0, status="paused", sub_status=["out_of_stock"])
    con_stock(mundo, kit=5)
    mundo.avanzar(61)
    srv.revisar_stock()
    assert mundo.tg.textos == [f"⛔ Se agotó: {PP} (Mercado Libre la pausó)\n📉 Quedan 5 piezas de: {KIT}"]


def test_despues_de_una_venta_revisa_el_stock_sin_esperar(mundo):
    srv = preparar(mundo)
    con_stock(mundo, kit=6)
    srv.revisar_stock()
    venta(mundo, 1, 501, envio())
    con_stock(mundo, kit=5)
    mundo.avanzar(3)
    assert srv.revisar_stock() is None                   # sin venta nueva avisada, espera a la hora
    srv.ciclo()                                          # avisa la venta
    mundo.tg.enviados.clear()
    assert srv.revisar_stock() is not None
    assert mundo.tg.textos == [f"📉 Quedan 5 piezas de: {KIT}"]
    assert srv.revisar_stock() is None


def test_variantes_cada_una_con_su_stock(mundo):
    srv = preparar(mundo)
    mundo.ml.items["MLM2001"] = publicacion("MLM2001", "Portafiltro 10 pulgadas", 16,
                                            variantes=[(71, "Blanco", 9), (72, "Azul", 7)])
    srv.revisar_stock()
    mundo.ml.items["MLM2001"] = publicacion("MLM2001", "Portafiltro 10 pulgadas", 12,
                                            variantes=[(71, "Blanco", 9), (72, "Azul", 3)])
    mundo.avanzar(61)
    srv.revisar_stock()
    assert mundo.tg.textos == ["📉 Quedan 3 piezas de: Portafiltro 10 pulgadas (Azul)"]
    assert set(mundo.estado.d["stock"]) == {"MLM2001:71", "MLM2001:72"}


def test_sin_permiso_lo_dice_una_vez_y_sigue(mundo):
    srv = preparar(mundo)
    con_stock(mundo, kit=3)
    mundo.ml.sin_permiso = True
    assert srv.revisar_stock() is None
    (texto, _, _, _), = mundo.tg.enviados
    assert texto == "⚠️ Ventas Mercado Libre: no puedo avisarte del stock.\n\n" + PERMISO_STOCK
    assert "«Publicación y sincronización» en «Lectura»" in texto and mundo.ml.renovaciones == 1
    mundo.avanzar(61)
    srv.revisar_stock()
    assert len(mundo.tg.enviados) == 1 and mundo.ml.renovaciones == 1     # ni repite el aviso ni renueva el token
    escribir(mundo, srv, "/stock")
    assert mundo.tg.textos[-1] == PERMISO_STOCK and mundo.ml.renovaciones == 2   # al pedirlo, sí lo intenta
    mundo.ml.sin_permiso = False                          # ya le diste el permiso
    mundo.avanzar(61)
    srv.revisar_stock()
    assert mundo.tg.textos[-1].startswith("📉 Publicaciones con 5 piezas o menos:")
    assert "stock_sin_permiso" not in mundo.estado.d["meta"]


def test_permiso_nuevo_con_un_token_de_antes(mundo):
    srv = preparar(mundo)
    con_stock(mundo, kit=3)
    mundo.ml.sin_permiso, mundo.ml.permiso_al_renovar = True, True
    assert srv.revisar_stock() is not None and mundo.ml.renovaciones == 1
    assert mundo.tg.textos[0].startswith("📉 Publicaciones con 5 piezas o menos:")


def test_stock_si_mercado_libre_no_contesta_lo_intenta_en_10_min(mundo):
    srv = preparar(mundo)
    con_stock(mundo, kit=3)
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    assert srv.revisar_stock() is None and mundo.tg.enviados == []
    mundo.ml.caido = None
    mundo.avanzar(9)
    assert srv.revisar_stock() is None
    mundo.avanzar(2)
    assert srv.revisar_stock() is not None and len(mundo.tg.enviados) == 1


def test_stock_apagado_y_otro_minimo(mundo):
    srv = preparar(mundo)
    con_stock(mundo, kit=3, pp=9)
    mundo.cfg.stock_minimo = 0
    assert srv.revisar_stock() is None and mundo.ml.renovaciones == 0
    escribir(mundo, srv, "/stock")
    assert mundo.tg.textos[-1] == "Los avisos de stock están apagados (stock_minimo en 0)."
    mundo.cfg.stock_minimo = 10
    mundo.tg.enviados.clear()
    srv.revisar_stock()
    assert mundo.tg.textos[0].split("\n")[:3] == ["📉 Publicaciones con 10 piezas o menos:", f"• 3 — {KIT}",
                                                  f"• 9 — {PP}"]


def test_stock_en_simulacion_no_gasta_el_primer_aviso(mundo):
    sim = preparar(mundo, simular=True)
    con_stock(mundo, kit=3)
    assert sim.revisar_stock() is not None
    assert mundo.tg.enviados == [] and mundo.estado.d["stock"] == {}
    assert "stock_inicio" not in mundo.estado.d["meta"]
    real = mundo.servicio()
    mundo.avanzar(61)
    real.revisar_stock()
    assert mundo.tg.textos[-1].startswith("📉 Publicaciones con 5 piezas o menos:")


def test_comando_stock(mundo):
    srv = preparar(mundo)
    escribir(mundo, srv, "/stock")
    assert mundo.tg.textos[-1] == "No veo publicaciones activas."
    con_stock(mundo, pp=40, kit=3, sal=12)
    mundo.ml.items["MLM1004"] = publicacion("MLM1004", "Plisado 1 micra", 0, status="paused",
                                            sub_status=["out_of_stock"])
    escribir(mundo, srv, "/stock")
    assert mundo.tg.textos[-1].split("\n") == ["Stock de tus publicaciones:", "• agotada — Plisado 1 micra ⚠️",
                                               f"• 3 — {KIT} ⚠️", f"• 12 — {SAL}", f"• 40 — {PP}"]
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    escribir(mundo, srv, "/stock")
    assert mundo.tg.textos[-1] == "No pude revisar tu stock ahora; intenta en un rato."


def test_comando_autorizar_manda_una_liga_sin_dejar_de_trabajar(mundo):
    srv = preparar(mundo)
    escribir(mundo, srv, "/autorizar")
    texto, _, siempre, _ = mundo.tg.enviados[-1]
    assert siempre is True and texto.startswith("🔑 Ventas Mercado Libre: liga para autorizarlo otra vez")
    assert "https://auth.mercadolibre.com.mx/authorization?" in texto and "sigo con la autorización de ahora" in texto
    assert "aviso_autorizar" not in mundo.estado.d["meta"]
    a = dict(mundo.estado.d["autorizacion"])
    srv.canjear(f"https://ejemplo.com/ml?code=TG-nuevo&state={a['state']}")
    assert mundo.ml.canjes == [("TG-nuevo", a["verificador"])]
    assert srv.ciclo() is True


def test_ayuda_menciona_los_comandos(mundo):
    srv = preparar(mundo)
    escribir(mundo, srv, "/ayuda")
    for comando in ("/ultimas", "/despachos", "/stock", "/autorizar"):
        assert comando in mundo.tg.textos[-1]
