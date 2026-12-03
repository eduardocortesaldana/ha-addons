"""Escucha los botones de Telegram (evento `telegram_callback` de Home Assistant) por el websocket del
Supervisor. Solo pasa a la cola los que empiezan con «/fact_»; el resto (por ejemplo el botón de las
actualizaciones) no le toca. Quién apretó el botón se revisa en servicio.py."""
import json
import logging
import threading
import time

log = logging.getLogger("facturas")
PREFIJO = "/fact_"


class EscuchaBotones(threading.Thread):
    def __init__(self, url, token, cola, crear_conexion=None, pausa=30):
        super().__init__(daemon=True, name="botones")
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
                    raise RuntimeError("Home Assistant no aceptó el token para escuchar los botones")
            ws.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": "telegram_callback"}))
            r = json.loads(ws.recv())
            if not r.get("success"):
                raise RuntimeError("no pude suscribirme a los botones de Telegram")
            log.info("Escuchando los botones de Telegram.")
            ws.settimeout(None)
            while not self.alto.is_set():
                msg = json.loads(ws.recv())
                if msg.get("type") != "event":
                    continue
                datos = (msg.get("event") or {}).get("data") or {}
                if str(datos.get("data") or "").startswith(PREFIJO):
                    self.cola.put(datos)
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
                log.warning("Se cortó la escucha de los botones (%s); reintento en %s s.", e, self.pausa)
                time.sleep(self.pausa)
