"""Avisos por Telegram a través de Home Assistant (la integración de Telegram): el add-on no tiene el token del bot.
Van como texto plano y sin vista previa de ligas. Si Home Assistant no contesta, el aviso se guarda y se reintenta en
la próxima vuelta."""
import logging

import requests

log = logging.getLogger("ventas")

MAX_PENDIENTES = 50


class Telegram:
    def __init__(self, url_core, token, lugar, estado=None, simular=False, post=None):
        self.url = url_core.rstrip("/")
        self.token = token
        self.lugar = lugar
        self.estado = estado
        self.simular = simular
        self.post = post or requests.post
        self.activo = bool(token) and lugar is not None
        if not self.activo:
            log.warning("Sin chat de Telegram (o sin token de Home Assistant): los avisos solo quedan en el registro.")

    def _mandar(self, texto, sonido):
        datos = {"chat_id": int(self.lugar.chat), "message": texto, "parse_mode": "plain_text",
                 "disable_web_page_preview": True, "disable_notification": not sonido}
        if self.lugar.tema:
            datos["message_thread_id"] = int(self.lugar.tema)
        r = self.post(f"{self.url}/api/services/telegram_bot/send_message", json=datos, timeout=20,
                      headers={"Authorization": f"Bearer {self.token}"})
        if not r.ok:
            raise RuntimeError(f"Home Assistant contestó {r.status_code}")

    def enviar(self, texto, sonido=False, siempre=False):
        """Manda el aviso. En simulación solo lo escribe en el registro, salvo con siempre=True (la liga para
        autorizar y el resultado de «probar», que hacen falta para dejarlo listo)."""
        if self.simular and not siempre:
            log.info("[aviso, simulación] %s", texto.replace("\n", " · "))
            return True
        if not self.activo:
            log.info("[aviso, sin Telegram] %s", texto.split("\n", 1)[0])
            return True
        try:
            self._mandar(texto, sonido)
            log.info("Aviso enviado: %s", texto.split("\n", 1)[0])
            return True
        except Exception as e:  # noqa: BLE001
            log.error("No pude mandar el aviso (%s); lo reintento en la próxima vuelta.", e)
            if self.estado is not None:
                pendientes = self.estado.d["pendientes"]
                pendientes.append({"texto": texto, "sonido": bool(sonido)})
                del pendientes[:-MAX_PENDIENTES]
            return False

    def reintentar(self):
        if self.simular or not self.activo or self.estado is None or not self.estado.d["pendientes"]:
            return
        quedan = []
        for p in self.estado.d["pendientes"]:
            try:
                self._mandar(p["texto"], p.get("sonido", False))
                log.info("Aviso pendiente enviado: %s", p["texto"].split("\n", 1)[0])
            except Exception:  # noqa: BLE001
                quedan.append(p)
        self.estado.d["pendientes"] = quedan
