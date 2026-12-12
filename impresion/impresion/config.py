"""Configuración del servicio (la arma addon.py a partir de las opciones del add-on)."""
import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from .opciones import Opciones


class ErrorConfig(Exception):
    pass


@dataclass(frozen=True)
class Lugar:
    """Un chat de Telegram donde se reciben archivos para imprimir; en un grupo con temas, un tema."""
    chat: int
    tema: int = 0          # message_thread_id; 0 = sin tema (chat privado o grupo sin temas)

    def __str__(self):
        return f"{self.chat}/{self.tema}" if self.tema else str(self.chat)


def leer_lugares(texto):
    """«-1001987654321/123, 1234567890» o la liga de un tema («https://t.me/c/1987654321/123»)."""
    lugares = []
    for parte in re.split(r"[,;\s]+", str(texto or "").strip()):
        if not parte:
            continue
        m = re.search(r"t\.me/c/(\d+)/(\d+)", parte)
        if m:
            lugares.append(Lugar(int("-100" + m.group(1)), int(m.group(2))))
            continue
        m = re.fullmatch(r"(-?\d+)(?:[/:](\d+))?", parte)
        if not m:
            raise ErrorConfig(f"«{parte}» en telegram_chats no es un chat (número) ni chat/tema")
        lugares.append(Lugar(int(m.group(1)), int(m.group(2) or 0)))
    return lugares


def leer_usuarios(texto):
    usuarios = set()
    for parte in re.split(r"[,;\s]+", str(texto or "").strip()):
        if not parte:
            continue
        if not parte.isdigit():
            raise ErrorConfig(f"«{parte}» en telegram_usuarios no es un número de usuario de Telegram")
        usuarios.add(int(parte))
    return usuarios


@dataclass
class Config:
    impresora: str                               # ipp://192.168.0.68/ipp/print
    lugares: list = field(default_factory=list)  # [Lugar]; el primero recibe también los avisos de Nextcloud
    usuarios: set = field(default_factory=set)   # IDs de Telegram que pueden imprimir y apretar los botones
    nextcloud: dict = None                       # url, usuario, clave, huella (None = sin Nextcloud)
    nc_carpeta: str = "Imprimir"
    base: Opciones = field(default_factory=Opciones)   # papel, color y caras de siempre
    max_paginas: int = 20                        # más que esto (páginas × copias) pregunta antes
    max_mb: int = 20
    espera_max_min: int = 30
    revisar_cada_seg: int = 20
    zona: ZoneInfo = field(default_factory=lambda: ZoneInfo("America/Mexico_City"))

    @property
    def avisos(self):
        return self.lugares[0] if self.lugares else None

    def lugar_de(self, chat, tema):
        """El Lugar configurado que corresponde a un mensaje (chat y tema), o None."""
        try:
            chat, tema = int(chat), int(tema or 0)
        except (TypeError, ValueError):
            return None
        for lugar in self.lugares:
            if lugar.chat == chat and lugar.tema == tema:
                return lugar
        return None
