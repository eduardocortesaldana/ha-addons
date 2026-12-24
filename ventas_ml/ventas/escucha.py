"""Escucha a Home Assistant por el websocket del Supervisor: los eventos `impresion_aviso` del add-on Impresión, que
dicen cómo va cada etiqueta mandada a imprimir (imprimiendo, esperando, impreso, falló…). Solo los pasa a la cola
("impresion", datos); los atiende servicio.py. Si la conexión se cae, se vuelve a conectar sola."""
import json
import logging
import threading

log = logging.getLogger("ventas")

EVENTO = "impresion_aviso"
SEG_SILENCIO = 120          # sin nada de Home Assistant en este tiempo, le pregunta si sigue ahí (ping)


class Escucha(threading.Thread):
    def __init__(self, url, token, cola, crear_conexion=None, pausa=15):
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
        from websocket import WebSocketTimeoutException

        ws = self.crear_conexion(self.url, timeout=30)
        try:
            hola = json.loads(ws.recv())
            if hola.get("type") == "auth_required":
                ws.send(json.dumps({"type": "auth", "access_token": self.token}))
                r = json.loads(ws.recv())
                if r.get("type") != "auth_ok":
                    raise RuntimeError("Home Assistant no aceptó el token del add-on")
            ws.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": EVENTO}))
            ws.settimeout(SEG_SILENCIO)
            numero, sin_contestar = 1, 0
            while not self.alto.is_set():
                try:
                    msg = json.loads(ws.recv())
                except WebSocketTimeoutException:
                    if sin_contestar:
                        raise RuntimeError("Home Assistant dejó de contestar") from None
                    numero += 1
                    ws.send(json.dumps({"id": numero, "type": "ping"}))
                    sin_contestar = 1
                    continue
                sin_contestar = 0
                if msg.get("type") == "result" and msg.get("id") == 1:
                    if not msg.get("success"):
                        raise RuntimeError(f"no pude suscribirme a {EVENTO}")
                    log.info("Escuchando los avisos de Impresión.")
                    continue
                if msg.get("type") != "event":
                    continue
                ev = msg.get("event") or {}
                if ev.get("event_type") == EVENTO and isinstance(ev.get("data"), dict):
                    self.cola.put(("impresion", ev["data"], False))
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
                log.warning("Se cortó la escucha de los avisos de Impresión (%s); reintento en %s s.", e, self.pausa)
                self.alto.wait(self.pausa)
