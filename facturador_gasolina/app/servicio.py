"""Orquesta un ticket: detectar la cadena, evitar duplicados, facturar y registrar."""
from __future__ import annotations

import asyncio
import logging

from . import cadenas
from .cadenas.base import Contexto
from .capturas import Capturas
from .config import Config
from .modelos import Resultado, Ticket
from .registro import Registro

log = logging.getLogger(__name__)
LIMITE_SEGUNDOS = 300


class Servicio:
    def __init__(self, cfg: Config, registro: Registro) -> None:
        self.cfg = cfg
        self.registro = registro
        self._candado = asyncio.Lock()  # un navegador a la vez: cuida la RAM del mini PC

    def cadena_predeterminada(self) -> str | None:
        return next(iter(self.cfg.cuentas), None)

    async def facturar(
        self, ticket: Ticket, *, verificar_total: bool = True, cadena: str | None = None
    ) -> tuple[str, Resultado]:
        if cadena:
            modulo = cadenas.CADENAS.get(cadena)
        else:
            modulo = cadenas.detectar(ticket, self.cadena_predeterminada())
        if modulo is None:
            return "Cadena desconocida", Resultado("error", "Todavía no sé facturar tickets de esa cadena.")
        cuenta = self.cfg.cuentas.get(modulo.clave)
        if cuenta is None:
            return modulo.nombre, Resultado("error", f"No hay una cuenta configurada para {modulo.nombre}.")

        previo = self.registro.buscar(modulo.clave, ticket.codigo)
        if previo is not None and previo["estado"] == "facturado":
            detalle = f" (UUID {previo['uuid']})" if previo["uuid"] else ""
            return modulo.nombre, Resultado("duplicado", f"Ya lo facturé el {previo['actualizado'][:10]}{detalle}.")

        capturas = Capturas(self.cfg.dir_capturas, f"{modulo.clave}-{ticket.codigo}")
        ctx = Contexto(
            capturas=capturas,
            dir_datos=self.cfg.dir_datos,
            modo_prueba=self.cfg.modo_prueba,
            verificar_total=verificar_total,
        )
        async with self._candado:
            try:
                resultado = await asyncio.wait_for(modulo.facturar(ticket, cuenta, ctx), LIMITE_SEGUNDOS)
            except asyncio.TimeoutError:
                resultado = Resultado(
                    "revisar", "El portal tardó más de 5 minutos. Revisa tu correo antes de reintentar."
                )
            except Exception as e:  # noqa: BLE001
                log.exception("Falló la facturación del ticket %s", ticket.codigo)
                resultado = Resultado("error", f"Falló algo inesperado: {e}")
        if not resultado.capturas:
            resultado.capturas = list(capturas.archivos)
        self.registro.guardar(modulo.clave, ticket, resultado)
        log.info("Ticket %s (%s): %s · %s", ticket.codigo, modulo.clave, resultado.estado, resultado.mensaje)
        return modulo.nombre, resultado
