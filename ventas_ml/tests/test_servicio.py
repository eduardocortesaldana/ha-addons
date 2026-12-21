import pytest
from conftest import PDF, envio, orden

from ventas.mercadolibre import ErrorMl, EtiquetaNoLista

ETIQUETA = "ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - {} [horizontal doble cara].pdf"


def preparar(m, simular=False, nc=True):
    """Primera vuelta sin ventas: el servicio toma nota y lo que llegue después es nuevo."""
    srv = m.servicio(simular=simular, nc=nc)
    assert srv.ciclo() is True
    m.tg.enviados.clear()
    return srv


def nueva(m, numero, envio_id, estado_envio=None, **kw):
    m.ml.ordenes = [orden(numero, envio=envio_id, **kw)] + m.ml.ordenes
    if envio_id:
        m.ml.envios[envio_id] = estado_envio or envio()


# ------------------------------------------------------------------ primera vuelta
def test_primera_vuelta_toma_nota_sin_avisar(mundo):
    nueva(mundo, 1, 500)
    srv = mundo.servicio()
    assert srv.ciclo() is True
    assert mundo.nc.archivos() == [] and mundo.ml.bajadas == []
    (texto, _, _), = mundo.tg.enviados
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
    assert mundo.tg.textos[0].startswith("🛒 Venta nueva") and mundo.nc.archivos() == [ETIQUETA.format(500)]


# ------------------------------------------------------------------ venta nueva
def test_venta_nueva_avisa_y_deja_la_etiqueta(mundo):
    srv = preparar(mundo)
    nueva(mundo, 2000000000000001, 40000000001)
    srv.ciclo()
    (texto, sonido, _), = mundo.tg.enviados
    assert sonido is True
    assert texto.split("\n") == [
        "🛒 Venta nueva en Mercado Libre",
        "• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco × 1 (SKU PRKPP2.5X10X5-3PK)",
        "Comprador: Ana Ruiz",
        "Total: $159.00",
        "Despacha a más tardar: mar 22 dic",
        "Venta #2000000000000001",
        "",
        "🏷️ Su etiqueta te llega aquí, con su tarjeta para imprimirla, en cuanto Mercado Libre la libere.",
    ]
    assert mundo.nc.archivos() == [ETIQUETA.format(40000000001)]
    assert mundo.nc.carpetas["Imprimir"][ETIQUETA.format(40000000001)] == PDF
    reg = mundo.estado.d["envios"]["40000000001"]
    assert reg["etiqueta"] == "subida" and reg["avisada"] is True
    srv.ciclo()      # no repite nada
    assert len(mundo.tg.enviados) == 1 and len(mundo.nc.archivos()) == 1 and mundo.ml.bajadas == [40000000001]


def test_sin_sonido_si_asi_se_pide(mundo):
    mundo.cfg.sonido = False
    srv = preparar(mundo)
    nueva(mundo, 3, 501)
    srv.ciclo()
    assert mundo.tg.enviados[0][1] is False


def test_etiqueta_que_mercado_libre_todavia_no_libera(mundo):
    srv = preparar(mundo)
    nueva(mundo, 4, 600, envio(status="pending", substatus="buffered"))
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.nc.archivos() == [] and mundo.ml.bajadas == []
    mundo.ml.envios[600] = envio()
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.nc.archivos() == [ETIQUETA.format(600)]


def test_carrito_un_solo_aviso_y_una_etiqueta(mundo):
    srv = preparar(mundo)
    mundo.ml.ordenes = [orden(5, envio=700, titulo="Filtro Polipropileno", sku="PRKPP", total=70.63),
                        orden(6, envio=700, titulo="Filtro Carbon Activado", sku="PRKCTO", total=102.45)]
    mundo.ml.envios[700] = envio()
    srv.ciclo()
    (texto, _, _), = mundo.tg.enviados
    assert "• Filtro Polipropileno × 1 (SKU PRKPP)" in texto and "• Filtro Carbon Activado × 1 (SKU PRKCTO)" in texto
    assert "Total: $173.08" in texto and "Ventas #5, #6" in texto
    assert mundo.nc.archivos() == ["ML 2 productos - Ana Ruiz - 700 [horizontal doble cara].pdf"]
    assert mundo.ml.bajadas == [700]


def test_varias_piezas(mundo):
    srv = preparar(mundo)
    nueva(mundo, 7, 701, cantidad=6, titulo="Filtro Polipropileno", total=423.78)
    srv.ciclo()
    assert "• Filtro Polipropileno × 6" in mundo.tg.textos[0]
    assert mundo.nc.archivos() == ["ML Filtro Polipropileno x6 - Ana Ruiz - 701 [horizontal doble cara].pdf"]


# ------------------------------------------------------------------ cancelaciones
def test_cancelada_despues_de_dejar_la_etiqueta(mundo):
    srv = preparar(mundo)
    nueva(mundo, 8, 800)
    srv.ciclo()
    mundo.ml.ordenes = [orden(8, envio=800, status="cancelled")]
    mundo.ml.envios[800] = envio(status="cancelled", substatus=None)
    srv.ciclo()
    texto, sonido, _ = mundo.tg.enviados[1]
    assert texto.startswith("❌ Se canceló una venta de Mercado Libre") and sonido is True
    assert "no la imprimas y, si ya salió, tírala" in texto
    srv.ciclo()
    assert len(mundo.tg.enviados) == 2


def test_cancelada_antes_de_su_etiqueta(mundo):
    srv = preparar(mundo)
    nueva(mundo, 9, 801, envio(status="pending", substatus="buffered"))
    srv.ciclo()
    mundo.ml.ordenes = [orden(9, envio=801, status="cancelled")]
    srv.ciclo()
    texto = mundo.tg.textos[1]
    assert texto.startswith("❌ Se canceló") and texto.endswith("No la mandes.")
    mundo.ml.envios[801] = envio()      # aunque luego diga que está lista, ya no se baja
    srv.ciclo()
    assert mundo.ml.bajadas == [] and mundo.nc.archivos() == []


def test_cancelada_antes_de_avisar_no_dice_nada(mundo):
    srv = preparar(mundo)
    nueva(mundo, 10, 802, status="cancelled")
    srv.ciclo()
    assert mundo.tg.enviados == [] and mundo.nc.archivos() == []


# ------------------------------------------------------------------ etiquetas
def test_impresa_desde_mercado_libre_no_se_sube(mundo):
    srv = preparar(mundo)
    nueva(mundo, 11, 1000, envio(substatus="printed"))
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.ml.bajadas == [] and mundo.nc.archivos() == []
    assert mundo.estado.d["envios"]["1000"]["etiqueta"] == "por_fuera"


def test_ya_salio_no_se_sube(mundo):
    srv = preparar(mundo)
    nueva(mundo, 12, 1001, envio(status="pending", substatus="buffered"))
    srv.ciclo()
    mundo.ml.envios[1001] = envio(status="shipped", substatus="in_hub")
    srv.ciclo()
    assert mundo.ml.bajadas == [] and mundo.estado.d["envios"]["1001"]["etiqueta"] == "no"


def test_full_no_lleva_etiqueta(mundo):
    srv = preparar(mundo)
    nueva(mundo, 13, 1002, envio(tipo="fulfillment", substatus=None))
    srv.ciclo()
    assert "Va desde Full: la manda Mercado Libre." in mundo.tg.textos[0]
    assert mundo.ml.bajadas == [] and mundo.estado.d["envios"]["1002"]["etiqueta"] == "full"


def test_sin_envio_de_mercado_libre(mundo):
    srv = preparar(mundo)
    nueva(mundo, 14, None)
    srv.ciclo()
    assert "acuerda la entrega con el comprador" in mundo.tg.textos[0]
    assert mundo.estado.d["envios"]["orden-14"]["etiqueta"] == "sin_envio"


def test_sin_nextcloud_solo_avisa(mundo):
    srv = preparar(mundo, nc=False)
    nueva(mundo, 15, 1003)
    srv.ciclo()
    assert "Imprime su etiqueta desde Mercado Libre." in mundo.tg.textos[0] and mundo.ml.bajadas == []


def test_si_no_puede_ver_el_envio_avisa_sin_fecha_y_luego_sube(mundo):
    srv = preparar(mundo)
    mundo.ml.ordenes = [orden(16, envio=1004)]          # el envío todavía no contesta
    srv.ciclo()
    assert "Despacha a más tardar" not in mundo.tg.textos[0]
    mundo.ml.envios[1004] = envio()
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1 and mundo.nc.archivos() == [ETIQUETA.format(1004)]


def test_etiqueta_que_no_baja_avisa_una_sola_vez(mundo):
    srv = preparar(mundo)
    nueva(mundo, 17, 1005)
    mundo.ml.etiquetas[1005] = EtiquetaNoLista("respuesta 400")
    for _ in range(40):
        srv.ciclo()
    avisos = [t for t in mundo.tg.textos if "no puedo bajar la etiqueta de la venta #17" in t]
    assert len(avisos) == 1
    del mundo.ml.etiquetas[1005]
    srv.ciclo()
    assert mundo.nc.archivos() == [ETIQUETA.format(1005)]


def test_etiqueta_pendiente_de_una_venta_que_ya_no_sale_entre_las_recientes(mundo):
    srv = preparar(mundo)
    nueva(mundo, 18, 1006, envio(status="pending", substatus="buffered"))
    srv.ciclo()
    mundo.ml.ordenes = []
    mundo.ml.envios[1006] = envio()
    srv.ciclo()
    assert mundo.nc.archivos() == [ETIQUETA.format(1006)]


# ------------------------------------------------------------------ Nextcloud
def test_si_nextcloud_falla_la_reintenta_aunque_mercado_libre_ya_la_vea_impresa(mundo):
    srv = preparar(mundo)
    nueva(mundo, 19, 1100)
    mundo.nc.caido = RuntimeError("Nextcloud no contestó (ConnectionError)")
    srv.ciclo()
    assert mundo.nc.archivos() == []
    mundo.nc.caido = None
    mundo.ml.envios[1100] = envio(substatus="printed")   # la bajé yo: por eso Mercado Libre la ve impresa
    srv.ciclo()
    assert mundo.nc.archivos() == [ETIQUETA.format(1100)] and mundo.ml.bajadas == [1100, 1100]


def test_falla_de_nextcloud_se_avisa_a_la_media_hora_y_cuando_vuelve(mundo):
    srv = preparar(mundo)
    nueva(mundo, 20, 1101)
    mundo.nc.caido = RuntimeError("Nextcloud no contestó (ConnectionError)")
    srv.ciclo()
    assert len(mundo.tg.enviados) == 1               # solo la venta
    mundo.avanzar(31)
    srv.ciclo()
    assert "no he podido dejar etiquetas en Nextcloud" in mundo.tg.textos[-1]
    assert "desde las 12:00" in mundo.tg.textos[-1]
    n = len(mundo.tg.enviados)
    mundo.avanzar(10)
    srv.ciclo()
    assert len(mundo.tg.enviados) == n               # una vez al día
    mundo.nc.caido = None
    srv.ciclo()
    assert "Nextcloud ya responde" in mundo.tg.textos[-1] and mundo.nc.archivos() == [ETIQUETA.format(1101)]


def test_falta_la_carpeta_avisa_una_vez_al_dia_y_no_la_crea(mundo):
    srv = preparar(mundo)
    del mundo.nc.carpetas["Imprimir"]
    nueva(mundo, 21, 1102)
    srv.ciclo()
    srv.ciclo()
    avisos = [t for t in mundo.tg.textos if "no encuentro la carpeta «Imprimir»" in t]
    assert len(avisos) == 1 and "Imprimir" not in mundo.nc.carpetas
    mundo.nc.carpetas["Imprimir"] = {}
    srv.ciclo()
    assert mundo.nc.archivos() == [ETIQUETA.format(1102)]


def test_contrasena_de_nextcloud_rechazada(mundo):
    srv = preparar(mundo)
    mundo.nc.rechaza = True
    nueva(mundo, 22, 1103)
    srv.ciclo()
    assert "Nextcloud rechazó el usuario o la contraseña" in mundo.tg.textos[-1]
    mundo.nc.rechaza = False
    srv.ciclo()
    assert mundo.nc.archivos() == [ETIQUETA.format(1103)]


def test_si_ya_estaba_en_nextcloud_no_la_duplica(mundo):
    srv = preparar(mundo)
    mundo.nc.carpetas["Imprimir"][ETIQUETA.format(1104)] = b"otra"
    nueva(mundo, 23, 1104)
    srv.ciclo()
    assert mundo.nc.carpetas["Imprimir"][ETIQUETA.format(1104)] == b"otra"
    assert mundo.estado.d["envios"]["1104"]["etiqueta"] == "subida"


# ------------------------------------------------------------------ simulación y limpieza
def test_simulacion_no_baja_ni_deja_etiquetas_y_no_tapa_las_reales(mundo):
    sim = preparar(mundo, simular=True)
    nueva(mundo, 24, 1200)
    sim.ciclo()
    assert mundo.nc.archivos() == [] and mundo.ml.bajadas == []
    assert "1200" in mundo.estado.d["envios_sim"] and mundo.estado.d["envios"] == {}
    real = mundo.servicio()
    mundo.tg.enviados.clear()
    real.ciclo()                    # primera vuelta real: toma nota, no avisa lo que ya había
    assert mundo.nc.archivos() == [] and "Tomé nota de 1 venta(s)" in mundo.tg.textos[0]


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
    (texto, _, siempre), = mundo.tg.enviados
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


# ------------------------------------------------------------------ probar
def test_probar_manda_el_resumen(mundo):
    nueva(mundo, 2000000000000001, 40000000001, envio(status="delivered", substatus=None, tipo="drop_off"),
          fecha="2026-12-17T10:54:31.000-06:00")
    srv = mundo.servicio(simular=True)
    srv.probar()
    (texto, _, siempre), = mundo.tg.enviados
    assert siempre is True
    assert "Mercado Libre: conectado como TIENDA_EJEMPLO." in texto
    assert "• 17 dic 10:54 · pagada · envío delivered (drop_off) · Kit 3 Filtros Polipropileno 5 Micras Pu…" in texto
    assert "Nextcloud: veo la carpeta «Imprimir»." in texto and "Telegram: si lees esto, funciona." in texto
    assert mundo.ml.bajadas == [] and mundo.nc.archivos() == []


def test_probar_sin_autorizar_manda_la_liga(mundo):
    mundo.ml.autorizado = False
    srv = mundo.servicio(simular=True)
    srv.probar()
    assert "falta autorizarlo" in mundo.tg.textos[0] and "auth.mercadolibre.com.mx" in mundo.tg.textos[1]
