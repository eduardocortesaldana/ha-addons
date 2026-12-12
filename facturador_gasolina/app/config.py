"""Lee las opciones del add-on (Home Assistant las deja en /data/options.json)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

RUTA_OPCIONES = Path(os.environ.get("FACTURADOR_OPCIONES", "/data/options.json"))
DIR_DATOS = Path(os.environ.get("FACTURADOR_DATOS", "/data"))
# /config es la carpeta del add-on que se ve desde HA en /addon_configs/…_facturador_gasolina
DIR_CAPTURAS = Path(os.environ.get("FACTURADOR_CAPTURAS", "/config/capturas"))
MODELO_VISION = "claude-haiku-5-5"


@dataclass
class Cuenta:
    """Acceso al portal de facturación de una cadena de gasolineras."""

    cadena: str
    usuario: str
    contrasena: str
    rfc: str
    siic_predeterminado: str | None = None

    def faltantes(self) -> list[str]:
        # La contraseña es opcional: GAL entra solo con el RFC
        return [nombre for nombre in ("usuario", "rfc") if not getattr(self, nombre)]


@dataclass
class Config:
    telegram_token: str
    telegram_chat_ids: list[int] = field(default_factory=list)
    anthropic_api_key: str | None = None
    modelo_vision: str = MODELO_VISION
    modo_prueba: bool = True
    enviar_capturas: bool = True
    cuentas: dict[str, Cuenta] = field(default_factory=dict)
    dir_datos: Path = DIR_DATOS
    dir_capturas: Path = DIR_CAPTURAS


def _texto(valor) -> str:
    return str(valor or "").strip()


def cargar(ruta: Path = RUTA_OPCIONES) -> Config:
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    cuentas: dict[str, Cuenta] = {}
    for c in datos.get("cuentas") or []:
        cuenta = Cuenta(
            cadena=_texto(c.get("cadena")).lower(),
            usuario=_texto(c.get("usuario")),
            contrasena=str(c.get("contrasena") or ""),
            rfc=_texto(c.get("rfc")).upper(),
            siic_predeterminado=_texto(c.get("siic_predeterminado")) or None,
        )
        if cuenta.cadena:
            cuentas[cuenta.cadena] = cuenta
    return Config(
        telegram_token=_texto(datos.get("telegram_token")),
        telegram_chat_ids=[int(x) for x in datos.get("telegram_chat_ids") or []],
        anthropic_api_key=_texto(datos.get("anthropic_api_key")) or None,
        modelo_vision=_texto(datos.get("modelo_vision")) or MODELO_VISION,
        modo_prueba=bool(datos.get("modo_prueba", True)),
        enviar_capturas=bool(datos.get("enviar_capturas", True)),
        cuentas=cuentas,
    )
