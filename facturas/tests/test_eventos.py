"""El evento `facturas_guardada` para Home Assistant."""
from muestras import RFC_GAS, RFC_NUEVO, UUID1, UUID2, cfdi
from test_servicio import EMPRESA, boton, con_factura, conocer, preparar

from facturas.avisos import Avisos, MAX_EVENTOS_PENDIENTES
from facturas.estado import Estado

AGUA = ('<cfdi:Concepto ClaveProdServ="83101500" Cantidad="25" ClaveUnidad="MTQ" Unidad="Metro cubico" '
        'Descripcion="CONSUMO DE AGUA" ValorUnitario="40.00" Importe="1000.00" ObjetoImp="01"/>')


def test_guardada_dispara_el_evento_con_sus_datos(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, con_factura(cfdi(conceptos=AGUA)))
    srv.ciclo()
    assert len(mundo.avisos.eventos) == 1
    tipo, d = mundo.avisos.eventos[0]
    assert tipo == "facturas_guardada"
    assert d["uuid"] == UUID1 and d["emisor_rfc"] == RFC_GAS and d["emisor_nombre"] == "GAS MEXICO, S.A. DE C.V."
    assert d["total"] == 1160.0 and d["subtotal"] == 1000.0 and d["iva"] == 160.0 and isinstance(d["total"], float)
    assert d["duenio"] == "empresa" and d["lado"] == "recibida" and d["tipo"] == "I" and d["sat"] == "vigente"
    assert d["serie"] == "A" and d["folio"] == "123" and d["fecha"].startswith("2026-11-15T10:20:30")
    assert d["carpeta"] == "Recibidas/2026" and d["archivo"].startswith("2026-11-15 Gas Mexico 1160.00")
    assert d["conceptos"] == [{"descripcion": "CONSUMO DE AGUA", "cantidad": 25.0, "unidad": "Metro cubico",
                               "importe": 1000.0}]
    assert d["historial"] is False
    srv.ciclo()
    assert len(mundo.avisos.eventos) == 1   # la misma factura otra vez no repite el evento


def test_la_misma_factura_en_otro_correo_no_repite(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, con_factura(cfdi()))
    mundo.llegar(2, con_factura(cfdi(), asunto="Reenvío"))
    srv.ciclo()
    assert len(mundo.avisos.eventos) == 1


def test_simular_no_dispara(mundo):
    preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, con_factura(cfdi()))
    mundo.servicio(simular=True).ciclo()
    assert mundo.avisos.eventos == []


def test_apagado_no_dispara(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.cfg.eventos_ha = False
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    assert mundo.avisos.eventos == [] and len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3


def test_historial_lo_marca(mundo):
    mundo.llegar(1, con_factura(cfdi()))
    mundo.servicio().ciclo(historial=True)
    assert len(mundo.avisos.eventos) == 1 and mundo.avisos.eventos[0][1]["historial"] is True


def test_por_revisar_solo_al_aprobarla_con_el_boton(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "FERRETERIA EL NUEVO SA DE CV"))))
    srv.ciclo()
    assert mundo.avisos.eventos == []
    boton(mundo, srv, mundo.avisos.enviados[0], "si")
    assert len(mundo.avisos.eventos) == 1
    d = mundo.avisos.eventos[0][1]
    assert d["emisor_rfc"] == RFC_NUEVO and d["carpeta"] == "Recibidas/2026" and d["conceptos"] == []


def test_rechazada_no_dispara(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    boton(mundo, srv, mundo.avisos.enviados[0], "no")
    assert mundo.avisos.eventos == []


def test_aprobada_moviendola_a_mano(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    for n in mundo.nc.archivos(f"{EMPRESA}/Por revisar"):
        mundo.nc.mover(f"{EMPRESA}/Por revisar", n, f"{EMPRESA}/Recibidas/2026")
    srv.ciclo()
    assert [d["uuid"] for _, d in mundo.avisos.eventos] == [UUID1]


def test_emitida_tambien(mundo):
    srv = preparar(mundo)
    from muestras import RFC_EMPRESA
    mundo.llegar(1, con_factura(cfdi(uuid=UUID2, emisor=(RFC_EMPRESA, "EMPRESA"), receptor=(RFC_GAS, "CLIENTE"))))
    srv.ciclo()
    assert [(d["lado"], d["receptor_rfc"]) for _, d in mundo.avisos.eventos] == [("emitida", RFC_GAS)]


class Respuesta:
    def __init__(self, ok=True, status=200):
        self.ok, self.status_code, self.text = ok, status, ""


def test_avisos_evento_y_reintento(tmp_path, monkeypatch):
    llamadas = []
    estado_ha = {"vivo": False}

    def post(url, timeout, headers, json):
        llamadas.append((url, json))
        if not estado_ha["vivo"]:
            raise ConnectionError("Home Assistant no contesta")
        return Respuesta()

    monkeypatch.setattr("facturas.avisos.requests.post", post)
    est = Estado(str(tmp_path / "e.json"))
    av = Avisos("http://supervisor/core", "tok", estado=est)
    assert av.evento("facturas_guardada", {"uuid": "X1"}) is False
    assert est.d["eventos"] == [{"tipo": "facturas_guardada", "datos": {"uuid": "X1"}}]
    assert llamadas[0][0] == "http://supervisor/core/api/events/facturas_guardada"
    av.reintentar()                      # sigue caído: se queda
    assert len(est.d["eventos"]) == 1
    estado_ha["vivo"] = True
    av.reintentar()
    assert est.d["eventos"] == [] and llamadas[-1] == ("http://supervisor/core/api/events/facturas_guardada", {"uuid": "X1"})
    assert av.evento("facturas_guardada", {"uuid": "X2"}) is True and est.d["eventos"] == []


def test_avisos_evento_pendientes_con_tope(tmp_path, monkeypatch):
    monkeypatch.setattr("facturas.avisos.requests.post", lambda *a, **k: Respuesta(ok=False, status=500))
    est = Estado(str(tmp_path / "e.json"))
    av = Avisos("http://supervisor/core", "tok", estado=est)
    for i in range(MAX_EVENTOS_PENDIENTES + 5):
        av.evento("facturas_guardada", {"uuid": f"U{i}"})
    assert len(est.d["eventos"]) == MAX_EVENTOS_PENDIENTES and est.d["eventos"][0]["datos"]["uuid"] == "U5"


def test_avisos_en_simulacion_no_llama(monkeypatch):
    def post(*a, **k):
        raise AssertionError("no debía llamar")

    monkeypatch.setattr("facturas.avisos.requests.post", post)
    assert Avisos("http://supervisor/core", "tok", simular=True).evento("facturas_guardada", {"uuid": "X"}) is True
    assert Avisos("http://supervisor/core", "", avisar_sin_token=False).evento("facturas_guardada", {"uuid": "X"}) is True


def test_estado_viejo_sin_eventos(tmp_path):
    p = tmp_path / "viejo.json"
    p.write_text('{"facturas": {}, "pendientes": []}', encoding="utf-8")
    assert Estado(str(p)).d["eventos"] == []


def test_opcion_en_armar():
    from facturas.addon import armar
    base = {"buzones": [{"usuario": "a@b.mx", "clave": "x", "carpetas": "*"}], "imap_servidor": "imap.x",
            "nc_url": "https://n", "nc_usuario": "facturas", "nc_clave": "c", "empresa_rfc": "WCA200101AB2",
            "empresa_nc_carpeta": "Empresa - Facturas"}
    assert armar(base).eventos_ha is True
    assert armar({**base, "eventos_ha": False}).eventos_ha is False
