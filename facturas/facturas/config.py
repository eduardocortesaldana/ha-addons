"""Configuración del servicio (la arma addon.py a partir de las opciones del add-on)."""
import re
from dataclasses import dataclass, field
from datetime import date
from zoneinfo import ZoneInfo

RE_RFC = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z\d]{3}$")


class ErrorConfig(Exception):
    pass


def es_rfc(texto):
    return bool(RE_RFC.match(str(texto or "")))


@dataclass
class Buzon:
    servidor: str
    puerto: int
    usuario: str
    clave: str
    carpetas: list = field(default_factory=list)   # vacía = todas, menos enviados, papelera, spam y borradores

    @property
    def corto(self):
        """«invoice@» para los avisos y el registro."""
        return self.usuario.split("@")[0] + "@"


@dataclass
class Duenio:
    clave: str      # "empresa" o "personal"
    nombre: str     # "Whole Ca"
    rfc: str
    carpeta: str    # raíz de sus facturas en Nextcloud, como la ve el usuario del add-on


@dataclass
class Config:
    buzones: list
    duenios: dict                      # clave -> Duenio (solo los que tienen RFC)
    nextcloud: dict                    # url, usuario, clave, huella
    avisos: dict                       # servicio, datos (entity_id, message_thread_id)
    usuarios_permitidos: set = field(default_factory=set)   # IDs de Telegram que pueden apretar los botones
    consultar_sat: bool = True
    dias_sat: int = 3
    adjuntos_peligrosos: bool = True
    no_reconocidos: set = field(default_factory=set)
    revisar_cada_min: int = 10
    zona: ZoneInfo = field(default_factory=lambda: ZoneInfo("America/Mexico_City"))
    historial_desde: date = date(2023, 9, 1)
    horas_avisos: tuple = (10, 21)     # recordatorios y la revisión mensual en el SAT, solo en este horario
    eventos_ha: bool = True            # evento `facturas_guardada` en Home Assistant por cada factura guardada

    def duenio_por_rfc(self, rfc):
        for d in self.duenios.values():
            if d.rfc == rfc:
                return d
        return None
