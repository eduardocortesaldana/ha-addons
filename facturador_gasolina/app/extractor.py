"""Saca el código de facturación de una foto, un link o un texto.

Orden con una foto: primero QR / código de barras (gratis, sin internet); si hay API key de
Anthropic, además lee el ticket con visión para sacar el total y la fecha (sirven para revisar
antes de dar Enviar) y como respaldo cuando el QR no se deja leer (ticket arrugado o borroso).
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageOps

from .modelos import Ticket
from .textos import a_numero

log = logging.getLogger(__name__)

RE_URL = re.compile(r"https?://\S+", re.I)
RE_CODIGO = re.compile(r"^[A-Za-z0-9-]{6,40}$")
PARAMS_CODIGO = ("CODEBAR", "CODIGO", "TICKET", "FOLIO")


# ---------------------------------------------------------------- links y texto

def desde_url(url: str) -> Ticket | None:
    """Link de facturación → ticket (en GAL: ?CODEBAR=<código>&SIIC=<estación>)."""
    url = re.sub(r"\s+", "", url or "")
    try:
        consulta = urlsplit(url).query
    except ValueError:
        return None
    params = {k.upper(): v[0].strip() for k, v in parse_qs(consulta).items() if v and v[0].strip()}
    codigo = next((params[p] for p in PARAMS_CODIGO if p in params), None)
    if not codigo or not RE_CODIGO.match(codigo):
        return None
    return Ticket(codigo=codigo, siic=params.get("SIIC"), url=url)


def desde_texto(texto: str) -> Ticket | None:
    """Link pegado, o el código escrito a mano (opcionalmente seguido del SIIC)."""
    texto = (texto or "").strip()
    for url in RE_URL.findall(texto):
        ticket = desde_url(url.rstrip(").,;>"))
        if ticket:
            ticket.origen = "link"
            return ticket
    numeros = re.findall(r"\d{8,20}", texto)
    if not numeros:
        # «1234 5678 90123»: junta dígitos separados por espacios o guiones
        numeros = re.findall(r"\d{8,20}", re.sub(r"(?<=\d)[ -](?=\d)", "", texto))
    if not numeros:
        return None
    siic = next((n for n in numeros if len(n) == 10 and n.startswith("000")), None)
    resto = [n for n in numeros if n != siic]
    if not resto:
        resto, siic = numeros, None
    return Ticket(codigo=max(resto, key=len), siic=siic, origen="texto")


# ---------------------------------------------------------------- QR y código de barras

def _variantes(datos: bytes):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("L")
    yield img
    lado = max(img.size)
    if lado > 1800:
        factor = 1600 / lado
        yield img.resize((round(img.width * factor), round(img.height * factor)), Image.LANCZOS)
    else:
        yield img.resize((img.width * 2, img.height * 2), Image.LANCZOS)


def leer_codigos(datos: bytes) -> list[str]:
    """Textos de los QR y códigos de barras que se logran leer en la foto."""
    import zxingcpp

    textos: list[str] = []
    for variante in _variantes(datos):
        for binarizador in (zxingcpp.Binarizer.LocalAverage, zxingcpp.Binarizer.GlobalHistogram):
            try:
                for r in zxingcpp.read_barcodes(variante, binarizer=binarizador):
                    if r.text and r.text not in textos:
                        textos.append(r.text)
            except Exception as e:  # noqa: BLE001
                log.debug("zxing falló: %s", e)
        if textos:
            break
    return textos


def _ticket_de_codigos(textos: list[str]) -> Ticket | None:
    for texto in textos:
        if RE_URL.match(texto.strip()):
            ticket = desde_url(texto)
            if ticket:
                ticket.origen = "QR"
                return ticket
    for texto in textos:
        if re.fullmatch(r"\d{8,20}", texto.strip()):
            return Ticket(codigo=texto.strip(), origen="código de barras")
    return None


# ---------------------------------------------------------------- visión (Claude)

PROMPT_VISION = """Esta es la foto de un ticket de gasolinera en México. Extrae los datos para facturarlo.

- url_facturacion: el link de facturación impreso, completo y tal cual (júntalo si está partido en varias líneas), o "".
- codigo_facturacion: el código para facturar (por ejemplo el que dice "CODIGO FACTURACION"), o "".
- siic: el número SIIC de la estación si aparece, con sus ceros a la izquierda, o "".
- total: el total pagado, solo el número con punto decimal (por ejemplo "915.60"), o "".
- fecha: la fecha de la carga en formato AAAA-MM-DD, o "". En México las fechas van día/mes/año.
- estacion: la razón social de la estación, o "".

No adivines: si algo no se lee con claridad, deja "".
"""
CAMPOS_VISION = ("url_facturacion", "codigo_facturacion", "siic", "total", "fecha", "estacion")
ESQUEMA_VISION = {
    "type": "object",
    "properties": {campo: {"type": "string"} for campo in CAMPOS_VISION},
    "required": list(CAMPOS_VISION),
    "additionalProperties": False,
}
LADO_MAX = 2576  # lado largo máximo que los modelos actuales leen sin reducir


def _imagen_para_vision(datos: bytes) -> str:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGB")
    img.thumbnail((LADO_MAX, LADO_MAX))
    salida = io.BytesIO()
    img.save(salida, "JPEG", quality=90)
    return base64.standard_b64encode(salida.getvalue()).decode()


async def leer_con_vision(datos: bytes, api_key: str, modelo: str) -> dict:
    import anthropic

    async with anthropic.AsyncAnthropic(api_key=api_key) as cliente:
        respuesta = await cliente.messages.create(
            model=modelo,
            max_tokens=2048,
            output_config={"format": {"type": "json_schema", "schema": ESQUEMA_VISION}},
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": "image/jpeg", "data": _imagen_para_vision(datos)}},
                    {"type": "text", "text": PROMPT_VISION},
                ],
            }],
        )
    texto = next((b.text for b in respuesta.content if b.type == "text"), "")
    return json.loads(texto)


def ticket_de_vision(lectura: dict) -> tuple[Ticket | None, list[str]]:
    notas: list[str] = []
    codigo = re.sub(r"\s+", "", lectura.get("codigo_facturacion") or "")
    ticket = desde_url(lectura.get("url_facturacion") or "")
    if ticket and codigo and codigo != ticket.codigo:
        notas.append(f"Ojo: el link impreso dice {ticket.codigo} y el código impreso {codigo}; usé el código.")
        ticket.codigo = codigo
    if ticket is None and codigo and RE_CODIGO.match(codigo):
        ticket = Ticket(codigo=codigo)
    if ticket is None:
        return None, notas
    ticket.siic = ticket.siic or re.sub(r"\D", "", lectura.get("siic") or "") or None
    ticket.total = a_numero(lectura.get("total"))
    ticket.fecha = (lectura.get("fecha") or "").strip() or None
    ticket.estacion = (lectura.get("estacion") or "").strip() or None
    ticket.origen = "visión"
    return ticket, notas


# ---------------------------------------------------------------- foto completa

async def desde_imagen(datos: bytes, api_key: str | None, modelo: str) -> tuple[Ticket | None, list[str]]:
    notas: list[str] = []
    try:
        ticket = _ticket_de_codigos(await asyncio.to_thread(leer_codigos, datos))
    except Exception as e:  # noqa: BLE001  (p. ej. HEIC del iPhone mandado como archivo)
        log.warning("No pude abrir la imagen: %s", e)
        return None, ["No pude abrir la imagen; mándala como foto (no como archivo HEIC)."]
    if not api_key:
        return ticket, notas
    try:
        lectura = await leer_con_vision(datos, api_key, modelo)
    except Exception as e:  # noqa: BLE001
        log.warning("La lectura con visión falló: %s", e)
        notas.append("No pude leer el ticket con visión; revisa la API key de Anthropic.")
        return ticket, notas
    de_vision, notas_vision = ticket_de_vision(lectura)
    if ticket is None:
        return de_vision, notas + notas_vision
    if de_vision is not None:
        if de_vision.codigo != ticket.codigo:
            notas.append(
                f"Ojo: el {ticket.origen} dice {ticket.codigo} y el texto impreso {de_vision.codigo}; "
                f"usé el del {ticket.origen}."
            )
        ticket.siic = ticket.siic or de_vision.siic
        ticket.total = de_vision.total
        ticket.fecha = de_vision.fecha
        ticket.estacion = de_vision.estacion
        ticket.url = ticket.url or de_vision.url
    return ticket, notas
