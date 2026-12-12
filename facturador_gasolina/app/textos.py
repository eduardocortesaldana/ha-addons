"""Comparaciones de texto que no dependen del navegador."""
from __future__ import annotations

import re

RE_NUMERO = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


def solo_alfanumerico(texto: str) -> str:
    return re.sub(r"[^0-9A-ZÑ&]", "", (texto or "").upper())


def contiene_rfc(texto: str, rfc: str) -> bool:
    """¿Aparece el RFC en la página? Ignora espacios y guiones."""
    rfc = solo_alfanumerico(rfc)
    return bool(rfc) and rfc in solo_alfanumerico(texto)


def a_numero(valor) -> float | None:
    """'$915.60', '915.6', '1,234.50' o '915,60' → float."""
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    s = re.sub(r"[^\d.,]", "", str(valor))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        entero, _, decimales = s.rpartition(",")
        s = f"{entero.replace(',', '')}.{decimales}" if len(decimales) == 2 else s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def total_en(texto: str, total: float) -> bool:
    """¿Aparece el importe en el texto? Acepta 915.60, 915.6, 1,234.50…"""
    for m in RE_NUMERO.finditer(texto or ""):
        if abs(float(m.group().replace(",", "")) - total) < 0.005:
            return True
    return False


def linea_nueva(patron: re.Pattern, ahora: str, antes: str) -> str | None:
    """Primera línea de `ahora` que coincide con el patrón y no estaba en `antes`."""
    vistas = {linea.strip() for linea in (antes or "").splitlines()}
    for linea in (ahora or "").splitlines():
        linea = linea.strip()
        if linea and linea not in vistas and patron.search(linea):
            return linea[:300]
    return None


def en_alertas(patron: re.Pattern, dialogos: list[tuple[str, str]]) -> str | None:
    """Mensaje de alerta (alert) del portal que coincide con el patrón.

    Los diálogos de confirmación («¿Desea enviar…?») no cuentan como resultado.
    """
    for tipo, mensaje in dialogos:
        if tipo == "alert" and mensaje and patron.search(mensaje):
            return mensaje.strip()[:300]
    return None
