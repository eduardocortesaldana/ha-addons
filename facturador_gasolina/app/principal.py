"""Arranque del add-on."""
from __future__ import annotations

import logging
import sys

from telegram import Update

from . import __version__
from .bot import Bot
from .cadenas import CADENAS
from .capturas import limpiar
from .config import cargar
from .registro import Registro
from .servicio import Servicio


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    for ruidoso in ("httpx", "httpcore"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)
    log = logging.getLogger("facturador")

    cfg = cargar()
    log.info("Facturador de gasolina %s · modo prueba: %s", __version__, "sí" if cfg.modo_prueba else "no")
    if not cfg.telegram_token:
        log.error("Falta el token del bot de Telegram en la configuración del add-on.")
        sys.exit(1)
    if not cfg.telegram_chat_ids:
        log.warning("No hay chats permitidos: el bot solo contestará /start con el ID del chat.")
    if not cfg.anthropic_api_key:
        log.info("Sin API key de Anthropic: de las fotos solo leeré QR y códigos de barras.")
    for clave, cuenta in cfg.cuentas.items():
        if clave not in CADENAS:
            log.warning("No conozco la cadena «%s» de la configuración.", clave)
        elif cuenta.faltantes():
            log.warning("A la cuenta «%s» le falta: %s", clave, ", ".join(cuenta.faltantes()))

    limpiar(cfg.dir_capturas, dias=30)
    servicio = Servicio(cfg, Registro(cfg.dir_datos / "facturador.db"))
    Bot(servicio).construir().run_polling(allowed_updates=Update.ALL_TYPES)
