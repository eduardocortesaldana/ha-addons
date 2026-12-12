"""Grupo GAL: autofacturación en br.gasolinamexico.mx (sistema Brentec, «CAPUCHINO»).

Flujo del portal real (visto en las capturas del 12 dic 2026, versión 1.2.0.45):
1. Abrir el link del ticket (…DEFAULTAPP.ASPX?CODEBAR=<código>&SIIC=<estación>).
2. Iniciar sesión solo con el RFC, en la barra de arriba: «ESCRIBE TU RFC» + «Recordarme» → «ACEPTAR».
3. El portal abre FacturacionV40.aspx con tus datos (RFC, correo) y el ticket ya en «Datos a facturar»
   (tabla dgvNotasV33) con su TOTAL IMPORTE. Si no viniera, se escribe el código y «Calcular».
4. Se revisa que en la lista esté solo este ticket, que se vean tu RFC y que el TOTAL IMPORTE sea el del
   ticket. En modo prueba se detiene aquí, antes de «Facturar».
5. «Facturar» abre la ventana «Para finalizar complete el siguiente formulario» (régimen, correos con
   «Enviar Facturas» marcado). Su «Aceptar» (btnFacturarFinProceso) timbra la factura y la manda al
   correo. Solo se da ese «Aceptar», nunca otro.

Si el portal cambia, las capturas (PNG + HTML) de cada paso quedan en la carpeta del add-on; ajusta las
constantes de abajo. Se conservan los caminos genéricos (usuario + contraseña, «Enviar») para portales
parecidos y para las pruebas con el portal simulado.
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
from ..textos import a_numero, contiene_rfc, en_alertas, linea_nueva, total_en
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
# GAL entra solo con el RFC, en la barra de arriba: «ESCRIBE TU RFC» + «ACEPTAR» + «Recordarme».
# Las cajas de contraseña del HTML están dentro de ventanas ocultas (registro e inicio con usuario).
CAMPO_RFC_SESION = "input#txt1USer, input.txt1USer, input[placeholder*='escribe tu rfc' i]"
BOTON_RFC_SESION = "input[name=btnIniciaSesion2], input[type=submit][id^=btnIniciaSesion]"
# El botón que lleva a timbrar: «Facturar» en GAL, «Enviar» en portales parecidos
BOTON_ENVIAR = _exacto("enviar", r"enviar\s+factura", "facturar")
BOTON_CONFIRMAR = _exacto("aceptar", "s[ií]", "confirmar", "ok")
# GAL: después de «Facturar», el «Aceptar» de «Para finalizar complete el siguiente formulario»
BOTON_FIN_PROCESO = "#ContentPlaceHolder1_btnFacturarFinProceso, #ContentPlaceHolder1_btnEjecutabotonEnvio"
CASILLA_ENVIAR_CORREO = "#ContentPlaceHolder1_chkEnviar"
# GAL: ventana «Enviar Facturas» por si sale después de timbrar
BOTON_ENVIAR_CORREO = "#ContentPlaceHolder1_btnEnviarFacturasModal"
TABLA_NOTAS = "#ContentPlaceHolder1_dgvNotasV33"
# Para pasar del código del ticket a la pantalla con «Facturar»/«Enviar», en orden de preferencia
BOTONES_AVANZAR = [
    _exacto(p) for p in ("calcular", "iniciar", "siguiente", "agregar", "buscar", "validar", "continuar")
]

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
CAMPOS_CODIGO = ["#ContentPlaceHolder1_txtnota_facturacion_codigo"] + [
    f"input[{atributo}*='{palabra}' i]{_EDITABLE}{_NO_ES_CODIGO}"
    for palabra in ("codebar", "barras", "digo", "ticket", "folio")
    for atributo in ("id", "name", "placeholder")
]

_VERBOS = r"(?:generad|gener[oó]|timbrad|timbr[oó]|enviad|envi[oó]|emitid|emiti[oó]|cread|cre[oó])"
EXITO = re.compile(
    r"factura\w*\s+(?:\w+\s+){0,3}?" + _VERBOS
    + r"|" + _VERBOS + r"\w*\s+(?:correctamente|con\s+[eé]xito|exitosamente)"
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
RE_TOTAL_IMPORTE = re.compile(r"total\s+importe\s*:?\s*\$?\s*([\d,]+(?:\.\d+)?)", re.I)
RE_CORREO = re.compile(r"correo\s*:?\s*([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", re.I)
ESPERA_RESULTADO = 90     # segundos después del último clic que timbra
ESPERA_VENTANA_FINAL = 30  # segundos para que salga la ventana «Para finalizar…» después de «Facturar»

# NotaID de cada renglón de la lista para facturar (primera celda con 8 dígitos o más)
JS_NOTAS = """(sel) => {
  const t = document.querySelector(sel);
  if (!t || t.offsetParent === null) return null;
  return [...t.querySelectorAll("tr")]
    .filter((tr) => tr.querySelector("td"))
    .map((tr) => {
      for (const td of tr.querySelectorAll("td")) {
        const m = (td.innerText || "").match(/\\d{8,}/);
        if (m) return m[0];
      }
      return "";
    })
    .filter(Boolean);
}"""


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
            if await self._listo_para_facturar(pagina, ticket):
                break

            if await self._pide_sesion(pagina):
                if sesion_iniciada:
                    raise FalloPortal("El portal volvió a pedir iniciar sesión después de hacerlo.")
                n = len(dialogos)
                await self._iniciar_sesion(pagina, cuenta)
                sesion_iniciada = True
                await ctx.capturas.tomar(pagina, "sesion")
                if await self._pide_sesion(pagina):
                    motivo = (
                        next((m for _, m in dialogos[n:] if m), None)
                        or linea_nueva(ERROR, await texto_pagina(pagina), antes)
                        or "revisa el usuario (en GAL, tu RFC)"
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
                "No llegué a la pantalla con el botón para facturar («Facturar» o «Enviar»). "
                "Revisa las capturas para ajustar el flujo."
            )
        nombre_boton = await self._texto_de(enviar) or "Enviar"

        texto = await texto_pagina(pagina)
        await ctx.capturas.tomar(pagina, "antes-de-enviar")
        problemas = []
        notas = await self._notas_en_lista(pagina)
        if notas is not None:
            otros = [n for n in notas if n != ticket.codigo]
            if otros:
                problemas.append(
                    f"en la lista para facturar hay otros tickets ({', '.join(otros)}) y saldrían en la misma factura"
                )
        if await self._es_pantalla_gal(pagina) and (notas is None or ticket.codigo not in notas):
            problemas.append("no veo el ticket en la lista para facturar")
        if not contiene_rfc(texto, cuenta.rfc):
            problemas.append(f"no veo tu RFC ({cuenta.rfc})")
        importe = self._total_importe(texto)
        revisar_total = ctx.verificar_total and ticket.total is not None
        if revisar_total:
            if importe is not None:
                if abs(importe - ticket.total) >= 0.005:
                    problemas.append(
                        f"el portal va a facturar ${importe:,.2f} y el ticket dice ${ticket.total:,.2f}"
                    )
            elif not total_en(texto, ticket.total):
                problemas.append(f"no veo el total del ticket (${ticket.total:,.2f})")
        if problemas:
            return Resultado("rechazado", "No envié: " + " y ".join(problemas) + ".")

        if ctx.modo_prueba:
            detalle = [f"RFC {cuenta.rfc} ✓"]
            if importe is not None:
                detalle.append(f"total ${importe:,.2f}" + (" ✓" if revisar_total else " (sin comparar con el ticket)"))
            else:
                detalle.append("total ✓" if revisar_total else "total sin revisar")
            correo = RE_CORREO.search(texto)
            if correo:
                detalle.append(f"la factura iría a {correo.group(1)}")
            return Resultado(
                "prueba_ok",
                f"Modo prueba: llegué hasta «{nombre_boton}» y no le di. En el portal: " + " · ".join(detalle) + ".",
            )
        return await self._enviar(pagina, enviar, nombre_boton, texto, dialogos, ctx)

    async def _enviar(
        self,
        pagina: Page,
        enviar: Locator,
        nombre_boton: str,
        antes: str,
        dialogos: list[tuple[str, str]],
        ctx: Contexto,
    ) -> Resultado:
        es_facturar = nombre_boton.strip().lower() == "facturar"
        habia_confirmar = await boton(pagina, BOTON_CONFIRMAR) is not None
        n = len(dialogos)
        await enviar.click()
        await esperar(pagina)
        if not es_facturar and await primero_visible(pagina.locator(BOTON_FIN_PROCESO)) is None:
            # Portal genérico: «Enviar» y, si sale, una confirmación dentro de la página
            return await self._esperar_resultado(
                pagina, antes, dialogos, n, ctx, f"«{nombre_boton}»", confirmar=not habia_confirmar
            )

        # GAL: «Facturar» abre «Para finalizar complete el siguiente formulario»; su «Aceptar» timbra
        estado, valor = await self._esperar_ventana_final(pagina, antes, dialogos, n)
        if estado == "error":
            await ctx.capturas.tomar(pagina, "facturar-rechazado")
            return Resultado("rechazado", f"El portal dice: {valor}")
        if estado != "ventana":
            await ctx.capturas.tomar(pagina, "sin-ventana-final")
            return Resultado(
                "revisar",
                "Di «Facturar», pero no salió la ventana para terminar y no di «Aceptar». "
                "Revisa las capturas y tu correo antes de reintentar.",
            )
        await self._marcar_envio_por_correo(pagina)
        await ctx.capturas.tomar(pagina, "ventana-final")
        antes = await texto_pagina(pagina)
        n = len(dialogos)
        await valor.click()
        return await self._esperar_resultado(
            pagina, antes, dialogos, n, ctx, "«Facturar» y «Aceptar»", confirmar=False, enviar_correo=True
        )

    async def _esperar_ventana_final(
        self, pagina: Page, antes: str, dialogos: list[tuple[str, str]], n: int
    ) -> tuple[str, object]:
        """Después de «Facturar»: ("ventana", botón Aceptar) · ("error", texto) · ("nada", None).

        Aquí nada cuenta como éxito: la ventana trae textos como «06 Factura generada por los traslados
        previos» (opciones de «Tipo de Relacion») y todavía no se ha timbrado nada.
        """
        reloj = asyncio.get_running_loop()
        limite = reloj.time() + ESPERA_VENTANA_FINAL
        while reloj.time() < limite:
            fin = await primero_visible(pagina.locator(BOTON_FIN_PROCESO))
            if fin is not None:
                return "ventana", fin
            ahora = await texto_pagina(pagina)
            error = linea_nueva(ERROR, ahora, antes) or en_alertas(ERROR, dialogos[n:])
            if error:
                return "error", error
            await asyncio.sleep(1)
        return "nada", None

    async def _esperar_resultado(
        self,
        pagina: Page,
        antes: str,
        dialogos: list[tuple[str, str]],
        n: int,
        ctx: Contexto,
        dije: str,
        *,
        confirmar: bool,
        enviar_correo: bool = False,
    ) -> Resultado:
        reloj = asyncio.get_running_loop()
        limite = reloj.time() + ESPERA_RESULTADO
        confirmado = not confirmar
        correo_enviado = not enviar_correo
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
            elif not correo_enviado and (mandar := await primero_visible(pagina.locator(BOTON_ENVIAR_CORREO))):
                await mandar.click()  # GAL: ventana «Enviar Facturas» después de timbrar
                correo_enviado = True
            elif not confirmado and (aceptar := await boton(pagina, BOTON_CONFIRMAR)):
                await aceptar.click()  # ventana de «¿Desea enviar…?» dentro de la página
                confirmado = True
            else:
                await asyncio.sleep(2)
        await ctx.capturas.tomar(pagina, "resultado")
        return resultado or Resultado(
            "revisar", f"Di {dije}, pero el portal no mostró confirmación. Revisa tu correo antes de reintentar."
        )

    # ------------------------------------------------------------------ pasos

    async def _abrir(self, pagina: Page, url: str) -> None:
        await pagina.goto(url, wait_until="domcontentloaded")
        await esperar(pagina)

    async def _tiene_codigo(self, pagina: Page, ticket: Ticket) -> bool:
        return await input_con_valor(pagina, ticket.codigo) or ticket.codigo in await texto_pagina(pagina)

    async def _texto_de(self, elemento: Locator) -> str:
        try:
            texto = (await elemento.inner_text()).strip()
            return texto or (await elemento.get_attribute("value") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    async def _es_pantalla_gal(self, pagina: Page) -> bool:
        """¿Es la pantalla de facturación de GAL (FacturacionV40) con su lista «Datos a facturar»?"""
        try:
            return "facturacionv40" in pagina.url.lower() or await pagina.locator(TABLA_NOTAS).count() > 0
        except Exception:  # noqa: BLE001
            return False

    async def _listo_para_facturar(self, pagina: Page, ticket: Ticket) -> bool:
        """Se ve el botón para facturar y, en GAL, el ticket ya está en la lista."""
        if await boton(pagina, BOTON_ENVIAR) is None:
            return False
        if not await self._es_pantalla_gal(pagina):
            return True
        notas = await self._notas_en_lista(pagina)
        return notas is not None and ticket.codigo in notas

    async def _notas_en_lista(self, pagina: Page) -> list[str] | None:
        """NotaID de la lista «Datos a facturar» (None si la página no tiene esa tabla)."""
        try:
            return await pagina.evaluate(JS_NOTAS, TABLA_NOTAS)
        except Exception:  # noqa: BLE001
            return None

    def _total_importe(self, texto: str) -> float | None:
        m = RE_TOTAL_IMPORTE.search(texto or "")
        return a_numero(m.group(1)) if m else None

    async def _marcar_envio_por_correo(self, pagina: Page) -> None:
        casilla = await primero_visible(pagina.locator(CASILLA_ENVIAR_CORREO))
        if casilla is None:
            return
        try:
            if not await casilla.is_checked():
                await casilla.check()
        except Exception:  # noqa: BLE001
            log.debug("No pude marcar «Enviar Facturas»")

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
