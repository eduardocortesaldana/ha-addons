"""Opciones del add-on, la escucha de Telegram, la cola de CUPS y el cliente de Nextcloud, cada uno por su lado."""
import json
import queue
import subprocess
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from impresion import ipp
from impresion.addon import armar
from impresion.config import ErrorConfig, Lugar, leer_lugares
from impresion.cups import Cups, motivo_final, problemas
from impresion.escucha import Escucha
from impresion.nextcloud import FaltaCarpeta, Nextcloud, YaExiste

OPCIONES = {"modo": "simular", "impresora": "ipp://192.168.0.68/ipp/print", "telegram_chats": "-1001987654321/4321",
            "telegram_usuarios": "1234567890", "nc_url": "", "nc_usuario": "", "nc_clave": "", "nc_huella_sha256": "",
            "nc_carpeta": "Imprimir", "papel": "carta", "color": "color", "doble_cara": False, "max_paginas": 20,
            "max_mb": 20, "espera_max_min": 30, "revisar_cada_seg": 20, "zona_horaria": "America/Mexico_City"}


# ---------------------------------------------------------------- opciones del add-on
def test_armar():
    cfg = armar(OPCIONES)
    assert cfg.lugares == [Lugar(-1001987654321, 4321)] and cfg.usuarios == {1234567890}
    assert cfg.nextcloud is None and cfg.avisos == Lugar(-1001987654321, 4321)
    assert cfg.lugar_de(-1001987654321, 4321) and cfg.lugar_de("-1001987654321", "4321")
    assert cfg.lugar_de(-1001987654321, None) is None
    cfg = armar({**OPCIONES, "doble_cara": True, "color": "bn", "papel": "oficio"})
    assert (cfg.base.caras, cfg.base.color, cfg.base.papel) == ("larga", "bn", "oficio")


def test_lugares():
    assert leer_lugares("https://t.me/c/1987654321/4321, 1234567890") == [Lugar(-1001987654321, 4321),
                                                                         Lugar(1234567890)]
    assert leer_lugares("-1001987654321:12") == [Lugar(-1001987654321, 12)]
    with pytest.raises(ErrorConfig):
        leer_lugares("Casa HA")


@pytest.mark.parametrize("cambios, error", [
    ({"telegram_chats": "", "nc_url": ""}, "no tengo de dónde"),
    ({"nc_url": "https://nube.ejemplo"}, "falta nc_usuario"),
    ({"impresora": "http://192.168.0.68"}, "ipp://"),
    ({"telegram_usuarios": "Lalo"}, "telegram_usuarios"),
    ({"max_paginas": 0}, "max_paginas"),
])
def test_armar_errores(cambios, error):
    with pytest.raises(ErrorConfig, match=error):
        armar({**OPCIONES, **cambios})


def test_config_yaml_coincide():
    """Las opciones de config.yaml son las que addon.py sabe leer."""
    import re
    from pathlib import Path
    texto = (Path(__file__).parents[1] / "config.yaml").read_text(encoding="utf-8")
    bloque = texto.split("\noptions:\n", 1)[1].split("\nschema:\n", 1)[0]
    claves = set(re.findall(r"^  (\w+):", bloque, re.M))
    assert claves == set(OPCIONES)
    esquema = texto.split("\nschema:\n", 1)[1]
    assert set(re.findall(r"^  (\w+):", esquema, re.M)) == set(OPCIONES)


# ---------------------------------------------------------------- escucha de Telegram
class WsFalso:
    def __init__(self, mensajes):
        self.mensajes = [json.dumps(m) for m in mensajes]
        self.enviados = []

    def recv(self):
        if not self.mensajes:
            raise ConnectionError("fin")
        return self.mensajes.pop(0)

    def send(self, texto):
        self.enviados.append(json.loads(texto))

    def settimeout(self, _):
        pass

    def close(self):
        pass


def test_escucha():
    adjunto = {"chat_id": -1, "file_id": "F1"}
    ws = WsFalso([{"type": "auth_required"}, {"type": "auth_ok"},
                  {"id": 1, "type": "result", "success": True},
                  {"type": "event", "event": {"event_type": "telegram_attachment", "data": adjunto}},
                  {"id": 2, "type": "result", "success": True},
                  {"type": "event", "event": {"event_type": "telegram_callback", "data": {"data": "/update_all"}}},
                  {"type": "event", "event": {"event_type": "telegram_callback", "data": {"data": "/impr_si ab12"}}},
                  {"id": 3, "type": "result", "success": True},
                  {"type": "event", "event": {"event_type": "telegram_text", "data": {"text": "1-3"}}}])
    cola = queue.Queue()
    e = Escucha("ws://x", "token", cola, crear_conexion=lambda url, timeout: ws)
    with pytest.raises(ConnectionError):
        e._una_conexion()
    assert ws.enviados[0] == {"type": "auth", "access_token": "token"}
    assert [m["event_type"] for m in ws.enviados[1:]] == ["telegram_attachment", "telegram_callback", "telegram_text"]
    assert cola.get_nowait() == ("archivo", adjunto)
    assert cola.get_nowait() == ("boton", {"data": "/impr_si ab12"})
    assert cola.get_nowait() == ("texto", {"text": "1-3"})
    assert cola.empty()


def test_escucha_token_rechazado():
    ws = WsFalso([{"type": "auth_required"}, {"type": "auth_invalid"}])
    e = Escucha("ws://x", "malo", queue.Queue(), crear_conexion=lambda url, timeout: ws)
    with pytest.raises(RuntimeError, match="no aceptó el token"):
        e._una_conexion()


# ---------------------------------------------------------------- CUPS
class IppFalso:
    def __init__(self, existe=False):
        self.existe = existe
        self.pedidos = []

    def pedir(self, operacion, atributos, ruta=None):
        self.pedidos.append((operacion, ruta))
        if operacion == ipp.GET_PRINTER_ATTRIBUTES and not self.existe:
            return 0x0406, []
        attrs = {"printer-state": [3], "printer-state-reasons": ["none"], "printer-is-accepting-jobs": [True]}
        return 0, [(ipp.OPERACION, {}), (ipp.IMPRESORA, attrs)]

    def obtener(self, ruta):
        return b"*PPD-Adobe: \"4.3\"\n*% de prueba\n"


def correr_falso(respuestas):
    llamadas = []

    def correr(args, **kw):
        llamadas.append(args)
        codigo, salida, error = respuestas.get(args[0], (0, "", ""))
        if args[0] == "lpadmin" and "everywhere" in args:
            codigo, salida, error = respuestas.get("everywhere", (0, "", ""))
        return SimpleNamespace(returncode=codigo, stdout=salida, stderr=error)
    return correr, llamadas


def test_cola_se_crea_y_guarda_el_ppd(tmp_path):
    correr, llamadas = correr_falso({})
    ppd = tmp_path / "casa.ppd"
    c = Cups("ipp://192.168.0.68/ipp/print", ppd_guardado=str(ppd), cliente=IppFalso(), correr=correr)
    assert c.asegurar_cola()
    assert llamadas[0][:6] == ["lpadmin", "-p", "casa", "-E", "-v", "ipp://192.168.0.68/ipp/print"]
    assert "-m" in llamadas[0] and "printer-error-policy=abort-job" in llamadas[0]
    assert ppd.read_bytes().startswith(b"*PPD-Adobe")


def test_cola_con_el_ppd_guardado_si_la_impresora_no_responde(tmp_path):
    correr, llamadas = correr_falso({"everywhere": (1, "", "lpadmin: Unable to connect to printer")})
    ppd = tmp_path / "casa.ppd"
    ppd.write_bytes(b"*PPD-Adobe: \"4.3\"\n")
    c = Cups("ipp://192.168.0.68/ipp/print", ppd_guardado=str(ppd), cliente=IppFalso(), correr=correr)
    assert c.asegurar_cola()
    assert llamadas[1][-2:] == ["-P", str(ppd)]
    ppd.unlink()
    assert not Cups("ipp://x/ipp/print", ppd_guardado=str(ppd), cliente=IppFalso(), correr=correr).asegurar_cola()


def test_cola_que_ya_existe(tmp_path):
    correr, llamadas = correr_falso({})
    assert Cups("ipp://x/ipp/print", cliente=IppFalso(existe=True), correr=correr).asegurar_cola()
    assert llamadas == []


def test_enviar():
    correr, llamadas = correr_falso({"lp": (0, "request id is casa-7 (1 file(s))\n", "")})
    c = Cups("ipp://x/ipp/print", cliente=IppFalso(existe=True), correr=correr)
    assert c.enviar("/media/impresion/entrada/tg_1.pdf", "Contrato\x1b", {"sides": "one-sided"}, 2) == 7
    assert llamadas[0] == ["lp", "-d", "casa", "-t", "Contrato ", "-n", "2", "-o", "sides=one-sided", "--",
                           "/media/impresion/entrada/tg_1.pdf"]


def test_lp_que_tarda():
    def correr(args, **kw):
        raise subprocess.TimeoutExpired(args, 180)
    from impresion.cups import ErrorCups
    with pytest.raises(ErrorCups, match="tardó"):
        Cups("ipp://x/ipp/print", cliente=IppFalso(existe=True), correr=correr).enviar("/a.pdf", "a", {}, 1)


def test_problemas_y_motivos():
    assert problemas(["media-empty-error", "marker-supply-low-warning", "cups-waiting-for-job-completed"]) == \
        ["no tiene papel"]
    assert problemas(["offline-report", "connecting-to-device"]) == ["no responde (¿está apagada o sin red?)"]
    assert problemas(["media-jam", "cover-open-error"]) == ["tiene papel atorado", "tiene una tapa abierta"]
    assert problemas(["media-low-report", "none"]) == []
    assert motivo_final(["job-canceled-at-device"]) == "lo cancelaron en la impresora"
    assert motivo_final(["media-jam-error"]) == "la impresora tiene papel atorado"
    assert motivo_final(["job-incoming"]) == ""


def test_problemas_con_error_sin_nombre():
    """La Brother dice «other-error» cuando se traba con un error de su pantalla (29 dic de 2026)."""
    assert problemas(["other-error"]) == ["tiene un error (revisa su pantalla)"]
    assert problemas(["algo-raro-error", "other-error", "media-jam"]) == \
        ["tiene un error (revisa su pantalla)", "tiene papel atorado"]
    assert problemas(["other-warning", "other-report", "algo-raro", "cups-waiting-for-job-completed"]) == []
    assert motivo_final(["other-error"]) == "la impresora tiene un error (revisa su pantalla)"


# ---------------------------------------------------------------- Nextcloud
class Resp:
    def __init__(self, codigo, contenido=b""):
        self.status_code, self.ok, self.content = codigo, 200 <= codigo < 300, contenido
        self.text = contenido.decode("utf-8", "replace")
        self.url = "https://nube.ejemplo/remote.php/dav/files/impresion/"


def nube(existentes, mover=201):
    nc = Nextcloud("https://nube.ejemplo", "impresion", "x")
    llamadas = []

    def pedir(metodo, url, **kw):
        ruta = unquote(url.split("/files/impresion/", 1)[1]).strip("/")
        llamadas.append((metodo, ruta, (kw.get("headers") or {}).get("Destination")))
        if metodo == "PROPFIND":
            return Resp(207 if ruta in existentes else 404)
        if metodo == "MKCOL":
            existentes.add(ruta)
            return Resp(201)
        if metodo == "MOVE":
            return Resp(mover)
        raise AssertionError(metodo)
    nc._pedir = pedir
    return nc, llamadas


def test_nextcloud_nunca_crea_imprimir():
    nc, llamadas = nube(set())
    with pytest.raises(FaltaCarpeta):
        nc.asegurar_carpeta("Imprimir/Impresos", "Imprimir")
    assert [ll[0] for ll in llamadas] == ["PROPFIND"]
    nc, llamadas = nube({"Imprimir"})
    nc.asegurar_carpeta("Imprimir/Impresos", "Imprimir")
    assert ("MKCOL", "Imprimir/Impresos", None) in llamadas


def test_nextcloud_mover_sin_sobrescribir():
    nc, llamadas = nube({"Imprimir"}, mover=412)
    with pytest.raises(YaExiste):
        nc.mover("Imprimir", "a.pdf", "Imprimir/Impresos", "2026-12-12 10.00 a.pdf")
    assert unquote(llamadas[0][2]).endswith("/Imprimir/Impresos/2026-12-12 10.00 a.pdf")


# ---------------------------------------------------------------- Home Assistant
def test_ha_manda_botones_en_renglones(monkeypatch):
    from impresion import ha as modulo
    enviados = []

    class Resp:
        ok, status_code, text = True, 200, ""

        def json(self):
            return {"changed_states": [], "service_response": {"chats": [{"chat_id": 1, "message_id": 55}]}}

    def post(url, timeout, json, headers):
        enviados.append((url, json))
        return Resp()
    monkeypatch.setattr(modulo.requests, "post", post)
    h = modulo.Ha("http://supervisor/core", "t")
    assert h.enviar(1, "hola", botones=[[("A", "/a"), ("B", "/b")], [("C", "/c")]]) == 55
    url, datos = enviados[-1]
    assert url.endswith("/api/services/telegram_bot/send_message?return_response")
    assert datos["inline_keyboard"] == [[["A", "/a"], ["B", "/b"]], [["C", "/c"]]]
    assert datos["disable_notification"] is True and datos["parse_mode"] == "plain_text"
    h.editar(1, 55, "adiós", [("Cancelar", "/impr_cancelar x")])
    url, datos = enviados[-1]
    assert url.endswith("/api/services/telegram_bot/edit_message")
    assert datos["inline_keyboard"] == [[["Cancelar", "/impr_cancelar x"]]] and datos["message_id"] == 55


def test_ha_dispara_eventos(monkeypatch):
    from impresion import ha as modulo
    enviados = []

    class Resp:
        ok, status_code, text = True, 200, ""

    def post(url, timeout, json, headers):
        enviados.append((url, json, headers))
        return Resp()
    monkeypatch.setattr(modulo.requests, "post", post)
    modulo.Ha("http://supervisor/core", "t").evento("impresion_aviso", {"id": "abc", "estado": "impreso"})
    assert enviados == [("http://supervisor/core/api/events/impresion_aviso", {"id": "abc", "estado": "impreso"},
                         {"Authorization": "Bearer t"})]
    with pytest.raises(modulo.ErrorHa):
        modulo.Ha("http://supervisor/core", "").evento("impresion_aviso", {})


# ---------------------------------------------------------------- «directo»
def test_pide_directo():
    from impresion.archivos import opciones_del_nombre, pide_directo
    assert pide_directo(opciones_del_nombre("ML Kit - Ana - 1 [horizontal doble cara directo].pdf"))
    assert pide_directo("Directo bn")
    assert not pide_directo(opciones_del_nombre("Reporte del directorio [bn].pdf"))
    assert not pide_directo(opciones_del_nombre("Pedido directo.pdf"))       # fuera de los corchetes no cuenta
    assert not pide_directo("")


def test_id_aviso_igual_en_nfc_y_nfd():
    import unicodedata
    from impresion.archivos import id_aviso
    nombre = "ML Sal x1 - José Peña - 4 [directo].pdf"
    assert id_aviso(nombre) == id_aviso(unicodedata.normalize("NFD", nombre))
    assert len(id_aviso(nombre)) == 16 and id_aviso(nombre) != id_aviso("otro.pdf")
