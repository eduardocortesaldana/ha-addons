"""Home Assistant (por el proxy del Supervisor): bajar el archivo que llegó al bot y contestar por Telegram.
El add-on no tiene el token del bot: todo pasa por la integración de Telegram de Home Assistant."""
import logging

import requests

log = logging.getLogger("impresion")


class ErrorHa(RuntimeError):
    pass


def teclado(botones):
    """Botones de Telegram en el formato de Home Assistant: un renglón [(texto, comando)] o varios renglones
    [[(texto, comando), …], …]."""
    if not botones:
        return None
    renglones = botones if isinstance(botones[0], list) else [botones]
    return [[[t, c] for t, c in renglon] for renglon in renglones if renglon]


class Ha:
    def __init__(self, url_core, token):
        self.url = url_core.rstrip("/")
        self.token = token
        self.activo = bool(token)

    def servicio(self, servicio, datos, respuesta=False, timeout=30):
        """Llama una acción de Home Assistant; con respuesta=True devuelve lo que contesta la acción."""
        if not self.activo:
            raise ErrorHa("sin token de Home Assistant")
        dominio, nombre = servicio.split(".", 1)
        url = f"{self.url}/api/services/{dominio}/{nombre}" + ("?return_response" if respuesta else "")
        try:
            r = requests.post(url, timeout=timeout, json=datos, headers={"Authorization": f"Bearer {self.token}"})
        except requests.RequestException as e:
            raise ErrorHa(f"{servicio}: {e}") from e
        if not r.ok:
            raise ErrorHa(f"{servicio}: respuesta {r.status_code}: {r.text[:200]}")
        if respuesta:
            try:
                return r.json().get("service_response")
            except ValueError as e:
                raise ErrorHa(f"{servicio}: respuesta que no es JSON") from e
        return None

    def evento(self, tipo, datos):
        """Dispara un evento en Home Assistant (lo escucha, por ejemplo, el add-on Ventas Mercado Libre)."""
        if not self.activo:
            raise ErrorHa("sin token de Home Assistant")
        try:
            r = requests.post(f"{self.url}/api/events/{tipo}", timeout=15, json=datos,
                              headers={"Authorization": f"Bearer {self.token}"})
        except requests.RequestException as e:
            raise ErrorHa(f"evento {tipo}: {e}") from e
        if not r.ok:
            raise ErrorHa(f"evento {tipo}: respuesta {r.status_code}: {r.text[:200]}")

    def descargar(self, file_id, carpeta, nombre):
        """Baja un archivo de Telegram a `carpeta` (dentro de /media) y devuelve su ruta."""
        resp = self.servicio("telegram_bot.download_file",
                             {"file_id": file_id, "directory_path": carpeta, "file_name": nombre},
                             respuesta=True, timeout=180)
        ruta = (resp or {}).get("file_path")
        if not ruta:
            raise ErrorHa("Home Assistant no dijo dónde guardó el archivo")
        return ruta

    def enviar(self, chat, texto, tema=None, responder_a=None, botones=None, sonido=False):
        """Manda un mensaje y devuelve su número (message_id) o None. botones: un renglón [(texto, comando)] o
        varios. Si el mensaje al que se contesta ya no existe, lo manda sin contestar a nadie."""
        datos = {"chat_id": int(chat), "message": texto, "parse_mode": "plain_text",
                 "disable_web_page_preview": True, "disable_notification": not sonido}
        if tema:
            datos["message_thread_id"] = int(tema)
        if botones:
            datos["inline_keyboard"] = teclado(botones)
        intentos = [dict(datos, reply_to_message_id=int(responder_a)), datos] if responder_a else [datos]
        error = None
        for d in intentos:
            try:
                resp = self.servicio("telegram_bot.send_message", d, respuesta=True)
            except ErrorHa as e:
                error = e
                continue
            # Home Assistant contesta {"chats": [{"chat_id": …, "message_id": …}]}
            mensajes = resp.get("chats") if isinstance(resp, dict) else resp
            for m in mensajes or []:
                if isinstance(m, dict) and m.get("message_id"):
                    return int(m["message_id"])
            log.warning("Home Assistant no dijo el número del mensaje que mandó.")
            return None
        raise error

    def editar(self, chat, numero, texto, botones=None):
        """Cambia el texto de un mensaje ya enviado (sin botones, salvo que se den otros)."""
        datos = {"chat_id": int(chat), "message_id": int(numero), "message": texto, "parse_mode": "plain_text",
                 "disable_web_page_preview": True}
        if botones:
            datos["inline_keyboard"] = teclado(botones)
        self.servicio("telegram_bot.edit_message", datos)

    def borrar(self, chat, numero):
        self.servicio("telegram_bot.delete_message", {"chat_id": int(chat), "message_id": int(numero)})

    def contestar_boton(self, callback_id, texto):
        """El aviso corto que Telegram muestra arriba al apretar un botón."""
        self.servicio("telegram_bot.answer_callback_query",
                      {"callback_query_id": str(callback_id), "message": texto, "show_alert": False})
