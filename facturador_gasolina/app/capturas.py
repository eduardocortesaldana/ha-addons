"""Capturas (PNG + HTML) de cada paso en el portal, para revisar y calibrar."""
from __future__ import annotations

import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)
ZONA = ZoneInfo("America/Mexico_City")


class Capturas:
    def __init__(self, base: Path, etiqueta: str) -> None:
        sello = datetime.now(ZONA).strftime("%Y%m%d-%H%M%S")
        nombre = f"{sello}_{re.sub(r'[^A-Za-z0-9_-]', '', etiqueta)}"
        self.dir = Path(base) / nombre
        n = 1
        while self.dir.exists():  # dos intentos en el mismo segundo no se pisan
            n += 1
            self.dir = Path(base) / f"{nombre}-{n}"
        self.archivos: list[Path] = []
        self._n = 0

    async def tomar(self, pagina, nombre: str) -> None:
        """Guarda la pantalla completa y el HTML. Nunca rompe el flujo si falla."""
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._n += 1
            base = self.dir / f"{self._n:02d}-{nombre}"
            png = base.with_suffix(".png")
            await pagina.screenshot(path=str(png), full_page=True)
            base.with_suffix(".html").write_text(await pagina.content(), encoding="utf-8")
            self.archivos.append(png)
        except Exception as e:  # noqa: BLE001
            log.warning("No pude guardar la captura %s: %s", nombre, e)


def limpiar(base: Path, dias: int = 30) -> None:
    """Borra las carpetas de capturas con más de `dias` días."""
    base = Path(base)
    if not base.is_dir():
        return
    limite = time.time() - dias * 86400
    for carpeta in base.iterdir():
        if carpeta.is_dir() and carpeta.stat().st_mtime < limite:
            shutil.rmtree(carpeta, ignore_errors=True)
