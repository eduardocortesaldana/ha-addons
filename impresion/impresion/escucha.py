"""Escucha a Home Assistant por el websocket del Supervisor: los archivos que llegan al bot
(`telegram_attachment`), los botones (`telegram_callback`) que empiezan con «/impr_» y los textos
(`telegram_text`, para cuando la tarjeta pide escribir las páginas). Solo los pasa a la cola; de dónde vienen y
quién los mandó se revisa en servicio.py."""
import json
import logging
import threading
import time

log = logging.getLogger("impresion")
PREFIJO = "/impr_"
EVENTOS = {"telegram_attachment": "archivo", "telegram_callback": "boton", "telegram_text": "texto"}


class Escucha(threading.Thread):
    def __init__(self, url, token, cola, crear_conexion=None, pausa=10):
        super().__init__(daemon=True, name="escucha")
        self.url = url
        self.token = token
        self.cola = cola
        self.pausa = pausa
        self.alto = threading.Event()
        if crear_conexion is None:
            import websocket   # websocket-client
            crear_conexion = websocket.create_connection
        self.crear_conexion = crear_conexion

    def detener(self):
        self.alto.set()

    def _una_conexion(self):
        ws = self.crear_conexion(self.url, timeout=30)
        try:
            hola = json.loads(ws.recv())
            if hola.get("type") == "auth_required":
                ws.send(json.dumps({"type": "auth", "access_token": self.token}))
                r = json.loads(ws.recv())
                if r.get("type") != "auth_ok":
                    raise RuntimeError("Home Assistant no aceptó el token para escuchar a Telegram")
            faltan = {}
            for i, evento in enumerate(EVENTOS, 1):
                ws.send(json.dumps({"id": i, "type": "subscribe_events", "event_type": evento}))
                faltan[i] = evento
            ws.settimeout(None)
            while not self.alto.is_set():
                msg = json.loads(ws.recv())
                if msg.get("type") == "result" and msg.get("id") in faltan:
                    evento = faltan.pop(msg["id"])
                    if not msg.get("success"):
                        raise RuntimeError(f"no pude suscribirme a {evento}")
                    if not faltan:
                        log.info("Escuchando lo que llega al bot de Telegram.")
                    continue
                if msg.get("type") != "event":
                    continue
                ev = msg.get("event") or {}
                tipo = EVENTOS.get(ev.get("event_type"))
                datos = ev.get("data") or {}
                if tipo == "boton" and not str(datos.get("data") or "").startswith(PREFIJO):
                    continue
                if tipo:
                    self.cola.put((tipo, datos))
        finally:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass

    def run(self):
        while not self.alto.is_set():
            try:
                self._una_conexion()
            except Exception as e:  # noqa: BLE001
                if self.alto.is_set():
                    return
                log.warning("Se cortó la escucha de Telegram (%s); reintento en %s s.", e, self.pausa)
                time.sleep(self.pausa)
