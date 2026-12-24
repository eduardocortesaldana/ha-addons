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


def test_dinero():
    assert textos.dinero(1234.5) == "$1,234.50" and textos.dinero("x") == ""


def test_logistica_en_los_dos_formatos():
    assert textos.logistica({"logistic": {"type": "cross_docking"}}) == "cross_docking"
    assert textos.logistica({"logistic_type": "drop_off"}) == "drop_off"
    assert textos.logistica(None) == ""


def test_nombre_de_la_etiqueta_limpio():
    v = venta(titulo="Filtro 10\" [nuevo] / carbón: block*", comprador="Ana / Ruiz [x]")
    assert textos.nombre_etiqueta(v, "horizontal doble cara") == \
        "ML Filtro 10 nuevo carbón block x1 - Ana Ruiz x - 700 [horizontal doble cara directo].pdf"


def test_nombre_de_la_etiqueta_corta_entre_palabras():
    v = venta(titulo="Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco")
    assert textos.nombre_etiqueta(v).startswith("ML Kit 3 Filtros Polipropileno 5 x1 - ")


def test_opciones_sin_corchetes():
    v = venta()
    assert textos.nombre_etiqueta(v, "horizontal] [doble cara") == \
        "ML Filtro x1 - Ana Ruiz - 700 [horizontal doble cara directo].pdf"
    assert textos.nombre_etiqueta(v, "") == "ML Filtro x1 - Ana Ruiz - 700 [directo].pdf"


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
    nombre = "ML Filtro x1 - Ana Ruiz - 700 [horizontal doble cara directo].pdf"
    assert textos.nombre_vez(nombre, 1) == nombre
    assert textos.nombre_vez(nombre, 3) == "ML Filtro x1 - Ana Ruiz - 700 (3) [horizontal doble cara directo].pdf"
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


def test_resumen_de_la_venta():
    v = venta(titulo="Filtro Polipropileno")
    assert textos.resumen_venta(v) == "• Filtro Polipropileno × 1\nComprador: Ana Ruiz\nVenta #5"
