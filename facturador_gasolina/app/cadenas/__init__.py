"""Cadenas de gasolineras que sé facturar.

Para agregar otra: crea su módulo junto a gal.py (una clase con `clave`, `nombre`,
`reconoce()` y `facturar()`), regístrala en CADENAS y agrega su clave en el schema de
config.yaml (cadena: list(gal|otra)).
"""
from __future__ import annotations

from ..modelos import Ticket
from .base import Cadena
from .gal import GAL

CADENAS: dict[str, Cadena] = {c.clave: c for c in (GAL(),)}


def detectar(ticket: Ticket, predeterminada: str | None = None) -> Cadena | None:
    """La cadena se reconoce por el link del ticket; sin link (código escrito), la predeterminada."""
    for cadena in CADENAS.values():
        if cadena.reconoce(ticket):
            return cadena
    if ticket.url:
        return None  # link de una cadena que todavía no conozco
    return CADENAS.get(predeterminada) if predeterminada else None
