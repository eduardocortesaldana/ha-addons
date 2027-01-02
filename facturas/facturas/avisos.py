"""Avisos por Telegram a través de Home Assistant (telegram_bot), y los botones ✅/🚫.

Los avisos van como texto plano (`parse_mode: plain_text`) y sin vista previa de ligas. El texto que viene
de un correo o de un XML llega aquí ya limpio (nombres.py): sin puntos ni diagonales que formen una liga.
"""
import logging

import requests

log = logging.getLogger("facturas")
MAX_EVENTOS_PENDIENTES = 200   # si Home Assistant no contesta por días, no crece sin fin


class Avisos:
    def __init__(self, url_core, token, servicio="telegram_bot.send_message", datos=None, estado=None,
                 simular=False, avisar_sin_token=True):
        self.url = url_core.rstrip("/")
        self.token = token
        self.servicio = servicio
        self.datos = dict(datos or {})
        self.estado = estado
        self.simular = simular
        self.activo = bool(token)
        if not self.activo and avisar_sin_token:
            log.warning("Sin token de Home Assistant: los avisos solo se escriben en el registro.")

    def _llamar(self, servicio, carga):
        dominio, nombre = servicio.split(".", 1)
        r = requests.post(f"{self.url}/api/services/{dominio}/{nombre}", timeout=20,
                          headers={"Authorization": f"Bearer {self.token}"}, json=carga)
        if not r.ok:
            raise RuntimeError(f"respuesta {r.status_code}: {r.text[:200]}")

    def _carga(self, texto, botones):
        carga = dict(self.datos)
        carga.update({"message": texto, "parse_mode": "plain_text", "disable_web_page_preview": True})
        if botones:
            carga["inline_keyboard"] = [", ".join(f"{t}:{c}" for t, c in botones)]
        return carga

    def probar(self, texto, botones=None):
        if not self.activo:
            raise RuntimeError("Sin token de Home Assistant.")
        self._llamar(self.servicio, self._carga(texto, botones))

    def enviar(self, texto, botones=None):
        """botones: [(texto, comando)] en un solo renglón, por ejemplo [("✅ Es mía", "/fact_si 1a2b3c4d")]."""
        if self.simular:
            log.info("[aviso, simulación] %s", texto.replace("\n", " · "))
            return True
        if not self.activo:
            log.info("[aviso] %s", texto.replace("\n", " · "))
            return True
        try:
            self._llamar(self.servicio, self._carga(texto, botones))
            log.info("Aviso enviado: %s", texto.split("\n", 1)[0])
            return True
        except Exception as e:  # noqa: BLE001
            log.error("No pude enviar el aviso (%s); lo reintento en la próxima vuelta.", e)
            if self.estado is not None:
                self.estado.d["pendientes"].append({"texto": texto, "botones": [list(b) for b in botones or []]})
            return False

    def reintentar(self):
        if self.simular or not self.activo or self.estado is None:
            return
        if self.estado.d["pendientes"]:
            quedan = []
            for p in self.estado.d["pendientes"]:
                try:
                    self._llamar(self.servicio, self._carga(p["texto"], [tuple(b) for b in p.get("botones") or []]))
                    log.info("Aviso pendiente enviado: %s", p["texto"].split("\n", 1)[0])
                except Exception:  # noqa: BLE001
                    quedan.append(p)
            self.estado.d["pendientes"] = quedan
        if self.estado.d.get("eventos"):
            quedan = []
            for e in self.estado.d["eventos"]:
                try:
                    self._evento(e["tipo"], e["datos"])
                    log.info("Evento pendiente enviado a Home Assistant: %s %s", e["tipo"], str(e["datos"].get("uuid", ""))[:8])
                except Exception:  # noqa: BLE001
                    quedan.append(e)
            self.estado.d["eventos"] = quedan[-MAX_EVENTOS_PENDIENTES:]

    def _evento(self, tipo, datos):
        r = requests.post(f"{self.url}/api/events/{tipo}", timeout=20,
                          headers={"Authorization": f"Bearer {self.token}"}, json=datos)
        if not r.ok:
            raise RuntimeError(f"respuesta {r.status_code}: {r.text[:200]}")

    def evento(self, tipo, datos):
        """Dispara un evento de Home Assistant, para automatizaciones. Si falla, se reintenta en la próxima vuelta."""
        if self.simular:
            log.info("[evento, simulación] %s %s", tipo, str(datos.get("uuid", ""))[:8])
            return True
        if not self.activo:
            return True
        try:
            self._evento(tipo, datos)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("No pude mandar el evento %s a Home Assistant (%s); lo reintento en la próxima vuelta.", tipo, e)
            if self.estado is not None:
                self.estado.d.setdefault("eventos", []).append({"tipo": tipo, "datos": datos})
                self.estado.d["eventos"] = self.estado.d["eventos"][-MAX_EVENTOS_PENDIENTES:]
            return False

    def responder_boton(self, callback_id, texto):
        """La respuesta corta que Telegram muestra al apretar un botón."""
        if self.simular or not self.activo or not callback_id:
            return
        try:
            self._llamar("telegram_bot.answer_callback_query",
                         {"callback_query_id": str(callback_id), "message": texto, "show_alert": False})
        except Exception as e:  # noqa: BLE001
            log.warning("No pude contestar el botón: %s", e)

    def editar(self, chat_id, message_id, texto):
        """Cambia el texto de un aviso ya enviado (y le quita los botones)."""
        if self.simular or not self.activo or not message_id:
            return
        try:
            self._llamar("telegram_bot.edit_message", {"chat_id": chat_id, "message_id": message_id,
                                                        "message": texto, "parse_mode": "plain_text",
                                                        "disable_web_page_preview": True})
        except Exception as e:  # noqa: BLE001
            log.warning("No pude editar el aviso: %s", e)
