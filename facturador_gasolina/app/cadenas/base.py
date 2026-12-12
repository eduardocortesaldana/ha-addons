"""Lo que comparte cada módulo de cadena."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..capturas import Capturas
from ..config import Cuenta
from ..modelos import Resultado, Ticket


class FalloPortal(Exception):
    """El portal no se comportó como esperaba (no encontré un campo o un botón)."""


@dataclass
class Contexto:
    capturas: Capturas
    dir_datos: Path
    modo_prueba: bool = True
    verificar_total: bool = True


class Cadena(Protocol):
    clave: str   # la que va en config.yaml (p. ej. "gal")
    nombre: str  # la que se ve en Telegram

    def reconoce(self, ticket: Ticket) -> bool: ...

    async def facturar(self, ticket: Ticket, cuenta: Cuenta, ctx: Contexto) -> Resultado: ...
