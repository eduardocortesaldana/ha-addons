import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Fuera del add-on se puede usar un Chrome del sistema en vez del Chromium de Playwright
if "FACTURADOR_CHROMIUM" not in os.environ:
    for candidato in ("google-chrome", "chromium", "chromium-browser"):
        ruta = shutil.which(candidato)
        if ruta:
            os.environ["FACTURADOR_CHROMIUM"] = ruta
            break
