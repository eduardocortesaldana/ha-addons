"""Telegram con el bot propio del add-on (el que creaste con BotFather, «Ventas ML»): manda los avisos y las tarjetas
con su botón, las cambia cuando algo pasa y recibe lo que aprietas o escribes. Para recibir le pregunta a Telegram
(getUpdates), así que no necesita una dirección pública.

El token nunca sale en el registro: va dentro de la dirección de cada llamada y los errores de `requests` la
repiten, así que aquí se cambian por un texto propio (y sin la excepción original encadenada). Los avisos van como
texto plano y sin vista previa de ligas. Los que no salen y no llevan botones se guardan y se reintentan."""
import logging
import os
import threading

import requests

log = logging.getLogger("ventas")

API = os.environ.get("TELEGRAM_API", "https://api.telegram.org")
MAX_PENDIENTES = 50
MAX_TEXTO = 4096
ESPERA_RECIBIR = 50            # segundos que Telegram espera algo nuevo antes de contestar vacío
COMANDOS = [{"command": "ultimas", "description": "Tus últimas ventas y cómo va cada etiqueta"},
            {"command": "despachos", "description": "Los paquetes que tienes por despachar"},
            {"command": "stock", "description": "Cuántas piezas le quedan a cada publicación"},
            {"command": "piezas", "description": "Las piezas que tienes en físico y qué usa cada publicación"},
            {"command": "receta", "description": "Corregir qué piezas usa una publicación"},
            {"command": "autorizar", "description": "Liga para autorizar otra vez en Mercado Libre"},
            {"command": "ayuda", "description": "Qué hace este bot"}]


class ErrorTelegram(RuntimeError):
    def __init__(self, texto, codigo=None, esperar=None):
        super().__init__(texto)
        self.codigo = codigo          # error_code de Telegram (401 token, 409 otro lector, 429 esperar…)
        self.esperar = esperar        # segundos que pide esperar (retry_after)


def teclado(botones):
    """Un renglón [(texto, dato)] o varios [[(texto, dato), …], …] -> reply_markup (sin botones: lista vacía)."""
    if not botones:
        return {"inline_keyboard": []}
    renglones = botones if isinstance(botones[0], list) else [botones]
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in r] for r in renglones if r]}


class Telegram:
    def __init__(self, token, lugar=None, estado=None, simular=False, sesion=None, api=API):
        self.token = token
        self.lugar = lugar            # Lugar(chat, tema): tu chat con el bot; None = solo el registro
        self.estado = estado
        self.simular = simular
        self.s = sesion or requests.Session()
        self.s_recibir = sesion or requests.Session()     # la usa el hilo que recibe: una sesión no se comparte
        self.api = api.rstrip("/")
        if lugar is None:
            log.warning("Sin chat de Telegram: los avisos solo quedan en el registro. Escríbele /start al bot y te "
                        "contesta el número que va en «Chat de Telegram».")

    @property
    def chat(self):
        return self.lugar.chat if self.lugar else None

    @property
    def puede_mandar(self):
        """False en simulación o sin chat: ahí un mensaje que «no salió» no se reintenta, porque no se mandó."""
        return not self.simular and self.lugar is not None

    # ------------------------------------------------------------------ llamadas
    def llamar(self, metodo, datos=None, timeout=30, sesion=None):
        try:
            r = (sesion or self.s).post(f"{self.api}/bot{self.token}/{metodo}", json=datos or {}, timeout=timeout)
        except requests.RequestException as e:
            raise ErrorTelegram(f"{metodo}: Telegram no contestó ({type(e).__name__})") from None
        try:
            cuerpo = r.json()
        except ValueError:
            cuerpo = {}
        if not isinstance(cuerpo, dict):
            cuerpo = {}
        if not cuerpo.get("ok"):
            codigo = cuerpo.get("error_code") or r.status_code
            texto = str(cuerpo.get("description") or f"respuesta {r.status_code}")[:200]
            esperar = (cuerpo.get("parameters") or {}).get("retry_after")
            raise ErrorTelegram(f"{metodo}: {texto}", codigo, esperar)
        return cuerpo.get("result")

    def preparar(self):
        """Revisa el token y deja los comandos del bot. El @usuario del bot, o None si Telegram no lo aceptó."""
        try:
            yo = self.llamar("getMe") or {}
        except ErrorTelegram as e:
            if e.codigo in (401, 404):
                log.error("Telegram no acepta el token del bot: revisa telegram_token (el que te dio BotFather).")
            else:
                log.warning("No pude revisar el bot de Telegram (%s); sigo.", e)
            return None
        try:
            self.llamar("setMyCommands", {"commands": COMANDOS})
        except ErrorTelegram as e:
            log.warning("No pude dejar los comandos del bot: %s", e)
        usuario = str(yo.get("username") or "")
        log.info("Bot de Telegram: @%s.", usuario or "¿?")
        return usuario or None

    # ------------------------------------------------------------------ mandar y cambiar
    def _mandar(self, texto, sonido=False, botones=None, chat=None, tema=None):
        datos = {"chat_id": int(chat if chat is not None else self.lugar.chat), "text": texto[:MAX_TEXTO],
                 "disable_notification": not sonido, "link_preview_options": {"is_disabled": True}}
        if chat is None and self.lugar.tema:
            datos["message_thread_id"] = int(self.lugar.tema)
        elif tema:
            datos["message_thread_id"] = int(tema)
        if botones:
            datos["reply_markup"] = teclado(botones)
        m = self.llamar("sendMessage", datos)
        return int(m["message_id"]) if isinstance(m, dict) and m.get("message_id") else None

    def enviar(self, texto, sonido=False, botones=None, siempre=False, guardar=True):
        """Manda un mensaje a tu chat y devuelve su número (None si no salió o no se mandó). En simulación solo lo
        escribe en el registro, salvo con siempre=True (la liga para autorizar, «probar» y lo que contesta a tus
        comandos). Sin botones, lo que no sale se guarda y se reintenta en la próxima vuelta (salvo con
        guardar=False: ahí lo reintenta quien lo mandó)."""
        if self.simular and not siempre:
            log.info("[aviso, simulación] %s", texto.replace("\n", " · "))
            return None
        if self.lugar is None:
            log.info("[aviso, sin chat] %s", texto.split("\n", 1)[0])
            return None
        try:
            numero = self._mandar(texto, sonido, botones)
            log.info("Aviso enviado: %s", texto.split("\n", 1)[0])
            return numero
        except ErrorTelegram as e:
            if botones or not guardar:
                log.error("No pude mandar un aviso por Telegram (%s).", e)
                return None
            log.error("No pude mandar un aviso por Telegram (%s); lo reintento en la próxima vuelta.", e)
            if self.estado is not None:
                pendientes = self.estado.d["pendientes"]
                pendientes.append({"texto": texto, "sonido": bool(sonido)})
                del pendientes[:-MAX_PENDIENTES]
            return None

    def contestar_a(self, chat, texto, tema=None):
        """Contesta en otro chat (solo para decirle a quien escribe /start qué número poner en la configuración)."""
        try:
            self._mandar(texto, chat=chat, tema=tema)
        except ErrorTelegram as e:
            log.warning("No pude contestar en Telegram: %s", e)

    def editar(self, numero, texto, botones=None):
        """Cambia un mensaje ya enviado, con otros botones o sin ninguno. False si ya no se puede."""
        if not numero or self.lugar is None:
            return False
        datos = {"chat_id": int(self.lugar.chat), "message_id": int(numero), "text": texto[:MAX_TEXTO],
                 "link_preview_options": {"is_disabled": True}, "reply_markup": teclado(botones)}
        try:
            self.llamar("editMessageText", datos)
            return True
        except ErrorTelegram as e:
            if "not modified" in str(e).lower():     # quedó igual que como ya estaba
                return True
            log.warning("No pude cambiar un mensaje de Telegram: %s", e)
            return False

    def contestar(self, callback_id, texto=""):
        """El aviso corto que Telegram muestra arriba al apretar un botón."""
        try:
            self.llamar("answerCallbackQuery", {"callback_query_id": str(callback_id), "text": texto[:190]})
        except ErrorTelegram as e:
            log.warning("No pude contestar el botón: %s", e)

    def reintentar(self):
        if self.simular or self.lugar is None or self.estado is None or not self.estado.d["pendientes"]:
            return
        quedan = []
        for p in self.estado.d["pendientes"]:
            try:
                self._mandar(p["texto"], p.get("sonido", False))
                log.info("Aviso pendiente enviado: %s", p["texto"].split("\n", 1)[0])
            except ErrorTelegram:
                quedan.append(p)
        self.estado.d["pendientes"] = quedan

    # ------------------------------------------------------------------ recibir
    def recibir(self, desde=None, espera=ESPERA_RECIBIR):
        """Lo que llegó al bot desde la actualización `desde`; espera hasta `espera` segundos si no hay nada."""
        datos = {"timeout": int(espera), "allowed_updates": ["message", "callback_query"]}
        if desde is not None:
            datos["offset"] = int(desde)
        r = self.llamar("getUpdates", datos, timeout=espera + 15, sesion=self.s_recibir)
        return r if isinstance(r, list) else []


class Receptor(threading.Thread):
    """Le pregunta a Telegram, sin parar, por lo que llega al bot y lo pasa a la cola ("telegram", update, viejo):
    viejo=True en lo primero que llega al arrancar, que puede ser de cuando el add-on estaba apagado."""

    def __init__(self, tg, cola, desde=None, pausa=15):
        super().__init__(daemon=True, name="telegram")
        self.tg = tg
        self.cola = cola
        self.desde = desde
        self.pausa = pausa
        self.alto = threading.Event()

    def detener(self):
        self.alto.set()

    def run(self):
        desde, primera = self.desde, True
        while not self.alto.is_set():
            try:
                llegaron = self.tg.recibir(desde, espera=0 if primera else ESPERA_RECIBIR)
            except ErrorTelegram as e:
                if e.codigo == 409:
                    log.warning("Otro programa está leyendo los mensajes de este bot (¿el mismo token en otro "
                                "add-on?). Reintento en un minuto.")
                    espera = 60
                elif e.codigo in (401, 404):
                    log.error("Telegram no acepta el token del bot: revisa telegram_token. Reintento en 5 minutos.")
                    espera = 300
                else:
                    espera = int(e.esperar or self.pausa)
                    log.warning("No pude recibir de Telegram (%s); reintento en %s s.", e, espera)
                self.alto.wait(espera)
                continue
            for u in llegaron:
                if isinstance(u, dict) and isinstance(u.get("update_id"), int):
                    desde = u["update_id"] + 1
                    self.cola.put(("telegram", u, primera))
            primera = False
