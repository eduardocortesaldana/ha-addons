"""Datos que viajan entre el lector de tickets, las cadenas y el bot."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Ticket:
    codigo: str                  # código de facturación (en GAL, el CODEBAR del link)
    siic: str | None = None      # estación (SIIC en el link de GAL)
    url: str | None = None       # link de facturación del QR o impreso
    total: float | None = None
    fecha: str | None = None     # AAAA-MM-DD
    estacion: str | None = None
    origen: str = ""             # cómo se leyó: QR, código de barras, visión, texto

    def resumen(self) -> str:
        partes = [f"ticket {self.codigo}"]
        if self.total is not None:
            partes.append(f"${self.total:,.2f}")
        if self.fecha:
            partes.append(self.fecha)
        return " · ".join(partes)


@dataclass
class Resultado:
    # facturado | prueba_ok | rechazado | revisar | error | duplicado
    estado: str
    mensaje: str
    uuid: str | None = None
    capturas: list[Path] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.estado in ("facturado", "prueba_ok")
