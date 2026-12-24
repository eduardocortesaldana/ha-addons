"""Configuración del servicio (la arma addon.py a partir de las opciones del add-on)."""
import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

SITIO_AUTORIZACION = "https://auth.mercadolibre.com.mx"


class ErrorConfig(Exception):
    pass


@dataclass(frozen=True)
class Lugar:
    """Tu chat con el bot «Ventas ML» (en un chat privado, tu número de usuario); en un grupo con temas, un tema."""
    chat: int
    tema: int = 0          # message_thread_id; 0 = sin tema (chat privado o grupo sin temas)

    def __str__(self):
        return f"{self.chat}/{self.tema}" if self.tema else str(self.chat)


def leer_lugar(texto):
    """«1234567890», «-1001987654321/123» o la liga de un tema («https://t.me/c/1987654321/123»). None si va vacío."""
    t = str(texto or "").strip()
    if not t:
        return None
    m = re.search(r"t\.me/c/(\d+)/(\d+)", t)
    if m:
        return Lugar(int("-100" + m.group(1)), int(m.group(2)))
    m = re.fullmatch(r"(-?\d+)(?:[/:](\d+))?", t)
    if not m:
        raise ErrorConfig(f"«{t}» en telegram_chat no es un chat (número) ni chat/tema")
    return Lugar(int(m.group(1)), int(m.group(2) or 0))


@dataclass
class Config:
    app_id: str                                  # el App ID de tu app en Mercado Libre
    clave_secreta: str
    redirect_uri: str                            # la misma dirección https:// que pusiste en la app
    pkce: bool = True
    sitio_auth: str = SITIO_AUTORIZACION
    telegram_token: str = ""                     # el del bot «Ventas ML», de BotFather
    lugar: Lugar = None                          # None = los avisos solo quedan en el registro
    sonido: bool = True                          # el aviso de venta nueva (y de cancelada) suena; lo demás no
    nextcloud: dict = None                       # url, usuario, clave, huella (None = sin Nextcloud: sin etiquetas)
    nc_carpeta: str = "Imprimir"
    etiqueta_opciones: str = "horizontal doble cara"   # entre corchetes en el nombre (con «directo»): para Impresión
    revisar_cada_min: int = 2
    recordatorio_hora: str = "08:00"             # el recordatorio de despacho de cada mañana ("" = sin recordatorio)
    stock_minimo: int = 5                        # avisa cuando a una publicación le queda esto o menos (0 = no avisa)
    pieza_minima: int = 10                       # avisa cuando de una pieza en físico queda esto o menos (0 = no avisa)
    zona: ZoneInfo = field(default_factory=lambda: ZoneInfo("America/Mexico_City"))
