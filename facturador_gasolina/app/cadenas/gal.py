"""Grupo GAL: autofacturación en br.gasolinamexico.mx (sistema Brentec).

No conozco el HTML del portal detrás del inicio de sesión, así que el flujo busca campos y
botones por su texto visible y guarda capturas de cada paso. Si el portal cambia o algo no
cuadra, ajusta las listas BOTON_* y CAMPOS_* de abajo.

Flujo:
1. Abrir el link del ticket (…DEFAULTAPP.ASPX?CODEBAR=<código>&SIIC=<estación>).
2. Si pide sesión: usuario + contraseña + «Recordarme» → «Iniciar Sesion».
3. Con el código puesto, avanzar («INICIAR», «Siguiente»…) hasta que aparezca «Enviar».
4. Revisar que se vean tu RFC y el total del ticket. En modo prueba se detiene aquí.
5. «Enviar», aceptar la confirmación y esperar el mensaje de éxito o de error.
"""
from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from urllib.parse import urlencode

from playwright.async_api import BrowserContext, Locator, Page

from ..config import Cuenta
from ..modelos import Resultado, Ticket
from ..textos import contiene_rfc, en_alertas, linea_nueva, total_en
from .base import Contexto, FalloPortal
from .web import (
    boton,
    campo_texto_antes_de,
    esperar,
    input_con_valor,
    navegador,
    primero_visible,
    texto_pagina,
)

log = logging.getLogger(__name__)

PORTAL = "https://br.gasolinamexico.mx/FACTURACION_GALCDMX/DEFAULTAPP.ASPX"
DOMINIO = "gasolinamexico.mx"


def _exacto(*opciones: str) -> re.Pattern:
    return re.compile(r"^\s*(?:" + "|".join(opciones) + r")\s*$", re.I)


BOTON_INICIAR_SESION = _exacto(r"iniciar\s+sesi[oó]n", "entrar", "ingresar", "acceder")
# GAL (Brentec) entra solo con el RFC, en la barra de arriba: «ESCRIBE TU RFC» + «ACEPTAR» + «Recordarme».
# Visto en la captura del 12 dic 2026: input#txt1USer.txt1USer e input[type=submit][name=btnIniciaSesion2].
# Las cajas de contraseña del HTML están dentro de ventanas ocultas (registro e inicio con usuario).
CAMPO_RFC_SESION = "input#txt1USer, input.txt1USer, input[placeholder*='escribe tu rfc' i]"
BOTON_RFC_SESION = "input[name=btnIniciaSesion2], input[type=submit][id^=btnIniciaSesion]"
BOTON_ENVIAR = _exacto("enviar", r"enviar\s+factura")
BOTON_CONFIRMAR = _exacto("aceptar", "s[ií]", "confirmar", "ok")
# Para pasar del código del ticket a la pantalla con «Enviar», en orden de preferencia
BOTONES_AVANZAR = [_exacto(p) for p in ("iniciar", "siguiente", "agregar", "buscar", "validar", "continuar")]

_EDITABLE = ":not([type=hidden]):not([type=password]):not([readonly]):not([disabled])"
_NO_ES_CODIGO = "".join(
    f":not([{atributo}*='{palabra}' i])"
    for atributo in ("id", "name", "placeholder")
    for palabra in ("postal", "cliente")
)
CAMPOS_USUARIO = [
    f"input[{atributo}*='{palabra}' i]{_EDITABLE}"
    for palabra in ("usuario", "user", "rfc")
    for atributo in ("id", "name", "placeholder")
]
CAMPOS_CODIGO = [
    f"input[{atributo}*='{palabra}' i]{_EDITABLE}{_NO_ES_CODIGO}"
    for palabra in ("codebar", "barras", "digo", "ticket", "folio")
    for atributo in ("id", "name", "placeholder")
]

EXITO = re.compile(
    r"factura\w*\s+(?:\w+\s+){0,3}?(?:generad|timbrad|enviad|emitid|cread)"
    r"|(?:generad|timbrad|emitid|enviad)\w*\s+(?:correctamente|con\s+[eé]xito|exitosamente)"
    r"|folio\s+fiscal|\buuid\b|se\s+(?:ha\s+)?enviado|[eé]xito",
    re.I,
)
ERROR = re.compile(
    r"ya\s+(?:ha\s+sido\s+|fue\s+|se\s+encuentra\s+|est[aá]\s+)?facturad|no\s+existe|no\s+se\s+encontr"
    r"|inv[aá]lid|incorrect|vencid|expirad|fuera\s+de\s+(?:tiempo|plazo|per[ií]odo)"
    r"|no\s+(?:es|fue)\s+posible|no\s+se\s+pudo|error",
    re.I,
)
UUID = re.compile(r"\b[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\b", re.I)
ESPERA_RESULTADO = 90  # segundos después de dar «Enviar»


class GAL:
    clave = "gal"
    nombre = "Grupo GAL"

    def __init__(self, portal: str = PORTAL) -> None:
        self.portal = portal

    def reconoce(self, ticket: Ticket) -> bool:
        return bool(ticket.url) and DOMINIO in ticket.url.lower()

    def url_ticket(self, ticket: Ticket, cuenta: Cuenta) -> str:
        params = {"CODEBAR": ticket.codigo}
        siic = ticket.siic or cuenta.siic_predeterminado
        if siic:
            params["SIIC"] = siic
        return f"{self.portal}?{urlencode(params)}"

    async def facturar(self, ticket: Ticket, cuenta: Cuenta, ctx: Contexto) -> Resultado:
        faltan = cuenta.faltantes()
        if faltan:
            return Resultado("error", f"A la cuenta «{self.clave}» le falta: {', '.join(faltan)}.")
        sesion = Path(ctx.dir_datos) / f"sesion_{self.clave}.json"
        dialogos: list[tuple[str, str]] = []

        async def al_dialogo(dialogo) -> None:
            dialogos.append((dialogo.type, dialogo.message))
            log.info("Diálogo del portal (%s): %s", dialogo.type, dialogo.message)
            await dialogo.accept()

        async with navegador(sesion) as (contexto, pagina):
            pagina.on("dialog", al_dialogo)
            try:
                return await self._flujo(pagina, contexto, ticket, cuenta, ctx, sesion, dialogos)
            except FalloPortal as e:
                await ctx.capturas.tomar(pagina, "atorado")
                return Resultado("error", str(e))
            except Exception:
                await ctx.capturas.tomar(pagina, "error")
                raise

    # ------------------------------------------------------------------ flujo

    async def _flujo(
        self,
        pagina: Page,
        contexto: BrowserContext,
        ticket: Ticket,
        cuenta: Cuenta,
        ctx: Contexto,
        sesion: Path,
        dialogos: list[tuple[str, str]],
    ) -> Resultado:
        url = self.url_ticket(ticket, cuenta)
        await self._abrir(pagina, url)
        await ctx.capturas.tomar(pagina, "inicio")

        antes = await texto_pagina(pagina)
        usados: set[str] = set()
        sesion_iniciada = False
        for paso in range(1, 8):
            if await boton(pagina, BOTON_ENVIAR):
                break

            if await self._pide_sesion(pagina):
                if sesion_iniciada:
                    raise FalloPortal("El portal volvió a pedir usuario y contraseña después de iniciar sesión.")
                n = len(dialogos)
                await self._iniciar_sesion(pagina, cuenta)
                sesion_iniciada = True
                await ctx.capturas.tomar(pagina, "sesion")
                if await self._pide_sesion(pagina):
                    motivo = (
                        next((m for _, m in dialogos[n:] if m), None)
                        or linea_nueva(ERROR, await texto_pagina(pagina), antes)
                        or "revisa usuario y contraseña"
                    )
                    return Resultado("error", f"No pude iniciar sesión en {self.nombre}: {motivo}")
                await contexto.storage_state(path=str(sesion))
                if not await self._tiene_codigo(pagina, ticket):
                    # Al iniciar sesión el portal puede perder el código: abro otra vez el link del ticket
                    await self._abrir(pagina, url)
                    await ctx.capturas.tomar(pagina, "ticket")
                antes = await texto_pagina(pagina)
                continue

            await self._poner_codigo(pagina, ticket)
            siguiente = await self._boton_avanzar(pagina, usados)
            if siguiente is None:
                break
            n = len(dialogos)
            await siguiente.click()
            await esperar(pagina)
            await ctx.capturas.tomar(pagina, f"paso-{paso}")
            ahora = await texto_pagina(pagina)
            error = linea_nueva(ERROR, ahora, antes) or en_alertas(ERROR, dialogos[n:])
            if error:
                return Resultado("rechazado", f"El portal dice: {error}")
            antes = ahora

        enviar = await boton(pagina, BOTON_ENVIAR)
        if enviar is None:
            raise FalloPortal(
                "No llegué a la pantalla con el botón «Enviar». Revisa las capturas para ajustar el flujo."
            )

        texto = await texto_pagina(pagina)
        await ctx.capturas.tomar(pagina, "antes-de-enviar")
        problemas = []
        if not contiene_rfc(texto, cuenta.rfc):
            problemas.append(f"no veo tu RFC ({cuenta.rfc})")
        revisar_total = ctx.verificar_total and ticket.total is not None
        if revisar_total and not total_en(texto, ticket.total):
            problemas.append(f"no veo el total del ticket (${ticket.total:,.2f})")
        if problemas:
            return Resultado("rechazado", "No envié: " + " y ".join(problemas) + ".")
        if ctx.modo_prueba:
            revisado = "RFC ✓ · total ✓" if revisar_total else "RFC ✓ · total sin revisar"
            return Resultado("prueba_ok", f"Modo prueba: llegué hasta «Enviar» y no le di ({revisado}).")
        return await self._enviar(pagina, enviar, texto, dialogos, ctx)

    async def _enviar(
        self, pagina: Page, enviar: Locator, antes: str, dialogos: list[tuple[str, str]], ctx: Contexto
    ) -> Resultado:
        habia_confirmar = await boton(pagina, BOTON_CONFIRMAR) is not None
        n = len(dialogos)
        await enviar.click()
        reloj = asyncio.get_running_loop()
        limite = reloj.time() + ESPERA_RESULTADO
        confirmado = False
        resultado: Resultado | None = None
        while resultado is None and reloj.time() < limite:
            await esperar(pagina, 5_000)
            ahora = await texto_pagina(pagina)
            nuevos = dialogos[n:]
            exito = linea_nueva(EXITO, ahora, antes) or en_alertas(EXITO, nuevos)
            error = linea_nueva(ERROR, ahora, antes) or en_alertas(ERROR, nuevos)
            if exito:
                uuid = UUID.search(ahora) or UUID.search(" ".join(m for _, m in nuevos))
                resultado = Resultado("facturado", exito, uuid=uuid.group(0).upper() if uuid else None)
            elif error:
                resultado = Resultado("rechazado", f"El portal dice: {error}")
            elif not confirmado and not habia_confirmar and (confirmar := await boton(pagina, BOTON_CONFIRMAR)):
                await confirmar.click()  # ventana de «¿Desea enviar…?» dentro de la página
                confirmado = True
            else:
                await asyncio.sleep(2)
        await ctx.capturas.tomar(pagina, "resultado")
        return resultado or Resultado(
            "revisar", "Di «Enviar», pero el portal no mostró confirmación. Revisa tu correo antes de reintentar."
        )

    # ------------------------------------------------------------------ pasos

    async def _abrir(self, pagina: Page, url: str) -> None:
        await pagina.goto(url, wait_until="domcontentloaded")
        await esperar(pagina)

    async def _tiene_codigo(self, pagina: Page, ticket: Ticket) -> bool:
        return await input_con_valor(pagina, ticket.codigo) or ticket.codigo in await texto_pagina(pagina)

    async def _sesion_con_rfc(self, pagina: Page) -> tuple[Locator, Locator] | None:
        """La barra de arriba para entrar solo con el RFC, si está a la vista."""
        campo = await primero_visible(pagina.locator(CAMPO_RFC_SESION))
        if campo is None:
            return None
        aceptar = await primero_visible(pagina.locator(BOTON_RFC_SESION))
        return (campo, aceptar) if aceptar is not None else None

    async def _pide_sesion(self, pagina: Page) -> bool:
        if await self._sesion_con_rfc(pagina) is not None:
            return True
        clave = await primero_visible(pagina.locator("input[type=password]"))
        return clave is not None and await boton(pagina, BOTON_INICIAR_SESION) is not None

    async def _marcar_recordarme(self, pagina: Page) -> None:
        recordar = await primero_visible(
            pagina.get_by_label(re.compile("recordar", re.I)),
            pagina.locator("input[type=checkbox][id*='recordar' i], input[type=checkbox][name*='recordar' i]"),
        )
        if recordar is not None:
            try:
                await recordar.check()
            except Exception:  # noqa: BLE001
                log.debug("No pude marcar «Recordarme»")

    async def _iniciar_sesion(self, pagina: Page, cuenta: Cuenta) -> None:
        solo_rfc = await self._sesion_con_rfc(pagina)
        if solo_rfc is not None:
            campo, aceptar = solo_rfc
            await campo.fill(cuenta.usuario)
            await self._marcar_recordarme(pagina)
            await aceptar.click()
            await esperar(pagina)
            return
        clave = await primero_visible(pagina.locator("input[type=password]"))
        usuario = await campo_texto_antes_de(pagina, clave)
        if usuario is None:
            usuario = await primero_visible(*(pagina.locator(s) for s in CAMPOS_USUARIO))
        if clave is None or usuario is None:
            raise FalloPortal("No encontré los campos de usuario y contraseña.")
        if not cuenta.contrasena:
            raise FalloPortal("El portal pide contraseña y la cuenta no tiene una en la configuración.")
        await usuario.fill(cuenta.usuario)
        await clave.fill(cuenta.contrasena)
        await self._marcar_recordarme(pagina)
        entrar = await boton(pagina, BOTON_INICIAR_SESION)
        await entrar.click()
        await esperar(pagina)

    async def _poner_codigo(self, pagina: Page, ticket: Ticket) -> None:
        if await input_con_valor(pagina, ticket.codigo):
            return
        campo = await primero_visible(*(pagina.locator(s) for s in CAMPOS_CODIGO))
        if campo is not None and not (await campo.input_value()).strip():
            await campo.fill(ticket.codigo)

    async def _boton_avanzar(self, pagina: Page, usados: set[str]) -> Locator | None:
        for patron in BOTONES_AVANZAR:
            if patron.pattern in usados:
                continue
            encontrado = await boton(pagina, patron)
            if encontrado is not None:
                usados.add(patron.pattern)
                return encontrado
        return None
