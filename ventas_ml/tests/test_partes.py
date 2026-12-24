"""Telegram, Nextcloud y la configuración del add-on."""
import json
import queue
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import requests

import ventas
from ventas import addon, hoja
from ventas.config import ErrorConfig, Lugar, leer_lugar
from ventas.escucha import Escucha
from ventas.estado import Estado
from ventas.nextcloud import AccesoNegado, FaltaCarpeta, Nextcloud, YaExiste
from ventas.telegram import ErrorTelegram, Receptor, Telegram


class Resp:
    def __init__(self, status=200, text=""):
        self.status_code = status
        self.ok = 200 <= status < 300
        self.text = text
        self.url = "https://nube.ejemplo.com/x"


# ------------------------------------------------------------------ Telegram
TOKEN = "123456789:" + "A" * 35


class RespTg:
    def __init__(self, cuerpo, status=200):
        self.status_code = status
        self.cuerpo = cuerpo

    def json(self):
        return self.cuerpo


class SesionTg:
    """Contesta como la API de Telegram: `respuestas` es una lista de cuerpos (o excepciones) en orden."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def post(self, url, json=None, timeout=None):
        self.llamadas.append((url, json))
        r = self.respuestas.pop(0) if self.respuestas else {"ok": True, "result": {"message_id": 1}}
        if isinstance(r, Exception):
            raise r
        return RespTg(r, 200 if r.get("ok") else int(r.get("error_code") or 400))


def bot(*respuestas, lugar=Lugar(123456789), simular=False, tmp_path=None):
    s = SesionTg(*respuestas)
    est = Estado(str(tmp_path / "e.json")) if tmp_path else None
    return Telegram(TOKEN, lugar, est, simular=simular, sesion=s, api="https://api.telegram.org"), s, est


def test_telegram_manda_con_su_bot_y_su_boton():
    tg, s, _ = bot({"ok": True, "result": {"message_id": 77}})
    assert tg.enviar("🛒 Venta nueva\nlínea 2", sonido=True, botones=[("🖨️ Imprimir etiqueta", "imp:1")]) == 77
    url, datos = s.llamadas[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    boton = {"text": "🖨️ Imprimir etiqueta", "callback_data": "imp:1"}
    assert datos == {"chat_id": 123456789, "text": "🛒 Venta nueva\nlínea 2", "disable_notification": False,
                     "link_preview_options": {"is_disabled": True}, "reply_markup": {"inline_keyboard": [[boton]]}}


def test_telegram_en_un_tema_de_grupo():
    tg, s, _ = bot(lugar=Lugar(-1001987654321, 12))
    tg.enviar("hola")
    assert s.llamadas[0][1]["chat_id"] == -1001987654321 and s.llamadas[0][1]["message_thread_id"] == 12


def test_telegram_no_deja_el_token_en_los_errores(caplog):
    tg, _, _ = bot(requests.ConnectionError(f"Max retries exceeded with url: /bot{TOKEN}/sendMessage"))
    with pytest.raises(ErrorTelegram) as e:
        tg.llamar("sendMessage", {})
    assert TOKEN not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__
    tg, _, _ = bot(requests.ConnectionError(f"url: /bot{TOKEN}/sendMessage"))
    tg.enviar("hola")
    assert TOKEN not in caplog.text and "ConnectionError" in caplog.text


def test_telegram_en_simulacion_solo_lo_necesario():
    tg, s, _ = bot(simular=True)
    assert tg.enviar("venta") is None and s.llamadas == [] and tg.puede_mandar is False
    tg.enviar("liga para autorizar", siempre=True)
    assert len(s.llamadas) == 1 and s.llamadas[0][1]["disable_notification"] is True


def test_telegram_guarda_y_reintenta_lo_que_no_salio(tmp_path):
    tg, s, est = bot({"ok": False, "error_code": 502, "description": "Bad Gateway"}, tmp_path=tmp_path)
    assert tg.enviar("venta", sonido=True) is None
    assert est.d["pendientes"] == [{"texto": "venta", "sonido": True}]
    tg.reintentar()
    assert est.d["pendientes"] == [] and s.llamadas[1][1]["disable_notification"] is False


def test_telegram_con_boton_o_sin_guardar_no_se_guarda(tmp_path):
    tg, _, est = bot({"ok": False, "error_code": 502}, {"ok": False, "error_code": 502}, tmp_path=tmp_path)
    tg.enviar("tarjeta", botones=[("A", "a")])
    tg.enviar("aviso", guardar=False)
    assert est.d["pendientes"] == []


def test_telegram_sin_chat_no_manda():
    tg, s, _ = bot(lugar=None)
    assert tg.enviar("venta") is None and s.llamadas == [] and tg.puede_mandar is False


def test_telegram_editar():
    tg, s, _ = bot({"ok": True, "result": True},
                   {"ok": False, "error_code": 400, "description": "Bad Request: message is not modified"},
                   {"ok": False, "error_code": 400, "description": "Bad Request: message to edit not found"})
    assert tg.editar(5, "nuevo", [("🔁 Reimprimir", "imp:1")]) is True
    assert s.llamadas[0][1]["message_id"] == 5 and s.llamadas[0][1]["reply_markup"]["inline_keyboard"][0][0][
        "callback_data"] == "imp:1"
    assert tg.editar(5, "nuevo") is True                  # quedó igual: no es error
    assert tg.editar(5, "otro") is False
    assert s.llamadas[2][1]["reply_markup"] == {"inline_keyboard": []}    # sin botones: se quitan
    assert tg.editar(None, "x") is False


def test_telegram_recibir_y_preparar():
    tg, s, _ = bot({"ok": True, "result": {"id": 1, "username": "ventas_ml_bot"}}, {"ok": True, "result": True},
                   {"ok": True, "result": [{"update_id": 9}]})
    assert tg.preparar() == "ventas_ml_bot"
    assert s.llamadas[1][0].endswith("/setMyCommands")
    assert tg.recibir(desde=8, espera=50) == [{"update_id": 9}]
    assert s.llamadas[2][1] == {"timeout": 50, "allowed_updates": ["message", "callback_query"], "offset": 8}


def test_preparar_con_token_que_no_sirve(caplog):
    tg, _, _ = bot({"ok": False, "error_code": 401, "description": "Unauthorized"})
    assert tg.preparar() is None and "no acepta el token" in caplog.text


def test_receptor_marca_lo_primero_como_viejo():
    class TgFalso:
        def __init__(self):
            self.vueltas = [[{"update_id": 3}, {"update_id": 4}], ErrorTelegram("getUpdates: Conflict", 409),
                            [{"update_id": 5}]]
            self.desdes = []

        def recibir(self, desde=None, espera=50):
            self.desdes.append((desde, espera))
            if not self.vueltas:
                r.detener()
                return []
            v = self.vueltas.pop(0)
            if isinstance(v, Exception):
                raise v
            return v

    cola = queue.Queue()
    tg = TgFalso()
    r = Receptor(tg, cola, desde=3, pausa=0)
    r.alto.wait = lambda s: None            # sin esperar en la prueba
    r.run()
    assert [cola.get_nowait() for _ in range(3)] == [("telegram", {"update_id": 3}, True),
                                                     ("telegram", {"update_id": 4}, True),
                                                     ("telegram", {"update_id": 5}, False)]
    assert tg.desdes[0] == (3, 0) and tg.desdes[1] == (5, 50) and tg.desdes[2] == (5, 50)


# ------------------------------------------------------------------ los avisos de Impresión (websocket)
class WsFalso:
    def __init__(self, mensajes):
        self.mensajes = [json.dumps(m) for m in mensajes]
        self.enviados = []

    def recv(self):
        if not self.mensajes:
            raise ConnectionError("se cerró")
        return self.mensajes.pop(0)

    def send(self, texto):
        self.enviados.append(json.loads(texto))

    def settimeout(self, t):
        pass

    def close(self):
        pass


def test_escucha_pasa_los_avisos_de_impresion():
    ws = WsFalso([{"type": "auth_required"}, {"type": "auth_ok"}, {"id": 1, "type": "result", "success": True},
                  {"type": "event", "event": {"event_type": "impresion_aviso",
                                              "data": {"id": "abc", "estado": "impreso"}}},
                  {"type": "event", "event": {"event_type": "otro", "data": {}}}])
    cola = queue.Queue()
    e = Escucha("ws://x", "tok", cola, crear_conexion=lambda url, timeout: ws)
    with pytest.raises(ConnectionError):
        e._una_conexion()
    assert ws.enviados[0] == {"type": "auth", "access_token": "tok"}
    assert ws.enviados[1] == {"id": 1, "type": "subscribe_events", "event_type": "impresion_aviso"}
    assert cola.get_nowait() == ("impresion", {"id": "abc", "estado": "impreso"}, False) and cola.empty()


def test_escucha_con_token_rechazado():
    ws = WsFalso([{"type": "auth_required"}, {"type": "auth_invalid"}])
    e = Escucha("ws://x", "tok", queue.Queue(), crear_conexion=lambda url, timeout: ws)
    with pytest.raises(RuntimeError, match="no aceptó el token"):
        e._una_conexion()


# ------------------------------------------------------------------ la hoja de prueba
def test_hoja_de_prueba_es_un_pdf_de_dos_paginas(tmp_path):
    datos = hoja.hoja_prueba("lun 21 dic, 12:00", "horizontal doble cara")
    assert datos.startswith(b"%PDF-1.4") and datos.rstrip().endswith(b"%%EOF")
    if shutil.which("qpdf"):
        ruta = tmp_path / "prueba.pdf"
        ruta.write_bytes(datos)
        r = subprocess.run(["qpdf", "--check", str(ruta)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        r = subprocess.run(["qpdf", "--show-npages", str(ruta)], capture_output=True, text=True)
        assert r.stdout.strip() == "2"


# ------------------------------------------------------------------ Nextcloud
class SesionNc:
    def __init__(self, *status):
        self.status = list(status)
        self.pedidos = []
        self.headers = {}
        self.auth = None

    def request(self, metodo, url, **kw):
        self.pedidos.append((metodo, url, kw))
        return Resp(self.status.pop(0))

    def mount(self, *a):
        pass


def nc(*status):
    s = SesionNc(*status)
    return Nextcloud("https://nube.ejemplo.com/", "ventas ml", "clave", sesion=s), s


def test_nextcloud_sube_sin_sobrescribir():
    cliente, s = nc(201)
    cliente.subir("Imprimir", "ML Kit x1 - Ana - 7 [horizontal doble cara].pdf", b"%PDF")
    metodo, url, kw = s.pedidos[0]
    assert metodo == "PUT" and kw["headers"]["If-None-Match"] == "*" and kw["data"] == b"%PDF"
    assert url == ("https://nube.ejemplo.com/remote.php/dav/files/ventas%20ml/Imprimir/"
                   "ML%20Kit%20x1%20-%20Ana%20-%207%20%5Bhorizontal%20doble%20cara%5D.pdf")
    assert s.auth == ("ventas ml", "clave")


@pytest.mark.parametrize("status, error", [(412, YaExiste), (409, FaltaCarpeta), (404, FaltaCarpeta),
                                           (401, AccesoNegado), (507, RuntimeError)])
def test_nextcloud_errores_al_subir(status, error):
    cliente, _ = nc(status)
    with pytest.raises(error):
        cliente.subir("Imprimir", "a.pdf", b"%PDF")


def test_nextcloud_existe():
    cliente, s = nc(207, 404)
    assert cliente.existe("Imprimir") is True and cliente.existe("Imprimir") is False
    assert s.pedidos[0][0] == "PROPFIND" and s.pedidos[0][2]["headers"]["Depth"] == "0"


# ------------------------------------------------------------------ configuración
BUENAS = {"modo": "simular", "ml_app_id": "1234567890123456", "ml_clave_secreta": "secreto",
          "ml_redirect_uri": "https://ejemplo.com/ml", "ml_pkce": True, "telegram_token": TOKEN,
          "telegram_chat": "123456789", "sonido": True,
          "nc_url": "https://nube.ejemplo.com/", "nc_usuario": "ventas", "nc_clave": "x", "nc_carpeta": "/Imprimir/",
          "etiqueta_opciones": "horizontal [doble cara]", "revisar_cada_min": 2, "zona_horaria": "America/Mexico_City"}


def test_armar_con_lo_de_siempre():
    cfg = addon.armar(BUENAS)
    assert cfg.lugar == Lugar(123456789) and cfg.nc_carpeta == "Imprimir"
    assert cfg.nextcloud == {"url": "https://nube.ejemplo.com", "usuario": "ventas", "clave": "x", "huella": ""}
    assert cfg.etiqueta_opciones == "horizontal doble cara" and cfg.pkce is True and cfg.telegram_token == TOKEN


@pytest.mark.parametrize("cambio, mensaje", [
    ({"ml_app_id": ""}, "faltan ml_app_id"),
    ({"ml_app_id": "mi-app"}, "es un número"),
    ({"ml_redirect_uri": "http://ejemplo.com/ml"}, "https://"),
    ({"nc_usuario": ""}, "falta nc_usuario"),
    ({"telegram_chat": "mi chat"}, "no es un chat"),
    ({"telegram_token": ""}, "falta telegram_token"),
    ({"telegram_token": "hola"}, "no parece un token de BotFather"),
    ({"zona_horaria": "Marte/Olympus"}, "zona_horaria"),
])
def test_armar_avisa_lo_que_falta(cambio, mensaje):
    with pytest.raises(ErrorConfig, match=mensaje):
        addon.armar({**BUENAS, **cambio})


@pytest.mark.parametrize("escrita, queda", [("08:00", "08:00"), ("7:30", "07:30"), ("19.05", "19:05"), ("", ""),
                                             (None, "")])
def test_hora_del_recordatorio(escrita, queda):
    assert addon.armar({**BUENAS, "recordatorio_hora": escrita}).recordatorio_hora == queda


def test_recordatorio_y_stock_como_vienen_y_mal_escritos():
    cfg = addon.armar(BUENAS)                # opciones de una versión anterior, sin las nuevas
    assert cfg.recordatorio_hora == "08:00" and cfg.stock_minimo == 5
    assert addon.armar({**BUENAS, "stock_minimo": 0}).stock_minimo == 0
    assert addon.armar({**BUENAS, "stock_minimo": "12"}).stock_minimo == 12
    for mala in ("24:00", "8", "a las 8", "08:60"):
        with pytest.raises(ErrorConfig, match="recordatorio_hora va como 08:00"):
            addon.armar({**BUENAS, "recordatorio_hora": mala})
    with pytest.raises(ErrorConfig, match="stock_minimo es un número"):
        addon.armar({**BUENAS, "stock_minimo": "cinco"})


def test_pieza_minima_como_viene_y_mal_escrita():
    assert addon.armar(BUENAS).pieza_minima == 10      # opciones de una versión anterior, sin la opción
    assert addon.armar({**BUENAS, "pieza_minima": 0}).pieza_minima == 0
    assert addon.armar({**BUENAS, "pieza_minima": "25"}).pieza_minima == 25
    with pytest.raises(ErrorConfig, match="pieza_minima es un número"):
        addon.armar({**BUENAS, "pieza_minima": "diez"})


def test_opciones_esquema_y_textos_coinciden():
    """Cada opción de config.yaml tiene su esquema y su texto en las dos traducciones (que van iguales)."""
    raiz = Path(addon.__file__).resolve().parents[1]

    def claves(texto, seccion):
        dentro, halladas = False, []
        for linea in texto.split("\n"):
            if linea and not linea.startswith((" ", "#")):
                dentro = linea.rstrip() == f"{seccion}:"
            elif dentro and re.match(r"^  [a-z_0-9]+:", linea):
                halladas.append(linea.strip().split(":")[0])
        return halladas

    config = (raiz / "config.yaml").read_text(encoding="utf-8")
    es = (raiz / "translations" / "es.yaml").read_text(encoding="utf-8")
    opciones = claves(config, "options")
    assert opciones and opciones == claves(config, "schema") == claves(es, "configuration")
    assert es == (raiz / "translations" / "en.yaml").read_text(encoding="utf-8")
    assert f'version: "{ventas.__version__}"' in config
    assert f"## {ventas.__version__}\n" in (raiz / "CHANGELOG.md").read_text(encoding="utf-8")


def test_armar_sin_nextcloud_ni_chat():
    cfg = addon.armar({**BUENAS, "nc_url": "", "telegram_chat": ""})
    assert cfg.nextcloud is None and cfg.lugar is None


def test_el_token_no_sale_en_los_errores_de_configuracion():
    with pytest.raises(ErrorConfig) as e:
        addon.armar({**BUENAS, "telegram_token": TOKEN + " x"})
    assert TOKEN not in str(e.value)


def test_leer_lugar():
    assert leer_lugar("https://t.me/c/1987654321/123") == Lugar(-1001987654321, 123)
    assert leer_lugar("-1001987654321/5") == Lugar(-1001987654321, 5)
    assert leer_lugar("  ") is None


def test_estado_dañado_empieza_de_cero(tmp_path):
    ruta = tmp_path / "estado.json"
    ruta.write_text("{roto", encoding="utf-8")
    est = Estado(str(ruta))
    assert est.d["envios"] == {} and est.d["pendientes"] == []
    est.d["ml"]["access_token"] = "x"
    est.guardar()
    assert json.loads(ruta.read_text(encoding="utf-8"))["ml"] == {"access_token": "x"}
    assert (ruta.stat().st_mode & 0o777) == 0o600
