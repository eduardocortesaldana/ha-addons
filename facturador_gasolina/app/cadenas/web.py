"""Ayudas de Playwright que comparten los módulos de cada cadena."""
from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PWTimeout
from playwright.async_api import async_playwright

# Texto visible + valores de los campos visibles (RFC y totales suelen venir en campos).
# Sin las opciones de las listas desplegables: innerText las incluye todas, y en GAL una dice
# «06 Factura generada por los traslados previos» (se confundiría con un mensaje de éxito).
# De cada lista visible solo cuenta la opción elegida.
JS_TEXTO = """() => {
  const opciones = new Set([...document.querySelectorAll("select option")].map((o) => (o.text || "").trim()));
  const cuerpo = (document.body ? document.body.innerText : "").split("\\n").filter((l) => !opciones.has(l.trim()));
  const partes = [cuerpo.join("\\n")];
  for (const el of document.querySelectorAll("input, textarea, select")) {
    if (el.offsetParent === null) continue;
    if (el.tagName === "SELECT") {
      const opcion = el.options[el.selectedIndex];
      if (opcion) partes.push(opcion.text);
      continue;
    }
    const tipo = (el.getAttribute("type") || "text").toLowerCase();
    if (["hidden", "password", "checkbox", "radio", "submit", "button", "image", "file"].includes(tipo)) continue;
    if (el.value) partes.push(el.value);
  }
  return partes.join("\\n");
}"""

JS_INPUT_CON_VALOR = """(valor) => [...document.querySelectorAll("input")].some(
  (el) => el.offsetParent !== null && (el.value || "").trim() === valor)"""

JS_TEXTO_ANTES_DE = """(ref) => {
  let indice = -1;
  document.querySelectorAll("input").forEach((el, i) => {
    const tipo = (el.getAttribute("type") || "text").toLowerCase();
    if (!["text", "email", "tel"].includes(tipo) || el.offsetParent === null) return;
    if (el.readOnly || el.disabled) return;
    if (ref.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_PRECEDING) indice = i;
  });
  return indice;
}"""


@asynccontextmanager
async def navegador(sesion: Path | None = None):
    """Chromium sin pantalla; reusa las cookies de la última sesión si existen."""
    async with async_playwright() as p:
        opciones = {"headless": True, "args": ["--disable-dev-shm-usage"]}
        ejecutable = os.environ.get("FACTURADOR_CHROMIUM")  # solo para pruebas fuera del add-on
        if ejecutable:
            opciones["executable_path"] = ejecutable
        browser = await p.chromium.launch(**opciones)
        try:
            ajustes = {
                "locale": "es-MX",
                "timezone_id": "America/Mexico_City",
                "viewport": {"width": 1280, "height": 900},
            }
            if sesion is not None and Path(sesion).exists():
                ajustes["storage_state"] = str(sesion)
            contexto = await browser.new_context(**ajustes)
            pagina = await contexto.new_page()
            pagina.set_default_timeout(20_000)
            pagina.set_default_navigation_timeout(45_000)
            yield contexto, pagina
        finally:
            await browser.close()


async def esperar(pagina: Page, ms: int = 15_000) -> None:
    """Espera a que termine de cargar, incluidas las peticiones AJAX del portal."""
    try:
        await pagina.wait_for_load_state("networkidle", timeout=ms)
    except PWTimeout:
        pass


async def primero_visible(*localizadores: Locator) -> Locator | None:
    for localizador in localizadores:
        try:
            total = await localizador.count()
        except Exception:  # noqa: BLE001
            continue
        for i in range(min(total, 30)):
            elemento = localizador.nth(i)
            try:
                if await elemento.is_visible():
                    return elemento
            except Exception:  # noqa: BLE001
                continue
    return None


async def boton(pagina: Page, patron: re.Pattern) -> Locator | None:
    """Botón o link visible cuyo texto coincide con el patrón."""
    return await primero_visible(
        pagina.get_by_role("button", name=patron),
        pagina.get_by_role("link", name=patron),
        pagina.get_by_text(patron),
    )


async def texto_pagina(pagina: Page) -> str:
    try:
        return await pagina.evaluate(JS_TEXTO)
    except Exception:  # noqa: BLE001
        return ""


async def input_con_valor(pagina: Page, valor: str) -> bool:
    try:
        return bool(await pagina.evaluate(JS_INPUT_CON_VALOR, valor))
    except Exception:  # noqa: BLE001
        return False


async def campo_texto_antes_de(pagina: Page, referencia: Locator | None) -> Locator | None:
    """El campo de texto visible más cercano antes de `referencia` (el usuario antes de la contraseña)."""
    if referencia is None:
        return None
    manija = await referencia.element_handle()
    indice = await pagina.evaluate(JS_TEXTO_ANTES_DE, manija)
    return pagina.locator("input").nth(indice) if indice >= 0 else None
