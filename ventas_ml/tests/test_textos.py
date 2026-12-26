from conftest import ZONA

from ventas import textos
from ventas.servicio import Venta, agrupar


def venta(titulo="Filtro", cantidad=1, comprador="Ana Ruiz", envio=700, ordenes=(5,)):
    return Venta(str(envio), envio, list(ordenes), [(titulo, cantidad, "")], comprador, 70.63, {"paid"}, 0.0)


def test_fecha_limite_a_medianoche_es_un_dia_y_no_se_mueve():
    assert textos.fecha_limite("2026-12-22T00:00:00.000-03:00", ZONA) == "mar 22 dic"


def test_fecha_limite_con_hora_pasa_a_la_hora_de_la_casa():
    assert textos.fecha_limite("2026-12-22T15:30:00.000-04:00", ZONA) == "mar 22 dic, 13:30"
    assert textos.fecha_limite("2026-12-22T15:30:00Z", ZONA) == "mar 22 dic, 09:30"


def test_fecha_limite_al_final_del_dia_es_un_dia():
    assert textos.fecha_limite("2026-12-28T23:59:59-06:00", ZONA) == "lun 28 dic"
    assert textos.fecha_limite("2026-12-29T05:59:59Z", ZONA) == "lun 28 dic"          # las 23:59 de la casa
    assert textos.fecha_limite("2026-12-28T23:59:59.000-03:00", ZONA) == "lun 28 dic"  # ese día tal cual
    assert textos.fecha_limite("2026-12-28T23:58:00-06:00", ZONA) == "lun 28 dic, 23:58"


def test_fechas_que_no_se_entienden():
    assert textos.fecha_limite("", ZONA) == "" and textos.fecha_limite("mañana", ZONA) == ""
    assert textos.fecha_limite("2026-12-22T15:30:00", ZONA) == ""     # sin zona no se sabe la hora
    assert textos.segundos(None) == 0.0


def test_limite_del_envio_en_el_formato_viejo():
    envio = {"shipping_option": {"estimated_handling_limit": {"date": "2026-12-23T00:00:00.000-06:00"}}}
    assert textos.limite_despacho(envio, ZONA) == "mié 23 dic"
    assert textos.limite_despacho({"lead_time": {"buffering": {"date": "2026-12-24T00:00:00.000-06:00"}}},
                                  ZONA) == "jue 24 dic"
    assert textos.limite_despacho(None, ZONA) == "" and textos.limite_despacho({}, ZONA) == ""


SIN_LIMITE = {"status": "ready_to_ship", "substatus": "ready_to_print",
              "lead_time": {"option_id": 7, "estimated_delivery_time": {"date": "2026-12-30T00:00:00.000-06:00",
                                                                        "pay_before": "2026-12-25T00:00:00.000-06:00"}}}


def test_envio_que_no_dice_hasta_cuando_se_despacha():
    assert textos.limite_despacho(SIN_LIMITE, ZONA) == "" and textos.dia_despacho(SIN_LIMITE, ZONA) is None
    assert textos.fuente_despacho(SIN_LIMITE) == "" and textos.limite_propio(SIN_LIMITE) == ""
    assert textos.fuente_despacho(None) == "" and textos.limite_propio(None) == ""


def test_limite_en_los_plazos_del_envio():
    envio = {**SIN_LIMITE, "_plazos": {"estimated_handling_limit": {"date": "2026-12-28T00:00:00.000-06:00"}}}
    assert textos.limite_despacho(envio, ZONA) == "lun 28 dic" and textos.fuente_despacho(envio) == "plazos"
    assert textos.limite_propio(envio) == "2026-12-28T00:00:00.000-06:00"
    propio = {"lead_time": {"estimated_handling_limit": {"date": "2026-12-23T00:00:00.000-06:00"}},
              "_plazos": envio["_plazos"]}
    assert textos.limite_despacho(propio, ZONA) == "mié 23 dic" and textos.fuente_despacho(propio) == "envio"


def test_limite_en_el_plazo_de_despacho():
    from datetime import date
    envio = {**SIN_LIMITE, "_plazos": {"option_id": 7}, "_sla": {"status": "on_time",
                                                                 "expected_date": "2026-12-28T23:59:59-06:00"}}
    assert textos.limite_despacho(envio, ZONA) == "lun 28 dic" and textos.fuente_despacho(envio) == "sla"
    assert textos.dia_despacho(envio, ZONA) == date(2026, 12, 28) and textos.limite_propio(envio) == ""
    con_hora = {"_sla": {"expected_date": "2026-12-28T14:00:00-06:00"}}
    assert textos.limite_despacho(con_hora, ZONA) == "lun 28 dic, 14:00"
    assert textos.limite_despacho({"_sla": {"expected_date": "pronto"}}, ZONA) == ""
    assert textos.limite_despacho({"_sla": "on_time"}, ZONA) == ""


def test_que_fecha_manda_cuando_hay_varias():
    liberan = {"buffering": {"date": "2026-12-26T00:00:00.000-06:00"}}
    sla = {"expected_date": "2026-12-28T23:59:59-06:00"}
    plazos = {"estimated_handling_limit": {"date": "2026-12-29T00:00:00.000-06:00"}, **liberan}
    # el límite de despacho manda sobre el plazo (sla), y el plazo sobre el día en que liberan la etiqueta
    assert textos.limite_despacho({"lead_time": liberan, "_sla": sla, "_plazos": plazos}, ZONA) == "mar 29 dic"
    assert textos.limite_despacho({"lead_time": liberan, "_sla": sla}, ZONA) == "lun 28 dic"
    assert textos.fuente_despacho({"lead_time": liberan}) == "buffering"
    assert textos.fuente_despacho({"_plazos": liberan}) == "buffering"
    assert textos.limite_despacho({"_plazos": liberan}, ZONA) == "sáb 26 dic"


def test_poner_el_limite_en_un_aviso_que_ya_salio():
    v = venta(titulo="Filtro")
    aviso = textos.aviso_venta(v, "", "")
    assert "Despacha a más tardar" not in aviso
    con = textos.con_limite(aviso, "lun 28 dic")
    assert con == textos.aviso_venta(v, "lun 28 dic", "")                     # queda como si hubiera salido así
    assert con.split("\n")[-2:] == ["Despacha a más tardar: lun 28 dic", "Venta #5"]
    otro = textos.con_limite(con, "mar 29 dic")                              # lo cambia, no lo repite
    assert otro.count("Despacha a más tardar") == 1 and "Despacha a más tardar: mar 29 dic" in otro
    assert textos.con_limite(con, "") == aviso
    carrito = venta(ordenes=(5, 6))
    assert textos.con_limite(textos.aviso_venta(carrito, "", "nota"), "lun 28 dic") == \
        textos.aviso_venta(carrito, "lun 28 dic", "nota")
    assert textos.con_limite("sin número", "lun 28 dic") == "sin número\nDespacha a más tardar: lun 28 dic"
    assert textos.con_limite(None, "") == ""


def test_dinero():
    assert textos.dinero(1234.5) == "$1,234.50" and textos.dinero("x") == ""


def test_logistica_en_los_dos_formatos():
    assert textos.logistica({"logistic": {"type": "cross_docking"}}) == "cross_docking"
    assert textos.logistica({"logistic_type": "drop_off"}) == "drop_off"
    assert textos.logistica(None) == ""


def test_nombre_de_la_etiqueta_limpio():
    v = venta(titulo="Filtro 10\" [nuevo] / carbón: block*", comprador="Ana / Ruiz [x]")
    assert textos.nombre_etiqueta(v, "horizontal doble cara") == \
        "ML Filtro 10 nuevo carbón block x1 - Ana Ruiz x - 700 [horizontal doble cara bn directo].pdf"


def test_nombre_de_la_etiqueta_corta_entre_palabras():
    v = venta(titulo="Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco")
    assert textos.nombre_etiqueta(v).startswith("ML Kit 3 Filtros Polipropileno 5 x1 - ")


def test_opciones_sin_corchetes():
    v = venta()
    assert textos.nombre_etiqueta(v, "horizontal] [doble cara") == \
        "ML Filtro x1 - Ana Ruiz - 700 [horizontal doble cara bn directo].pdf"
    assert textos.nombre_etiqueta(v, "") == "ML Filtro x1 - Ana Ruiz - 700 [bn directo].pdf"


def test_la_etiqueta_va_en_blanco_y_negro_salvo_que_se_pida_color():
    assert textos.opciones_etiqueta("horizontal doble cara") == "horizontal doble cara bn"
    assert textos.opciones_etiqueta("") == "bn" and textos.opciones_etiqueta(None) == "bn"
    assert textos.opciones_etiqueta("[horizontal]") == "horizontal bn"
    for dicho in ("horizontal doble cara color", "a color", "Colores", "horizontal bn", "B/N doble cara", "byn",
                  "blanco y negro", "Monocromático", "en gris", "negro", "sin color"):
        assert textos.opciones_etiqueta(dicho) == textos.opciones_impresion(dicho)      # ya lo dice: se respeta
    assert textos.opciones_etiqueta("coloreado") == "coloreado bn"                     # no es la palabra «color»
    assert textos.corchetes("horizontal doble cara") == "horizontal doble cara bn directo"
    assert textos.corchetes("vertical color") == "vertical color directo"
    assert textos.corchetes("") == "bn directo"


def test_el_nombre_con_las_opciones_de_ahora():
    viejo = "ML Kit x1 - Ana Ruiz - 7 [horizontal doble cara directo].pdf"
    nuevo = "ML Kit x1 - Ana Ruiz - 7 [horizontal doble cara bn directo].pdf"
    assert textos.con_opciones(viejo, "horizontal doble cara") == nuevo
    assert textos.con_opciones(nuevo, "horizontal doble cara") == nuevo
    assert textos.con_opciones(viejo, "vertical color") == "ML Kit x1 - Ana Ruiz - 7 [vertical color directo].pdf"
    assert textos.con_opciones("ML 7.pdf", "") == "ML 7 [bn directo].pdf"
    assert textos.con_opciones("ML 7", "horizontal") == "ML 7 [horizontal bn directo].pdf"
    assert textos.con_opciones("", "") == "ML [bn directo].pdf"
    assert textos.nombre_vez(textos.con_opciones(viejo, "horizontal doble cara"), 2) == \
        "ML Kit x1 - Ana Ruiz - 7 (2) [horizontal doble cara bn directo].pdf"
    assert textos.id_aviso(textos.con_opciones(viejo, "horizontal doble cara")) == textos.id_aviso(nuevo)


def test_sin_comprador_ni_envio():
    v = venta(comprador="", envio=None, ordenes=(9,))
    v.envio = None
    assert textos.nombre_etiqueta(v, "bn") == "ML Filtro x1 - 9 [bn directo].pdf"


def test_limpiar_quita_control_y_recorta():
    assert textos.limpiar("a\nb\tc\u200b", 10) == "a b c"
    assert textos.limpiar("x" * 100, 10) == "x" * 9 + "…"


def test_agrupar_por_envio_con_apodo_si_no_hay_nombre():
    ordenes = [{"id": 2, "status": "paid", "shipping": {"id": 7}, "buyer": {"nickname": "COMPRA1"},
                "order_items": [{"item": {"title": "A", "seller_custom_field": "SKU-A"}, "quantity": 2}],
                "total_amount": 10, "date_created": "2026-12-21T10:00:00.000-06:00"},
               {"id": 1, "status": "paid", "shipping": {"id": 7},
                "order_items": [{"item": {"title": "B"}, "quantity": "x"}],
                "total_amount": "5", "date_created": "2026-12-21T09:00:00.000-06:00"},
               {"id": 3, "status": "cancelled", "order_items": []}, "basura", {"sin": "id"}]
    ventas = agrupar(ordenes)
    assert set(ventas) == {"7", "orden-3"}
    v = ventas["7"]
    assert v.ordenes == [1, 2] and v.productos == [("A", 2, "SKU-A"), ("B", 1, "")]
    assert v.comprador == "COMPRA1" and v.total == 15.0 and v.pagada and not v.cancelada
    assert v.fecha == textos.segundos("2026-12-21T09:00:00.000-06:00")
    assert ventas["orden-3"].cancelada and ventas["orden-3"].envio is None


def test_nombre_de_cada_vez():
    nombre = "ML Filtro x1 - Ana Ruiz - 700 [horizontal doble cara bn directo].pdf"
    assert textos.nombre_vez(nombre, 1) == nombre
    assert textos.nombre_vez(nombre, 3) == "ML Filtro x1 - Ana Ruiz - 700 (3) [horizontal doble cara bn directo].pdf"
    assert textos.nombre_vez("ML 700.pdf", 2) == "ML 700 (2).pdf"


def test_id_aviso_como_el_de_impresion():
    import hashlib
    import importlib.util
    import unicodedata
    from pathlib import Path

    nombres = ["ML Sal x1 - José Peña - 4 [directo].pdf", unicodedata.normalize("NFD", "ML Ñandú - 5 [directo].pdf")]
    for n in nombres:
        esperado = hashlib.sha256(unicodedata.normalize("NFC", n).encode()).hexdigest()[:16]
        assert textos.id_aviso(n) == esperado
    impresion = Path(__file__).resolve().parents[2] / "impresion" / "impresion" / "archivos.py"
    if impresion.exists():          # en el repositorio: los dos add-ons tienen que calcularlo igual
        spec = importlib.util.spec_from_file_location("archivos_impresion", impresion)
        archivos = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(archivos)
        for n in nombres:
            assert archivos.id_aviso(n) == textos.id_aviso(n)


def test_cuando_libera_una_etiqueta_retenida():
    retenida = {"status": "pending", "substatus": "buffered",
                "lead_time": {"buffering": {"date": "2026-12-23T00:00:00.000-06:00"}}}
    assert textos.libera(retenida, ZONA) == "mié 23 dic"
    assert textos.libera({**retenida, "substatus": "ready_to_print"}, ZONA) == ""
    assert textos.libera(None, ZONA) == ""
    en_plazos = {"status": "pending", "substatus": "buffered", "lead_time": {"option_id": 7},
                 "_plazos": {"buffering": {"date": "2026-12-26T00:00:00.000-06:00"}}}
    assert textos.libera(en_plazos, ZONA) == "sáb 26 dic"


def test_resumen_de_la_venta():
    v = venta(titulo="Filtro Polipropileno")
    assert textos.resumen_venta(v) == "• Filtro Polipropileno × 1\nComprador: Ana Ruiz\nVenta #5"


def test_dia_de_despacho():
    from datetime import date
    assert textos.dia_despacho({"lead_time": {"estimated_handling_limit": {"date": "2026-12-22T00:00:00.000-03:00"}}},
                               ZONA) == date(2026, 12, 22)          # a medianoche: ese día tal cual
    assert textos.dia_despacho({"lead_time": {"estimated_handling_limit": {"date": "2026-12-22T02:00:00.000Z"}}},
                               ZONA) == date(2026, 12, 21)          # con hora: el día en la hora de la casa
    assert textos.dia_despacho({"lead_time": {"buffering": {"date": "2026-12-23T00:00:00.000-06:00"}}},
                               ZONA) == date(2026, 12, 23)
    assert textos.dia_despacho({"lead_time": {"estimated_handling_limit": {"date": "mañana"}}}, ZONA) is None
    assert textos.dia_despacho(None, ZONA) is None
    assert textos.dia_despacho({"_sla": {"expected_date": "2026-12-29T05:59:59Z"}}, ZONA) == date(2026, 12, 28)
    assert textos.dia_despacho({"_plazos": {"estimated_handling_limit": {"date": "2026-12-28T00:00:00.000-06:00"}}},
                               ZONA) == date(2026, 12, 28)


def test_aviso_de_despachos():
    from datetime import date
    v = venta(titulo="Filtro Polipropileno")
    carrito = venta(comprador="")
    carrito.productos = [("Filtro A", 2, ""), ("Filtro B", 1, ""), ("Filtro C", 1, "")]
    assert textos.aviso_despachos([], [], []) == ""
    assert textos.aviso_despachos([], [(v, date(2026, 12, 18), "etiqueta impresa")], []).split("\n") == [
        "⚠️ Tienes 1 paquete sin despachar",
        "• Filtro Polipropileno × 1 · Ana Ruiz · era para el vie 18 dic · etiqueta impresa"]
    assert textos.aviso_despachos([(carrito, date(2026, 12, 21), "etiqueta impresa")], [], []).split("\n")[1] == \
        "• Filtro A × 2 y 2 más · etiqueta impresa"
    despues = [(v, date(2026, 12, 22 + i), "x") for i in range(7)] + [(v, date(2026, 12, 22), "x")]
    assert textos.aviso_despachos([], [], despues) == (
        "Después: 2 para el mar 22 dic, 1 para el mié 23 dic, 1 para el jue 24 dic, 1 para el vie 25 dic, "
        "1 para el sáb 26 dic, 2 más adelante.")


def test_aviso_de_despachos_con_paquetes_sin_fecha():
    from datetime import date
    v = venta(titulo="Filtro Polipropileno")
    otro = venta(titulo="Sal en grano 25 kg", comprador="Luis Mora")
    despues = [(v, None, "falta imprimir su etiqueta"), (otro, date(2026, 12, 23), "etiqueta impresa")]
    assert textos.sin_fecha(despues) == [despues[0]] and textos.sin_fecha([]) == []
    assert textos.aviso_despachos([], [], despues).split("\n") == [
        "❓ Sin fecha de despacho: 1 paquete. Mercado Libre no me dijo para cuándo; revísalo allá.",
        "• Filtro Polipropileno × 1 · Ana Ruiz · falta imprimir su etiqueta",
        "",
        "Después: 1 para el mié 23 dic."]
    hoy = [(otro, date(2026, 12, 21), "etiqueta impresa")]
    assert textos.aviso_despachos(hoy, [], [despues[0], despues[0]]).split("\n")[0:4] == [
        "📦 Hoy despachas 1 paquete",
        "• Sal en grano 25 kg × 1 · Luis Mora · etiqueta impresa",
        "",
        "❓ Sin fecha de despacho: 2 paquetes. Mercado Libre no me dijo para cuándo; revísalo allá."]


def test_nombre_de_la_publicacion():
    item = {"id": "MLM1", "title": "Portafiltro\n10 pulgadas"}
    assert textos.nombre_publicacion(item) == "Portafiltro 10 pulgadas"
    variante = {"attribute_combinations": [{"name": "Color", "value_name": "Azul"}, {"name": "Rosca"},
                                           {"name": "Medida", "value_name": "3/4"}]}
    assert textos.nombre_publicacion(item, variante) == "Portafiltro 10 pulgadas (Azul, 3/4)"
    assert textos.nombre_publicacion({"id": "MLM9"}) == "MLM9"
    assert textos.renglon_stock({"nivel": "agotado", "cantidad": 0, "titulo": "A"}) == "• agotada — A"
    assert textos.renglon_stock({"nivel": "bajo", "cantidad": 4, "titulo": "A"}) == "• 4 — A"



def test_aviso_de_una_venta_de_kit():
    from ventas.servicio import agrupar
    renglon = {"item": {"id": "MLM1001", "title": "Filtro Polipropileno"}, "quantity": 1,
               "bundle": {"parent_item": {"id": "MLM1008", "user_product_id": "MLMU91008"}, "components": None}}
    otro = {"item": {"id": "MLM1007", "title": "Filtro Carbón"}, "quantity": 1,
            "bundle": {"parent_item": {"id": "MLM1008"}}}
    suelto = {"item": {"id": "MLM1003", "title": "Sal"}, "quantity": 1, "bundle": None}
    v, = agrupar([{"id": 1, "status": "paid", "shipping": {"id": 501}, "order_items": [renglon]},
                  {"id": 2, "status": "paid", "shipping": {"id": 501}, "order_items": [otro]},
                  {"id": 3, "status": "paid", "shipping": {"id": 501}, "order_items": [suelto]}]).values()
    assert v.kits == {"MLM1008": ""} and [i for i, _, _ in v.items] == ["MLM1001", "MLM1007", "MLM1003"]
    assert textos.aviso_venta(v, "", "").split("\n") == [
        "🛒 Venta nueva en Mercado Libre", "• Filtro Polipropileno × 1", "• Filtro Carbón × 1", "• Sal × 1",
        "🧩 Van juntos: se vendieron como kit.", "Ventas #1, #2, #3"]
    v.kits["MLM1008"] = "Kit Polipropileno + Carbón"
    assert "🧩 Van juntos, es el kit: Kit Polipropileno + Carbón" in textos.aviso_venta(v, "", "")
