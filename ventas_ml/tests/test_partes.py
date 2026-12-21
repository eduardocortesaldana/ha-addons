"""Telegram, Nextcloud y la configuración del add-on."""
import json

import pytest

from ventas import addon
from ventas.config import ErrorConfig, Lugar, leer_lugar
from ventas.estado import Estado
from ventas.nextcloud import AccesoNegado, FaltaCarpeta, Nextcloud, YaExiste
from ventas.telegram import Telegram


class Resp:
    def __init__(self, status=200, text=""):
        self.status_code = status
        self.ok = 200 <= status < 300
        self.text = text
        self.url = "https://nube.ejemplo.com/x"


# ------------------------------------------------------------------ Telegram
class Post:
    def __init__(self, *status):
        self.status = list(status)
        self.llamadas = []

    def __call__(self, url, json=None, timeout=None, headers=None):
        self.llamadas.append((url, json, headers))
        return Resp(self.status.pop(0) if self.status else 200)


def test_telegram_manda_por_home_assistant(tmp_path):
    post = Post(200)
    tg = Telegram("http://supervisor/core", "tok", Lugar(-1001987654321, 12), Estado(str(tmp_path / "e.json")),
                  post=post)
    assert tg.enviar("🛒 Venta nueva\nlínea 2", sonido=True) is True
    url, datos, cabeceras = post.llamadas[0]
    assert url == "http://supervisor/core/api/services/telegram_bot/send_message"
    assert datos == {"chat_id": -1001987654321, "message": "🛒 Venta nueva\nlínea 2", "parse_mode": "plain_text",
                     "disable_web_page_preview": True, "disable_notification": False, "message_thread_id": 12}
    assert cabeceras == {"Authorization": "Bearer tok"}


def test_telegram_en_simulacion_solo_lo_necesario(tmp_path):
    post = Post()
    tg = Telegram("http://supervisor/core", "tok", Lugar(1), Estado(str(tmp_path / "e.json")), simular=True, post=post)
    tg.enviar("venta")
    assert post.llamadas == []
    tg.enviar("liga para autorizar", siempre=True)
    assert len(post.llamadas) == 1 and post.llamadas[0][1]["disable_notification"] is True


def test_telegram_guarda_y_reintenta_lo_que_no_salio(tmp_path):
    est = Estado(str(tmp_path / "e.json"))
    post = Post(500, 200)
    tg = Telegram("http://supervisor/core", "tok", Lugar(1), est, post=post)
    assert tg.enviar("venta", sonido=True) is False
    assert est.d["pendientes"] == [{"texto": "venta", "sonido": True}]
    tg.reintentar()
    assert est.d["pendientes"] == [] and post.llamadas[1][1]["disable_notification"] is False


def test_telegram_sin_chat_no_manda(tmp_path):
    post = Post()
    tg = Telegram("http://supervisor/core", "tok", None, Estado(str(tmp_path / "e.json")), post=post)
    assert tg.enviar("venta") is True and post.llamadas == []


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
          "ml_redirect_uri": "https://ejemplo.com/ml", "ml_pkce": True, "telegram_chat": "123456789", "sonido": True,
          "nc_url": "https://nube.ejemplo.com/", "nc_usuario": "ventas", "nc_clave": "x", "nc_carpeta": "/Imprimir/",
          "etiqueta_opciones": "horizontal [doble cara]", "revisar_cada_min": 2, "zona_horaria": "America/Mexico_City"}


def test_armar_con_lo_de_siempre():
    cfg = addon.armar(BUENAS)
    assert cfg.lugar == Lugar(123456789) and cfg.nc_carpeta == "Imprimir"
    assert cfg.nextcloud == {"url": "https://nube.ejemplo.com", "usuario": "ventas", "clave": "x", "huella": ""}
    assert cfg.etiqueta_opciones == "horizontal doble cara" and cfg.pkce is True


@pytest.mark.parametrize("cambio, mensaje", [
    ({"ml_app_id": ""}, "faltan ml_app_id"),
    ({"ml_app_id": "mi-app"}, "es un número"),
    ({"ml_redirect_uri": "http://ejemplo.com/ml"}, "https://"),
    ({"nc_usuario": ""}, "falta nc_usuario"),
    ({"telegram_chat": "mi chat"}, "no es un chat"),
    ({"zona_horaria": "Marte/Olympus"}, "zona_horaria"),
])
def test_armar_avisa_lo_que_falta(cambio, mensaje):
    with pytest.raises(ErrorConfig, match=mensaje):
        addon.armar({**BUENAS, **cambio})


def test_armar_sin_nextcloud_ni_telegram():
    cfg = addon.armar({**BUENAS, "nc_url": "", "telegram_chat": ""})
    assert cfg.nextcloud is None and cfg.lugar is None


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
