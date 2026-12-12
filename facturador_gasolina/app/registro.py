"""Registro en SQLite de los tickets procesados (evita facturar dos veces)."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .modelos import Resultado, Ticket

ZONA = ZoneInfo("America/Mexico_City")


class Registro:
    def __init__(self, ruta: Path) -> None:
        ruta = Path(ruta)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(ruta)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS tickets (
                cadena TEXT NOT NULL,
                codigo TEXT NOT NULL,
                siic TEXT,
                total REAL,
                fecha_ticket TEXT,
                estado TEXT NOT NULL,
                mensaje TEXT,
                uuid TEXT,
                intentos INTEGER NOT NULL DEFAULT 1,
                creado TEXT NOT NULL,
                actualizado TEXT NOT NULL,
                PRIMARY KEY (cadena, codigo)
            )"""
        )
        self._db.commit()

    def buscar(self, cadena: str, codigo: str) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT * FROM tickets WHERE cadena = ? AND codigo = ?", (cadena, codigo)
        ).fetchone()

    def buscar_codigo(self, codigo: str) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT * FROM tickets WHERE codigo = ? ORDER BY actualizado DESC LIMIT 1", (codigo,)
        ).fetchone()

    def guardar(self, cadena: str, ticket: Ticket, resultado: Resultado) -> None:
        ahora = datetime.now(ZONA).isoformat(timespec="seconds")
        self._db.execute(
            """INSERT INTO tickets
                 (cadena, codigo, siic, total, fecha_ticket, estado, mensaje, uuid, creado, actualizado)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(cadena, codigo) DO UPDATE SET
                 siic = COALESCE(excluded.siic, siic),
                 total = COALESCE(excluded.total, total),
                 fecha_ticket = COALESCE(excluded.fecha_ticket, fecha_ticket),
                 estado = excluded.estado,
                 mensaje = excluded.mensaje,
                 uuid = COALESCE(excluded.uuid, uuid),
                 intentos = intentos + 1,
                 actualizado = excluded.actualizado""",
            (
                cadena, ticket.codigo, ticket.siic, ticket.total, ticket.fecha,
                resultado.estado, resultado.mensaje, resultado.uuid, ahora, ahora,
            ),
        )
        self._db.commit()

    def ultimos(self, n: int = 10) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT * FROM tickets ORDER BY actualizado DESC LIMIT ?", (n,)
        ).fetchall()
