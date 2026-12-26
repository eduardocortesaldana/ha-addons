"""El servicio con piezas falsas: avisos, el botón «Imprimir», los avisos de Impresión, cancelaciones y comandos."""
import pytest
from conftest import PDF, apretar, envio, envio_sin_limite, escribir, orden, plazos, sla

from ventas import textos
from ventas.mercadolibre import ErrorMl, EtiquetaNoLista

ETIQUETA = "ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - {} [horizontal doble cara bn directo].pdf"


def preparar(m, simular=False, nc=True):
    """Primera vuelta sin ventas: el servicio toma nota y lo que llegue después es nuevo."""
    srv = m.servicio(simular=simular, nc=nc)
    assert srv.ciclo() is True
    m.tg.enviados.clear()
    m.tg.mensajes.clear()
    return srv


def nueva(m, numero, envio_id, estado_envio=None, **kw):
    m.ml.ordenes = [orden(numero, envio=envio_id, **kw)] + m.ml.ordenes
    if envio_id:
        m.ml.envios[envio_id] = estado_envio or envio()


def vendida(m, srv, numero=2000000000000001, envio_id=40000000001, **kw):
    """Una venta nueva con su etiqueta lista; devuelve el número de su mensaje."""
    nueva(m, numero, envio_id, **kw)
    srv.ciclo()
    return m.tg.ultimo()[0]


def impresa(m, srv, envio_id=40000000001):
    """Vende, aprieta «Imprimir» y devuelve (número del mensaje, id del aviso de Impresión)."""
    numero = vendida(m, srv, envio_id=envio_id)
    apretar(m, numero, srv)
    return numero, m.estado.d["envios"][str(envio_id)]["impresion"]["id"]


def abajo(m, numero):
    """El último renglón del mensaje (cómo va la etiqueta)."""
    return m.tg.mensajes[numero]["texto"].split("\n")[-1]


# ------------------------------------------------------------------ primera vuelta
def test_primera_vuelta_toma_nota_sin_avisar(mundo):
    nueva(mundo, 1, 500)
    srv = mundo.servicio()
    assert srv.ciclo() is True
    (texto, _, _, _), = mundo.tg.enviados
    assert "Tomé nota de 1 venta(s) que ya había" in texto
    assert mundo.estado.d["envios"]["500"]["base"] is True
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.ml.bajadas == []


def test_primera_vuelta_no_toma_nota_de_lo_que_no_se_ha_pagado(mundo):
    nueva(mundo, 1, 500, status="payment_in_process")
    srv = mundo.servicio()
    srv.ciclo()
    assert "500" not in mundo.estado.d["envios"]
    mundo.tg.enviados.clear()
    mundo.ml.ordenes = [orden(1, envio=500)]          # ya se pagó: es venta nueva
    srv.ciclo()
    assert mundo.tg.textos[0].startswith("🛒 Venta nueva") and mundo.ml.bajadas == []


# ------------------------------------------------------------------ venta nueva y su botón
def test_venta_nueva_trae_el_boton_y_no_baja_la_etiqueta(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    (texto, sonido, _, botones), = mundo.tg.enviados
    assert sonido is True
    assert texto.split("\n") == [
        "🛒 Venta nueva en Mercado Libre",
        "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco × 1 (SKU PRKPP2.5X10X5-3PK)",
        "Comprador: Ana Ruiz",
        "Total: $159.00",
        "Despacha a más tardar: mar 22 dic",
        "Venta #2000000000000001",
        "",
        "🏷️ Etiqueta lista para imprimir.",
    ]
    assert botones == [("🖨️ Imprimir etiqueta", "imp:40000000001")]
    # hasta que aprietas el botón no se baja: en Mercado Libre sigue «Imprimir etiqueta»
    srv.ciclo()
    assert mundo.ml.bajadas == [] and mundo.nc.archivos() == [] and len(mundo.tg.enviados) == 1
    assert mundo.estado.d["envios"]["40000000001"]["etiqueta"] == "lista"
    assert mundo.tg.mensajes[numero]["texto"] == texto


def test_al_apretar_baja_la_etiqueta_y_la_deja_para_impresion(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    apretar(mundo, numero, srv)
    assert mundo.tg.contestados[-1][1] == "Bajando la etiqueta…"
    assert mundo.ml.bajadas == [40000000001]
    nombre = ETIQUETA.format(40000000001)
    assert mundo.nc.archivos() == [nombre] and mundo.nc.carpetas["Imprimir"][nombre] == PDF
    assert abajo(mundo, numero) == "📨 La mandé a la impresora a las 12:00. En Mercado Libre ya cuenta como impresa."
    assert mundo.tg.boton(numero) is None
    reg = mundo.estado.d["envios"]["40000000001"]
    assert reg["bajada"] is True and reg["impresion"]["id"] == textos.id_aviso(nombre) and reg["veces"] == 1
    assert len(mundo.tg.enviados) == 1                      # todo pasa en el mismo mensaje
    srv.ciclo()
    assert mundo.ml.bajadas == [40000000001]               # aunque Mercado Libre ya la vea impresa: fui yo


def test_una_etiqueta_anotada_antes_se_imprime_como_dicen_las_opciones_de_ahora(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    reg = mundo.estado.d["envios"]["40000000001"]
    reg["archivo"] = ETIQUETA.format(40000000001).replace(" bn directo]", " directo]")     # así la anotó la 0.4.2
    assert "[horizontal doble cara directo]" in reg["archivo"]
    apretar(mundo, numero, srv)
    nombre = ETIQUETA.format(40000000001)
    assert mundo.nc.archivos() == [nombre] and "[horizontal doble cara bn directo]" in nombre
    assert reg["impresion"]["id"] == textos.id_aviso(nombre)       # y los avisos de Impresión le siguen llegando
    srv.aviso_impresion({"id": textos.id_aviso(nombre), "estado": "impreso",
                         "detalle": "2 págs · blanco y negro · doble cara (vuelta por el lado corto) · horizontal"})
    assert mundo.tg.mensajes[numero]["texto"].split("\n")[-1].startswith("✅ Impresa a las 12:00")


def test_la_etiqueta_sale_a_color_solo_si_se_pide(mundo):
    from dataclasses import replace
    mundo.cfg = replace(mundo.cfg, etiqueta_opciones="horizontal doble cara color")
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    apretar(mundo, numero, srv)
    assert mundo.nc.archivos() == [
        "ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 [horizontal doble cara color directo].pdf"]


def test_sin_opciones_la_etiqueta_tambien_va_en_blanco_y_negro(mundo):
    from dataclasses import replace
    mundo.cfg = replace(mundo.cfg, etiqueta_opciones="")          # lo de siempre de Impresión, pero sin color
    srv = preparar(mundo)
    apretar(mundo, vendida(mundo, srv), srv)
    assert mundo.nc.archivos() == ["ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 [bn directo].pdf"]


def test_los_avisos_de_impresion_cambian_la_tarjeta(mundo):
    srv = preparar(mundo)
    numero, aviso = impresa(mundo, srv)
    srv.aviso_impresion({"id": aviso, "estado": "imprimiendo", "detalle": "2 págs · color · doble cara"})
    assert abajo(mundo, numero) == "🖨️ Imprimiendo (2 págs · color · doble cara)…"
    mundo.avanzar(1)
    srv.aviso_impresion({"id": aviso, "estado": "esperando", "detalle": "no tiene papel"})
    assert abajo(mundo, numero).startswith("⏳ No sale: la impresora no tiene papel.")
    srv.aviso_impresion({"id": aviso, "estado": "impreso", "detalle": "2 págs · color · doble cara"})
    assert abajo(mundo, numero) == "✅ Impresa a las 12:01."
    assert mundo.tg.boton(numero) == ("🔁 Reimprimir", "imp:40000000001")
    srv.aviso_impresion({"id": "otro", "estado": "fallo"})        # de otro archivo: no cambia nada
    assert abajo(mundo, numero) == "✅ Impresa a las 12:01." and len(mundo.tg.enviados) == 1


def test_reimprimir_manda_otro_archivo(mundo):
    srv = preparar(mundo)
    numero, aviso = impresa(mundo, srv)
    srv.aviso_impresion({"id": aviso, "estado": "impreso"})
    apretar(mundo, numero, srv)
    otro = "ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 (2) [horizontal doble cara bn directo].pdf"
    assert sorted(mundo.nc.archivos()) == sorted([ETIQUETA.format(40000000001), otro])
    assert mundo.ml.bajadas == [40000000001, 40000000001]
    nuevo = mundo.estado.d["envios"]["40000000001"]["impresion"]["id"]
    assert nuevo == textos.id_aviso(otro) != aviso
    srv.aviso_impresion({"id": aviso, "estado": "perdido"})       # un aviso tardío de la vez anterior
    assert abajo(mundo, numero).startswith("📨 La mandé a la impresora")


def test_si_no_se_imprime_deja_volver_a_intentar(mundo):
    srv = preparar(mundo)
    numero, aviso = impresa(mundo, srv)
    srv.aviso_impresion({"id": aviso, "estado": "fallo", "detalle": "la impresora tiene papel atorado"})
    assert abajo(mundo, numero) == ("❌ No se imprimió: la impresora tiene papel atorado. Quedó en "
                                    "«Imprimir/No impresos».")
    assert mundo.tg.boton(numero) == ("🔁 Volver a intentar", "imp:40000000001")


@pytest.mark.parametrize("estado, detalle, renglon", [
    ("rechazado", "son 25 páginas y sin tarjeta imprimo hasta 20",
     "❌ Impresión no la imprimió: son 25 páginas y sin tarjeta imprimo hasta 20."),
    ("cancelado", "desde la impresora", "🚫 Se canceló la impresión (desde la impresora)."),
    ("perdido", None, "⚠️ Impresión se reinició y no sé si salió completa: revisa la impresora."),
    ("simulado", "1 pág", "🧪 Impresión está en simulación: no salió nada."),
])
def test_otros_avisos_de_impresion(mundo, estado, detalle, renglon):
    srv = preparar(mundo)
    numero, aviso = impresa(mundo, srv)
    srv.aviso_impresion({"id": aviso, "estado": estado, "detalle": detalle})
    assert abajo(mundo, numero) == renglon and mundo.tg.boton(numero) is not None


def test_si_impresion_no_dice_nada_se_avisa_en_la_tarjeta(mundo):
    srv = preparar(mundo)
    numero, _ = impresa(mundo, srv)
    mundo.avanzar(2)
    srv.revisar_impresiones()
    assert abajo(mundo, numero).startswith("📨")
    mundo.avanzar(2)
    srv.revisar_impresiones()
    assert abajo(mundo, numero).startswith("⚠️ Impresión no me ha dicho nada")
    assert "sigue en «Imprimir»" in abajo(mundo, numero) and mundo.tg.boton(numero) is None


def test_si_se_detuvo_mientras_la_bajaba_se_puede_volver_a_apretar(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    reg = mundo.estado.d["envios"]["40000000001"]
    reg.update(etiqueta="bajando", hora=mundo.ahora)          # como si el add-on se hubiera detenido ahí
    mundo.avanzar(4)
    srv.revisar_impresiones()
    assert abajo(mundo, numero) == "⚠️ Se interrumpió mientras la mandaba a imprimir: vuelve a intentarlo."
    assert mundo.tg.boton(numero) == ("🔁 Volver a intentar", "imp:40000000001")


def test_dos_toques_seguidos_no_la_mandan_dos_veces(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.tg.mensajes[numero]["botones"] = [("🖨️ Imprimir etiqueta", "imp:40000000001")]   # el botón viejo
    apretar(mundo, numero, srv)
    mundo.tg.mensajes[numero]["botones"] = [("🖨️ Imprimir etiqueta", "imp:40000000001")]
    apretar(mundo, numero, srv)
    assert mundo.ml.bajadas == [40000000001] and len(mundo.nc.archivos()) == 1
    assert mundo.tg.contestados[-1][1] == "Ya la estoy mandando a imprimir."


def test_lo_que_se_apreto_con_el_add_on_apagado_no_se_imprime(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    apretar(mundo, numero, srv, viejo=True)
    assert mundo.ml.bajadas == [] and "Me acabo de reiniciar" in mundo.tg.contestados[-1][1]
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:40000000001")


def test_un_boton_de_otro_chat_no_hace_nada(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    apretar(mundo, numero, srv, chat=555)
    assert mundo.ml.bajadas == [] and mundo.nc.archivos() == []


def test_si_mercado_libre_no_da_la_etiqueta(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.ml.etiquetas[40000000001] = EtiquetaNoLista("respuesta 400")
    apretar(mundo, numero, srv)
    assert abajo(mundo, numero).startswith("❌ Mercado Libre no me dio la etiqueta (respuesta 400).")
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:40000000001") and mundo.nc.archivos() == []
    del mundo.ml.etiquetas[40000000001]
    apretar(mundo, numero, srv)
    assert mundo.nc.archivos() == [ETIQUETA.format(40000000001)]


def test_si_el_envio_ya_salio_no_la_baja(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.tg.mensajes[numero]["botones"] = [("🖨️ Imprimir etiqueta", "imp:40000000001")]
    mundo.ml.envios[40000000001] = envio(status="shipped", substatus="in_hub")
    apretar(mundo, numero, srv)
    assert mundo.ml.bajadas == [] and abajo(mundo, numero) == ("📦 Ya no hay etiqueta que imprimir: el envío está "
                                                               "en camino.")


# ------------------------------------------------------------------ Nextcloud al apretar
def test_si_nextcloud_falla_se_puede_volver_a_intentar(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.nc.caido = RuntimeError("Nextcloud no contestó (ConnectionError)")
    apretar(mundo, numero, srv)
    assert abajo(mundo, numero) == "❌ No pude dejarla en Nextcloud (Nextcloud no contestó (ConnectionError))."
    assert mundo.tg.boton(numero) == ("🔁 Volver a intentar", "imp:40000000001")
    mundo.nc.caido = None
    mundo.ml.envios[40000000001] = envio(substatus="printed")   # la bajé yo: por eso Mercado Libre la ve impresa
    srv.ciclo()
    assert mundo.tg.boton(numero) == ("🔁 Volver a intentar", "imp:40000000001")    # no la da por «impresa fuera»
    apretar(mundo, numero, srv)
    assert mundo.nc.archivos() == [
        "ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 (2) [horizontal doble cara bn directo].pdf"]


def test_falta_la_carpeta_no_la_crea(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    del mundo.nc.carpetas["Imprimir"]
    apretar(mundo, numero, srv)
    assert "no encuentro la carpeta «Imprimir»" in abajo(mundo, numero) and "Imprimir" not in mundo.nc.carpetas


def test_contrasena_de_nextcloud_rechazada(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.nc.rechaza = True
    apretar(mundo, numero, srv)
    assert "rechazó el usuario o la contraseña del add-on" in abajo(mundo, numero)


def test_si_ya_estaba_en_nextcloud_no_la_duplica(mundo):
    srv = preparar(mundo)
    mundo.nc.carpetas["Imprimir"][ETIQUETA.format(40000000001)] = b"otra"
    numero = vendida(mundo, srv)
    apretar(mundo, numero, srv)
    assert mundo.nc.carpetas["Imprimir"][ETIQUETA.format(40000000001)] == b"otra"
    assert mundo.estado.d["envios"]["40000000001"]["etiqueta"] == "en_cola"


# ------------------------------------------------------------------ cuando Mercado Libre libera la etiqueta
def test_etiqueta_que_sale_poco_despues_aparece_en_el_mismo_aviso(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, estado_envio=envio(status="pending", substatus="buffered"))
    assert abajo(mundo, numero) == "🏷️ Mercado Libre todavía no libera la etiqueta; te la mando aquí en cuanto salga."
    assert mundo.tg.boton(numero) is None
    mundo.ml.envios[40000000001] = envio()
    mundo.avanzar(2)
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and abajo(mundo, numero) == "🏷️ Etiqueta lista para imprimir."
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:40000000001") and mundo.ml.bajadas == []


def test_etiqueta_retenida_dice_cuando_la_libera(mundo):
    srv = preparar(mundo)
    retenida = envio(status="pending", substatus="buffered")
    retenida["lead_time"]["buffering"] = {"date": "2026-12-23T00:00:00.000-06:00"}
    numero = vendida(mundo, srv, estado_envio=retenida)
    assert abajo(mundo, numero) == ("🏷️ Mercado Libre todavía no libera la etiqueta (la libera el mié 23 dic); te "
                                    "la mando aquí en cuanto salga.")


def test_etiqueta_que_sale_mucho_despues_llega_en_otro_mensaje(mundo):
    srv = preparar(mundo)
    primero = vendida(mundo, srv, numero=4, envio_id=600, estado_envio=envio(status="pending", substatus="buffered"))
    mundo.ml.envios[600] = envio()
    mundo.avanzar(120)
    srv.ciclo()
    assert len(mundo.tg.enviados) == 2
    texto, sonido, _, botones = mundo.tg.enviados[1]
    assert texto.split("\n") == ["🏷️ Ya puedes imprimir la etiqueta",
                                 "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco × 1",
                                 "Comprador: Ana Ruiz", "Despacha a más tardar: mar 22 dic", "Venta #4", "",
                                 "🏷️ Etiqueta lista para imprimir."]
    assert sonido is False and botones == [("🖨️ Imprimir etiqueta", "imp:600")]
    assert abajo(mundo, primero) == "🏷️ Su etiqueta ya salió: te la mandé en otro mensaje."


def test_etiqueta_por_imprimir_de_una_venta_que_ya_no_sale_entre_las_recientes(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, numero=18, envio_id=1006, estado_envio=envio(status="pending", substatus="buffered"))
    mundo.ml.ordenes = []
    mundo.ml.envios[1006] = envio()
    srv.ciclo()
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:1006")


def test_impresa_desde_mercado_libre_antes_del_aviso(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, numero=11, envio_id=1000, estado_envio=envio(substatus="printed"))
    assert abajo(mundo, numero) == "🏷️ Ya la imprimiste desde Mercado Libre."
    assert mundo.tg.boton(numero) == ("🔁 Reimprimir aquí", "imp:1000") and mundo.ml.bajadas == []


def test_impresa_desde_mercado_libre_despues_del_aviso(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.ml.envios[40000000001] = envio(substatus="printed")
    srv.ciclo()
    assert abajo(mundo, numero) == "🏷️ Ya la imprimiste desde Mercado Libre." and mundo.ml.bajadas == []
    assert mundo.estado.d["envios"]["40000000001"]["etiqueta"] == "por_fuera"
    apretar(mundo, numero, srv)                              # «Reimprimir aquí» sí la baja
    assert mundo.nc.archivos() == [ETIQUETA.format(40000000001)]


def test_ya_salio_sin_imprimirse_aqui(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, estado_envio=envio(status="pending", substatus="buffered"))
    mundo.ml.envios[40000000001] = envio(status="shipped", substatus="in_hub")
    srv.ciclo()
    assert abajo(mundo, numero) == "📦 Ya no hay etiqueta que imprimir: el envío está en camino."
    assert mundo.ml.bajadas == [] and mundo.estado.d["envios"]["40000000001"]["etiqueta"] == "no"


def test_full_no_lleva_etiqueta(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, estado_envio=envio(tipo="fulfillment", substatus=None))
    assert abajo(mundo, numero) == "📦 Va desde Full: la manda Mercado Libre." and mundo.tg.boton(numero) is None


def test_sin_envio_de_mercado_libre(mundo):
    srv = preparar(mundo)
    nueva(mundo, 14, None)
    srv.ciclo()
    assert mundo.tg.textos[0].endswith("🤝 No lleva envío de Mercado Libre: acuerda la entrega con el comprador.")
    assert mundo.estado.d["envios"]["orden-14"]["etiqueta"] == "sin_envio" and mundo.tg.enviados[0][3] is None


def test_sin_nextcloud_solo_avisa(mundo):
    srv = preparar(mundo, nc=False)
    mundo.ml.ordenes = [orden(15, envio=1003)]               # aunque Mercado Libre no conteste por el envío
    srv.ciclo()
    assert mundo.tg.textos[0].endswith("🏷️ Imprime su etiqueta desde Mercado Libre.") and mundo.ml.bajadas == []
    assert mundo.tg.enviados[0][3] is None


def test_si_no_puede_ver_el_envio_avisa_sin_fecha_y_luego_pone_el_boton(mundo):
    srv = preparar(mundo)
    mundo.ml.ordenes = [orden(16, envio=1004)]          # el envío todavía no contesta
    srv.ciclo()
    numero = mundo.tg.ultimo()[0]
    assert "Despacha a más tardar" not in mundo.tg.textos[0] and mundo.tg.boton(numero) is None
    mundo.ml.envios[1004] = envio()
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:1004")
    assert "Despacha a más tardar: mar 22 dic" in mundo.tg.mensajes[numero]["texto"].split("\n")


# ------------------------------------------------------------------ hasta cuándo se despacha
def test_si_el_envio_no_dice_el_dia_de_despacho_se_piden_sus_plazos(mundo, caplog):
    srv = preparar(mundo)
    mundo.ml.plazos_de[500] = plazos()
    nueva(mundo, 4, 500, envio_sin_limite())
    with caplog.at_level("INFO", logger="ventas"):
        srv.ciclo()
    numero, mensaje = mundo.tg.ultimo()
    assert mensaje["texto"].split("\n") == [
        "🛒 Venta nueva en Mercado Libre",
        "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco × 1 (SKU PRKPP2.5X10X5-3PK)",
        "Comprador: Ana Ruiz", "Total: $159.00", "Despacha a más tardar: lun 28 dic", "Venta #4", "",
        "🏷️ Etiqueta lista para imprimir."]
    assert mundo.ml.pedidos == [("plazos", 500)]          # con sus plazos bastó: no hizo falta el sla
    reg = mundo.estado.d["envios"]["500"]
    assert (reg["limite"], reg["dia"], reg["limite_de"]) == ("lun 28 dic", "2026-12-28", "plazos")
    assert "plazos_en" not in reg
    assert "Envío 500: se despacha a más tardar el 2026-12-28, según sus plazos (lead_time)." in caplog.text
    assert "Ana" not in caplog.text                       # en el registro, números; nunca nombres
    srv.ciclo()
    mundo.avanzar(90)
    srv.ciclo()
    assert mundo.ml.pedidos == [("plazos", 500)]          # ya lo sabe: no vuelve a preguntar
    assert len(mundo.tg.enviados) == 1


def test_si_tampoco_viene_en_sus_plazos_se_usa_el_plazo_de_despacho(mundo):
    srv = preparar(mundo)
    mundo.ml.plazos_de[500] = {"option_id": 7}            # contesta, pero sin el día límite
    mundo.ml.sla_de[500] = sla()
    nueva(mundo, 4, 500, envio_sin_limite())
    srv.ciclo()
    assert "Despacha a más tardar: lun 28 dic" in mundo.tg.ultimo()[1]["texto"].split("\n")
    assert mundo.ml.pedidos == [("plazos", 500), ("sla", 500)]
    assert mundo.estado.d["envios"]["500"]["limite_de"] == "sla"


def test_el_dia_de_despacho_que_llega_despues_se_pone_en_el_mismo_aviso(mundo, caplog):
    srv = preparar(mundo)
    nueva(mundo, 4, 500, envio_sin_limite())              # Mercado Libre todavía no lo dice por ningún lado
    with caplog.at_level("WARNING", logger="ventas"):
        srv.ciclo()
    numero, mensaje = mundo.tg.ultimo()
    assert "Despacha a más tardar" not in mensaje["texto"]
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:500")
    assert mundo.ml.pedidos == [("plazos", 500), ("sla", 500)]
    assert "no dice hasta cuándo se despacha el envío 500; le pregunto otra vez en 30 min" in caplog.text
    srv.ciclo()
    mundo.avanzar(29)
    srv.ciclo()
    assert len(mundo.ml.pedidos) == 2                     # no insiste en cada vuelta
    mundo.ml.plazos_de[500] = plazos()
    mundo.avanzar(2)
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1                    # el mismo mensaje: no suena otra vez
    lineas = mundo.tg.mensajes[numero]["texto"].split("\n")
    assert lineas[-4:] == ["Despacha a más tardar: lun 28 dic", "Venta #4", "", "🏷️ Etiqueta lista para imprimir."]
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:500")
    reg = mundo.estado.d["envios"]["500"]
    assert reg["limite"] == "lun 28 dic" and "plazos_en" not in reg
    pedidos = len(mundo.ml.pedidos)
    mundo.avanzar(60)
    srv.ciclo()
    assert len(mundo.ml.pedidos) == pedidos and len(mundo.tg.enviados) == 1


def test_un_aviso_que_salio_sin_el_dia_con_la_version_anterior_lo_recibe(mundo):
    srv = preparar(mundo)
    nueva(mundo, 4, 500, envio_sin_limite())
    srv.ciclo()
    numero = mundo.tg.ultimo()[0]
    reg = mundo.estado.d["envios"]["500"]
    for clave in ("plazos_en", "dia", "limite_de"):      # como lo dejó la 0.4.1: avisada, sin el día y sin más
        reg.pop(clave, None)
    assert reg["etiqueta"] == "lista" and "limite" not in reg
    mundo.ml.plazos_de[500] = plazos()
    srv = mundo.servicio()                                # el add-on arranca ya actualizado
    srv.ciclo()
    assert len([x for x in mundo.tg.textos if x.startswith("🛒")]) == 1
    assert mundo.tg.mensajes[numero]["texto"].split("\n")[-4:] == [
        "Despacha a más tardar: lun 28 dic", "Venta #4", "", "🏷️ Etiqueta lista para imprimir."]
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:500")


def test_una_venta_que_ya_se_mando_a_imprimir_tambien_recibe_su_dia_de_despacho(mundo):
    srv = preparar(mundo)
    nueva(mundo, 4, 500, envio_sin_limite())
    srv.ciclo()
    numero = mundo.tg.ultimo()[0]
    apretar(mundo, numero, srv)                           # ya no es una etiqueta «por imprimir»
    assert mundo.estado.d["envios"]["500"]["etiqueta"] not in ("pendiente", "lista", "no_baja")
    mundo.ml.envios[500] = envio_sin_limite(substatus="printed")
    mundo.ml.plazos_de[500] = plazos()
    srv.ciclo()
    assert "Despacha a más tardar" not in mundo.tg.mensajes[numero]["texto"]     # acaba de preguntar: espera
    mundo.avanzar(31)
    srv.ciclo()
    assert "Despacha a más tardar: lun 28 dic" in mundo.tg.mensajes[numero]["texto"].split("\n")
    assert len([x for x in mundo.tg.textos if x.startswith("🛒")]) == 1


def test_deja_de_preguntar_el_dia_de_despacho_cuando_el_paquete_ya_salio(mundo):
    srv = preparar(mundo)
    nueva(mundo, 4, 500, envio_sin_limite())
    srv.ciclo()
    numero = mundo.tg.ultimo()[0]
    apretar(mundo, numero, srv)
    mundo.ml.envios[500] = envio_sin_limite(substatus="dropped_off")     # ya lo dejaste en la agencia
    mundo.ml.plazos_de[500] = plazos()
    pedidos, vistos = len(mundo.ml.pedidos), len(mundo.ml.vistos)
    mundo.avanzar(31)
    srv.ciclo()
    assert mundo.estado.d["envios"]["500"]["limite_no"] is True
    assert len(mundo.ml.pedidos) == pedidos and len(mundo.ml.vistos) == vistos + 1
    mundo.avanzar(31)
    srv.ciclo()
    assert len(mundo.ml.vistos) == vistos + 1             # ni siquiera vuelve a ver el envío
    assert "Despacha a más tardar" not in mundo.tg.mensajes[numero]["texto"]


def test_etiqueta_retenida_con_las_fechas_en_sus_plazos(mundo):
    srv = preparar(mundo)
    mundo.ml.plazos_de[40000000001] = plazos(limite="2026-12-29T00:00:00.000-06:00",
                                             liberan="2026-12-26T00:00:00.000-06:00")
    numero = vendida(mundo, srv, estado_envio=envio_sin_limite(status="pending", substatus="buffered"))
    lineas = mundo.tg.mensajes[numero]["texto"].split("\n")
    assert "Despacha a más tardar: mar 29 dic" in lineas                  # el límite, no el día en que la liberan
    assert lineas[-1] == ("🏷️ Mercado Libre todavía no libera la etiqueta (la libera el sáb 26 dic); te la mando "
                          "aquí en cuanto salga.")


def test_el_dia_que_ya_se_sabia_no_se_cambia_por_uno_peor(mundo):
    srv = preparar(mundo)
    mundo.ml.plazos_de[500] = plazos()
    retenida = envio_sin_limite(status="pending", substatus="buffered")
    retenida["lead_time"]["buffering"] = {"date": "2026-12-26T00:00:00.000-06:00"}
    nueva(mundo, 4, 500, retenida)
    srv.ciclo()
    numero = mundo.tg.ultimo()[0]
    assert "Despacha a más tardar: lun 28 dic" in mundo.tg.mensajes[numero]["texto"].split("\n")
    mundo.ml.plazos_de[500] = ErrorMl("no contestó (ConnectionError)")
    mundo.avanzar(5)
    srv.ciclo()                                           # el envío a secas solo trae el día en que la liberan
    assert "Despacha a más tardar: lun 28 dic" in mundo.tg.mensajes[numero]["texto"].split("\n")
    assert mundo.estado.d["envios"]["500"]["limite_de"] == "plazos"
    con_limite = envio(status="pending", substatus="buffered", limite="2026-12-30T00:00:00.000-06:00")
    mundo.ml.envios[500] = con_limite                     # Mercado Libre lo cambió y ahora sí lo trae el envío
    mundo.avanzar(5)
    srv.ciclo()
    assert "Despacha a más tardar: mié 30 dic" in mundo.tg.mensajes[numero]["texto"].split("\n")
    assert mundo.tg.mensajes[numero]["texto"].count("Despacha a más tardar") == 1


def test_sin_nextcloud_tambien_dice_el_dia_de_despacho(mundo):
    srv = preparar(mundo, nc=False)
    mundo.ml.plazos_de[500] = plazos()
    nueva(mundo, 4, 500, envio_sin_limite())
    srv.ciclo()
    assert "Despacha a más tardar: lun 28 dic" in mundo.tg.textos[0].split("\n")


def test_ultimas_con_el_dia_que_vino_en_los_plazos(mundo):
    srv = preparar(mundo)
    mundo.ml.plazos_de[500] = plazos()
    nueva(mundo, 4, 500, envio_sin_limite())
    srv.ciclo()
    escribir(mundo, srv, "/ultimas")
    assert mundo.tg.textos[-1].endswith("etiqueta por imprimir · despacha a más tardar lun 28 dic")


def test_aviso_que_no_sale_se_intenta_en_la_proxima_vuelta(mundo):
    srv = preparar(mundo)
    nueva(mundo, 30, 1500)
    mundo.tg.caido = True
    srv.ciclo()
    assert mundo.tg.enviados == [] and not mundo.estado.d["envios"]["1500"].get("avisada")
    mundo.tg.caido = False
    srv.ciclo()
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.tg.enviados[0][3] == [("🖨️ Imprimir etiqueta", "imp:1500")]


def test_tarjeta_que_no_se_pudo_cambiar_se_cambia_despues(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, estado_envio=envio(status="pending", substatus="buffered"))
    mundo.ml.envios[40000000001] = envio()
    mundo.tg.caido = True
    srv.ciclo()
    assert mundo.estado.d["envios"]["40000000001"].get("redibujar") is True
    mundo.tg.caido = False
    srv.ciclo()
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:40000000001")


# ------------------------------------------------------------------ carritos
def test_carrito_un_solo_aviso_y_una_etiqueta(mundo):
    srv = preparar(mundo)
    mundo.ml.ordenes = [orden(5, envio=700, titulo="Filtro Polipropileno", sku="PRKPP", total=70.63),
                        orden(6, envio=700, titulo="Filtro Carbon Activado", sku="PRKCTO", total=102.45)]
    mundo.ml.envios[700] = envio()
    srv.ciclo()
    (texto, _, _, _), = mundo.tg.enviados
    assert "• Filtro Polipropileno × 1 (SKU PRKPP)" in texto and "• Filtro Carbon Activado × 1 (SKU PRKCTO)" in texto
    assert "Total: $173.08" in texto and "Ventas #5, #6" in texto
    apretar(mundo, mundo.tg.ultimo()[0], srv)
    assert mundo.nc.archivos() == ["ML 2 productos - Ana Ruiz - 700 [horizontal doble cara bn directo].pdf"]
    assert mundo.ml.bajadas == [700]


def test_varias_piezas(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv, numero=7, envio_id=701, cantidad=6, titulo="Filtro Polipropileno", total=423.78)
    assert "• Filtro Polipropileno × 6" in mundo.tg.textos[0]
    apretar(mundo, numero, srv)
    assert mundo.nc.archivos() == ["ML Filtro Polipropileno x6 - Ana Ruiz - 701 [horizontal doble cara bn directo].pdf"]


# ------------------------------------------------------------------ cancelaciones
def test_cancelada_despues_de_mandar_a_imprimir(mundo):
    srv = preparar(mundo)
    numero, _ = impresa(mundo, srv)
    mundo.ml.ordenes = [orden(2000000000000001, envio=40000000001, status="cancelled")]
    mundo.ml.envios[40000000001] = envio(status="cancelled", substatus=None)
    srv.ciclo()
    texto, sonido, _, _ = mundo.tg.enviados[1]
    assert texto.startswith("❌ Se canceló una venta de Mercado Libre") and sonido is True
    assert texto.endswith("No la mandes. Ya habías mandado a imprimir su etiqueta: si ya salió, tírala.")
    assert abajo(mundo, numero) == "🚫 Se canceló: no la mandes. Si su etiqueta ya salió, tírala."
    assert mundo.tg.boton(numero) is None
    srv.ciclo()
    assert len(mundo.tg.enviados) == 2


def test_cancelada_antes_de_imprimir(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    mundo.ml.ordenes = [orden(2000000000000001, envio=40000000001, status="cancelled")]
    srv.ciclo()
    assert mundo.tg.textos[1].endswith("No la mandes ni imprimas su etiqueta.")
    assert abajo(mundo, numero) == "🚫 Se canceló: no la mandes." and mundo.tg.boton(numero) is None
    mundo.tg.mensajes[numero]["botones"] = [("🖨️ Imprimir etiqueta", "imp:40000000001")]   # un botón que quedó
    apretar(mundo, numero, srv)
    assert mundo.ml.bajadas == [] and mundo.tg.contestados[-1][1] == "Esa venta se canceló: no imprimo su etiqueta."


def test_cancelada_antes_de_avisar_no_dice_nada(mundo):
    srv = preparar(mundo)
    nueva(mundo, 10, 802, status="cancelled")
    srv.ciclo()
    assert mundo.tg.enviados == [] and mundo.nc.archivos() == []


# ------------------------------------------------------------------ simulación
def test_simulacion_no_avisa_ni_baja_y_no_tapa_las_reales(mundo):
    sim = preparar(mundo, simular=True)
    nueva(mundo, 24, 1200)
    sim.ciclo()
    assert mundo.tg.enviados == [] and mundo.ml.bajadas == []
    assert "1200" in mundo.estado.d["envios_sim"] and mundo.estado.d["envios"] == {}
    sim.telegram({"update_id": 7, "callback_query": {"id": "c", "data": "imp:1200", "from": {"id": 123456789},
                                                     "message": {"chat": {"id": 123456789}}}})
    assert mundo.ml.bajadas == [] and mundo.tg.contestados[-1][1] == "Estoy en simulación: no bajo etiquetas."
    real = mundo.servicio()
    real.ciclo()                    # primera vuelta real: toma nota, no avisa lo que ya había
    assert mundo.nc.archivos() == [] and "Tomé nota de 1 venta(s)" in mundo.tg.textos[0]


# ------------------------------------------------------------------ comandos
def test_ultimas(mundo):
    srv = preparar(mundo)
    numero = vendida(mundo, srv)
    nueva(mundo, 3, 501, fecha="2026-12-21T11:00:00.000-06:00", titulo="Sal en grano 25 kg")
    srv.ciclo()
    apretar(mundo, numero, srv)
    escribir(mundo, srv, "/ultimas")
    texto = mundo.tg.textos[-1]
    assert texto.split("\n")[0] == "Tus últimas ventas:"
    assert ("• 21 dic 11:00 · Sal en grano 25 kg × 1 · etiqueta por imprimir · despacha a más tardar mar 22 dic"
            in texto)
    assert ("• 21 dic 10:00 · Kit 3 Filtros Polipropileno 5 Micras Pu… × 1 · imprimiéndose · despacha a más tardar "
            "mar 22 dic") in texto


def test_start_y_lo_que_no_entiende(mundo):
    srv = preparar(mundo)
    escribir(mundo, srv, "/start")
    assert mundo.tg.textos[-1].startswith("Aquí te llega cada venta nueva de Mercado Libre")
    escribir(mundo, srv, "hola")
    assert mundo.tg.textos[-1].startswith("No entiendo mensajes")
    assert mundo.estado.d["meta"]["tg_desde"] == mundo.update_id + 1


def test_sin_chat_configurado_start_dice_el_numero(mundo):
    mundo.tg.lugar = None
    srv = mundo.servicio()
    escribir(mundo, srv, "/start", chat=6900000001)
    assert mundo.tg.otros == [(6900000001, "Tu número de chat es 6900000001. Ponlo en «Chat de Telegram» "
                                           "(telegram_chat) en la configuración del add-on y reinícialo.")]


def test_mensajes_de_otros_chats_se_ignoran(mundo):
    srv = preparar(mundo)
    escribir(mundo, srv, "/ultimas", chat=555)
    assert mundo.tg.enviados == [] and mundo.tg.otros == []


def test_ventas_viejas_no_se_avisan(mundo):
    srv = preparar(mundo)
    nueva(mundo, 25, 1300, fecha="2026-11-10T10:00:00.000-06:00")
    srv.ciclo()
    assert mundo.tg.enviados == [] and mundo.ml.bajadas == []


def test_lo_viejo_se_borra(mundo):
    srv = preparar(mundo)
    nueva(mundo, 26, 1301)
    srv.ciclo()
    mundo.ml.ordenes = []
    mundo.avanzar(46 * 24 * 60)
    srv.ciclo()
    assert "1301" not in mundo.estado.d["envios"]


def test_mercado_libre_caido_avisa_a_la_media_hora(mundo):
    srv = preparar(mundo)
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    assert srv.ciclo() is False
    assert mundo.tg.enviados == []
    mundo.avanzar(31)
    srv.ciclo()
    assert "no he podido revisar tus ventas (no contestó (ConnectionError)), desde las 12:00" in mundo.tg.textos[0]
    mundo.ml.caido = None
    assert srv.ciclo() is True
    assert "ya puedo revisar tus ventas otra vez" in mundo.tg.textos[-1]


# ------------------------------------------------------------------ autorización
def test_sin_autorizacion_manda_la_liga_una_vez_al_dia(mundo):
    mundo.ml.autorizado = False
    srv = mundo.servicio()
    assert srv.ciclo() is False and srv.ciclo() is False
    (texto, _, siempre, _), = mundo.tg.enviados
    assert siempre is True
    liga = srv.liga()
    assert liga in texto       # la misma liga mientras no se use
    assert liga.startswith("https://auth.mercadolibre.com.mx/authorization?response_type=code")
    assert "client_id=1234567890123456" in liga and "redirect_uri=https%3A%2F%2Fejemplo.com%2Fml" in liga
    assert "code_challenge_method=S256" in liga
    mundo.avanzar(24 * 60 + 1)
    srv.ciclo()
    assert len(mundo.tg.enviados) == 2 and srv.liga() != liga    # otro día: liga nueva


def test_autorizacion_vencida(mundo):
    srv = preparar(mundo)
    mundo.ml.sin_autorizacion = True
    assert srv.ciclo() is False
    assert "ya no acepta la autorización del add-on" in mundo.tg.textos[0]


def test_canjear_con_la_direccion_completa(mundo):
    mundo.ml.autorizado = False
    srv = mundo.servicio()
    srv.ciclo()
    a = dict(mundo.estado.d["autorizacion"])
    with pytest.raises(ErrorMl, match="no es de la última liga"):
        srv.canjear("https://ejemplo.com/ml?code=TG-abc-123&state=otra")
    srv.canjear(f"https://ejemplo.com/ml?code=TG-abc-123&state={a['state']}")
    assert mundo.ml.canjes == [("TG-abc-123", a["verificador"])]
    assert mundo.estado.d["autorizacion"] == {} and "aviso_autorizar" not in mundo.estado.d["meta"]
    assert mundo.tg.textos[-1] == "✅ Ventas Mercado Libre quedó conectado a la cuenta TIENDA_EJEMPLO."
    assert mundo.estado.d["ml"]["apodo"] == "TIENDA_EJEMPLO"


def test_canjear_solo_el_codigo_y_sin_pkce(mundo):
    mundo.cfg.pkce = False
    mundo.ml.autorizado = False
    srv = mundo.servicio()
    srv.ciclo()
    assert "code_challenge" not in srv.liga()
    srv.canjear("TG-5b9032b4e4b0714aed1f959f-8035443")
    assert mundo.ml.canjes == [("TG-5b9032b4e4b0714aed1f959f-8035443", None)]


def test_canjear_algo_que_no_es_codigo(mundo):
    srv = mundo.servicio()
    with pytest.raises(ErrorMl, match="no encuentro el código"):
        srv.canjear("hola")


# ------------------------------------------------------------------ probar y la hoja de prueba
def test_probar_manda_el_resumen_y_ofrece_la_hoja_de_prueba(mundo):
    nueva(mundo, 2000000000000001, 40000000001, envio(status="delivered", substatus=None, tipo="drop_off"),
          fecha="2026-12-17T10:54:31.000-06:00")
    srv = mundo.servicio(simular=True)
    srv.probar()
    (texto, _, siempre, _), (oferta, _, _, botones) = mundo.tg.enviados
    assert siempre is True
    assert "Mercado Libre: conectado como TIENDA_EJEMPLO." in texto
    assert "• 17 dic 10:54 · pagada · envío delivered (drop_off) · Kit 3 Filtros Polipropileno 5 Micras Pu…" in texto
    assert "Nextcloud: veo la carpeta «Imprimir»." in texto and "Telegram: si lees esto, funciona." in texto
    assert oferta.startswith("🧪 Hoja de prueba") and botones == [("🖨️ Imprimir hoja de prueba", "prueba")]
    assert mundo.ml.bajadas == [] and mundo.nc.archivos() == []


def test_hoja_de_prueba_por_el_mismo_camino_que_las_etiquetas(mundo):
    srv = mundo.servicio(simular=True)          # probar deja el add-on en simular: la prueba igual se puede
    srv.probar()
    numero = mundo.tg.ultimo()[0]
    apretar(mundo, numero, srv)
    nombre = "Prueba Ventas ML 2026-12-21 12.00.00 [horizontal doble cara bn directo].pdf"
    assert mundo.nc.archivos() == [nombre] and mundo.nc.carpetas["Imprimir"][nombre].startswith(b"%PDF-1.4")
    assert mundo.tg.mensajes[numero]["texto"].endswith("📨 La mandé a la impresora a las 12:00.")
    srv.aviso_impresion({"id": textos.id_aviso(nombre), "estado": "impreso"})
    assert mundo.tg.mensajes[numero]["texto"].endswith("✅ Impresa a las 12:00. Así van a salir las etiquetas.")
    assert mundo.tg.boton(numero) == ("🔁 Otra vez", "prueba") and mundo.ml.bajadas == []


def test_probar_sin_nextcloud_no_ofrece_la_hoja(mundo):
    srv = mundo.servicio(simular=True, nc=False)
    srv.probar()
    assert len(mundo.tg.enviados) == 1


def test_probar_sin_autorizar_manda_la_liga(mundo):
    mundo.ml.autorizado = False
    srv = mundo.servicio(simular=True)
    srv.probar()
    assert "falta autorizarlo" in mundo.tg.textos[0] and "auth.mercadolibre.com.mx" in mundo.tg.textos[-1]


# ------------------------------------------------------------------ con el cliente de Mercado Libre de verdad
class RespuestaFalsa:
    def __init__(self, cuerpo):
        self.status_code = 200 if cuerpo is not None else 404
        self.ok = cuerpo is not None
        self._cuerpo = cuerpo if cuerpo is not None else {"message": "not found"}
        self.content, self.text = b"", ""

    def json(self):
        return self._cuerpo


class RedFalsa:
    """Contesta por ruta, como api.mercadolibre.com; lo que no está, 404."""

    def __init__(self):
        self.rutas, self.pedidas = {}, []

    def get(self, url, params=None, headers=None, timeout=None):
        ruta = url.replace("https://api.mercadolibre.com", "")
        self.pedidas.append((ruta, (headers or {}).get("x-format-new")))
        return RespuestaFalsa(self.rutas.get(ruta))


def test_el_dia_de_despacho_con_el_cliente_de_mercado_libre_de_verdad(mundo):
    from ventas.mercadolibre import MercadoLibre
    from ventas.servicio import Servicio
    red = RedFalsa()
    tokens = {"access_token": "APP_USR-prueba", "refresh_token": "TG-prueba", "expira": mundo.ahora + 3600,
              "user_id": 99}
    cliente = MercadoLibre("1234567890123456", "secreto", "https://ejemplo.com/ml", tokens, guardar=lambda: None,
                           sesion=red, reloj=lambda: mundo.ahora)
    srv = Servicio(mundo.cfg, mundo.estado, cliente, mundo.nc, mundo.tg, reloj=lambda: mundo.ahora)
    red.rutas["/orders/search"] = {"results": []}
    assert srv.ciclo() is True
    mundo.tg.enviados.clear()
    mundo.tg.mensajes.clear()
    red.rutas["/orders/search"] = {"results": [orden(4, envio=500)]}
    red.rutas["/shipments/500"] = envio_sin_limite()      # el envío a secas no dice hasta cuándo se despacha
    red.rutas["/shipments/500/lead_time"] = plazos()      # sus plazos sí
    srv.ciclo()
    numero, mensaje = mundo.tg.ultimo()
    assert "Despacha a más tardar: lun 28 dic" in mensaje["texto"].split("\n")
    assert mundo.tg.boton(numero) == ("🖨️ Imprimir etiqueta", "imp:500")
    assert [r for r in red.pedidas if r[0].startswith("/shipments")] == [
        ("/shipments/500", "true"), ("/shipments/500/lead_time", "true")]
    # y si un día tampoco viene en sus plazos, lo saca del plazo de despacho
    red.rutas["/orders/search"] = {"results": [orden(5, envio=501), orden(4, envio=500)]}
    red.rutas["/shipments/501"] = envio_sin_limite()
    red.rutas["/shipments/501/sla"] = sla("2026-12-29T23:59:59-06:00")
    srv.ciclo()
    assert "Despacha a más tardar: mar 29 dic" in mundo.tg.ultimo()[1]["texto"].split("\n")
    assert ("/shipments/501/sla", "true") in red.pedidas
