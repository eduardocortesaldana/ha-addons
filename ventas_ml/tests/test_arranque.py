"""Arranca el add-on completo (`python -m ventas`) contra un Supervisor y un Telegram simulados: lee las opciones,
manda la liga para autorizar con el bot y regresa solas las opciones de un solo uso. No toca Mercado Libre (sin
autorizar no consulta)."""
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ADDON = Path(__file__).resolve().parents[1]


TOKEN = "123456789:" + "B" * 35


class Supervisor(BaseHTTPRequestHandler):
    """El Supervisor (/addons/self/options) y, en /bot<token>/<método>, la API de Telegram."""
    recibido = []

    def do_POST(self):
        cuerpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self.recibido.append((self.path, self.headers.get("Authorization"), cuerpo))
        if self.path.startswith("/bot"):
            metodo = self.path.rsplit("/", 1)[-1]
            if metodo == "getUpdates" and cuerpo.get("timeout"):
                time.sleep(0.5)
            resultado = {"getMe": {"id": 1, "username": "prueba_bot"}, "getUpdates": [],
                         "sendMessage": {"message_id": len(self.recibido)}}.get(metodo, True)
            respuesta = json.dumps({"ok": True, "result": resultado}).encode()
        else:
            respuesta = json.dumps({"result": "ok", "data": {}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(respuesta)))
        self.end_headers()
        self.wfile.write(respuesta)

    def log_message(self, *a):
        pass


@pytest.fixture
def supervisor():
    Supervisor.recibido = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Supervisor)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


def correr(tmp_path, supervisor, opciones, segundos=4):
    ruta = tmp_path / "options.json"
    ruta.write_text(json.dumps(opciones), encoding="utf-8")
    url = f"http://127.0.0.1:{supervisor.server_address[1]}"
    env = {**os.environ, "ADDON_OPTIONS": str(ruta), "ESTADO": str(tmp_path / "estado.json"),
           "SUPERVISOR_URL": url, "SUPERVISOR_TOKEN": "tok", "TELEGRAM_API": url,
           "HA_WEBSOCKET": "ws://127.0.0.1:9/", "PYTHONPATH": str(ADDON)}
    p = subprocess.Popen([sys.executable, "-m", "ventas"], cwd=tmp_path, env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    fin = time.time() + segundos
    while time.time() < fin and p.poll() is None:
        time.sleep(0.1)
    p.terminate()
    salida, _ = p.communicate(timeout=10)
    return p.returncode, salida


OPCIONES = {"modo": "probar", "ml_app_id": "1234567890123456", "ml_clave_secreta": "secreto",
            "ml_redirect_uri": "https://ejemplo.com/ml", "ml_pkce": True, "ml_autorizacion": "TG-viejo",
            "telegram_token": TOKEN, "telegram_chat": "123456789", "sonido": True, "nc_url": "", "nc_usuario": "",
            "nc_clave": "", "nc_huella_sha256": "", "nc_carpeta": "Imprimir",
            "etiqueta_opciones": "horizontal doble cara", "revisar_cada_min": 2, "recordatorio_hora": "08:00",
            "stock_minimo": 5, "zona_horaria": "America/Mexico_City"}


def test_arranque_sin_autorizar(tmp_path, supervisor, monkeypatch):
    # El código pegado no se puede canjear sin red: debe avisar, mandar liga nueva, probar y regresar las opciones
    codigo, salida = correr(tmp_path, supervisor, {**OPCIONES, "ml_autorizacion": "hola"})
    assert codigo == 0, salida
    al_bot = [(p, c) for p, _, c in Supervisor.recibido if p.startswith(f"/bot{TOKEN}/")]
    mensajes = [c["text"] for p, c in al_bot if p.endswith("/sendMessage")]
    assert all(c["chat_id"] == 123456789 for p, c in al_bot if p.endswith("/sendMessage"))
    assert any("no pude usar lo que pegaste en ml_autorizacion" in m for m in mensajes)
    assert any("🧪 Ventas Mercado Libre: prueba" in m for m in mensajes)
    ligas = [m for m in mensajes if "https://auth.mercadolibre.com.mx/authorization?" in m]
    assert ligas and len({m.split("authorization?")[1].split()[0] for m in ligas}) == 1   # siempre la misma liga
    assert any(p.endswith("/getUpdates") for p, _ in al_bot) and any(p.endswith("/setMyCommands") for p, _ in al_bot)
    (_, autorizacion, opciones), = [r for r in Supervisor.recibido if r[0] == "/addons/self/options"]
    assert autorizacion == "Bearer tok"
    assert opciones["options"]["modo"] == "simular" and opciones["options"]["ml_autorizacion"] == ""
    assert opciones["options"]["ml_clave_secreta"] == "secreto"          # lo demás se queda como estaba
    assert "Bot de Telegram: @prueba_bot." in salida
    assert "Traceback" not in salida and "secreto" not in salida and TOKEN not in salida


def test_error_de_configuracion_se_explica(tmp_path, supervisor):
    codigo, salida = correr(tmp_path, supervisor, {**OPCIONES, "ml_app_id": ""}, segundos=3)
    assert codigo == 1 and "Error de configuración: faltan ml_app_id" in salida
    codigo, salida = correr(tmp_path, supervisor, {**OPCIONES, "telegram_token": ""}, segundos=3)
    assert codigo == 1 and "Error de configuración: falta telegram_token" in salida
