"""Textos que vienen de afuera (el XML o el correo) convertidos en algo seguro para nombres de archivo,
avisos de Telegram y el registro. Nada de lo que trae un correo se usa tal cual como ruta o como liga."""
import re
import unicodedata

# Terminaciones de razón social que se quitan del nombre corto («GAS MEXICO SA DE CV» -> «Gas Mexico»)
_SUFIJOS = {"SA", "DE", "CV", "SAPI", "SAB", "SAS", "S", "RL", "SRL", "SC", "AC", "SPR", "RI", "SOFOM", "ENR",
            "ER", "IAP", "SCP", "SOCIEDAD", "ANONIMA", "CAPITAL", "VARIABLE", "SAPIB"}
_MINUSCULAS = {"de", "del", "la", "las", "los", "el", "y", "e", "en"}
TIPOS_CORTOS = {"E": "NC", "P": "Pago", "N": "Nómina", "T": "Traslado"}   # el de ingreso (I) no lleva marca


def solo_letras(texto, largo=60):
    """Letras (con acentos y ñ), números y espacios; lo demás se vuelve espacio. Así no queda ninguna
    diagonal, punto, dos puntos ni signo que forme una ruta, una liga o una fórmula."""
    t = unicodedata.normalize("NFKC", str(texto or ""))
    t = "".join(c if c.isalnum() or c == " " else " " for c in t)
    t = re.sub(r"\s+", " ", t).strip()
    return _recortar(t, largo)


def _recortar(t, largo):
    if len(t) <= largo:
        return t
    corte = t[:largo]
    if " " in corte[largo // 2:]:
        corte = corte[:corte.rfind(" ")]
    return corte.rstrip()


def _titulo(t):
    palabras = t.lower().split()
    return " ".join(p if i and p in _MINUSCULAS else p[:1].upper() + p[1:] for i, p in enumerate(palabras))


def nombre_corto(nombre, rfc="", largo=40):
    """Nombre legible de un emisor o cliente para el nombre del archivo y los avisos."""
    # «S.A. DE C.V.» -> «SA DE CV»: sin los puntos, las abreviaturas quedan como una palabra
    palabras = solo_letras(str(nombre or "").replace(".", ""), 300).split()
    while len(palabras) > 1 and palabras[-1].upper() in _SUFIJOS:
        palabras.pop()
    t = " ".join(palabras)
    if t.isupper():
        t = _titulo(t)
    t = _recortar(t, largo)
    return t or solo_letras(rfc, 20) or "Sin nombre"


def desarmar(texto, largo=80):
    """Para mostrar un remitente o un nombre de archivo sin que Telegram lo vuelva liga:
    «alguien@sitio.com» -> «alguien@sitio[.]com», «factura.exe» -> «factura[.]exe»."""
    t = unicodedata.normalize("NFKC", str(texto or ""))
    t = "".join(c for c in t if c.isprintable())
    t = t.replace("://", " ").replace("/", " ").replace("\\", " ").replace(".", "[.]")
    t = re.sub(r"\s+", " ", t).strip()
    return _recortar(t, largo)


def importe(valor):
    """«1,234.56» para los avisos."""
    return f"{valor:,.2f}"


def base_archivo(f, lado):
    """«2026-11-15 Gas Mexico 1234.56 (3f2a9c1b)»: fecha, emisor (o cliente, en las emitidas), total y el
    principio del UUID para que no choquen. Solo lleva letras, números, espacios, guiones y paréntesis."""
    otro_nombre, otro_rfc = ((f.emisor_nombre, f.emisor_rfc) if lado == "recibida"
                             else (f.receptor_nombre, f.receptor_rfc))
    partes = [f.fecha.strftime("%Y-%m-%d"), nombre_corto(otro_nombre, otro_rfc)]
    marca = TIPOS_CORTOS.get(f.tipo)
    if marca:
        partes.append(marca)
    monto = f.monto_pagos if f.tipo == "P" else f.total
    partes.append(f"{monto:.2f}")
    if f.moneda not in ("MXN", "XXX", ""):
        partes.append(solo_letras(f.moneda, 3))
    partes.append(f"({f.uuid[:8].lower()})")
    return " ".join(partes)
