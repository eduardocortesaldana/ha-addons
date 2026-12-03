"""Consulta del estado de un CFDI en el SAT (servicio público, sin contraseñas).

Solo manda lo mismo que trae el código QR de cualquier factura impresa: el UUID, los dos RFC, el total y
los últimos 8 caracteres del sello. Todo eso ya pasó por la validación de cfdi.py, y además se escapa
como texto XML al armar la petición.
"""
import logging
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal
from xml.sax.saxutils import escape

import requests
from defusedxml import ElementTree as DET
from defusedxml.common import DefusedXmlException

log = logging.getLogger("facturas")

URL = "https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc"
ACCION = "http://tempuri.org/IConsultaCFDIService/Consulta"
VERIFICADOR = "https://verificacfdi.facturaelectronica.sat.gob.mx/default.aspx"


@dataclass
class EstadoSat:
    resultado: str              # "vigente", "cancelado", "no_encontrado" o "error"
    estado: str = ""            # lo que dijo el SAT: «Vigente», «Cancelado», «No Encontrado»
    cancelable: str = ""
    estatus_cancelacion: str = ""
    efos: bool = False          # el emisor está en la lista del SAT de operaciones simuladas (69-B)
    detalle: str = ""

    @property
    def confirmado(self):
        return self.resultado in ("vigente", "cancelado")

    def texto(self):
        return {"vigente": "vigente", "cancelado": "cancelada", "no_encontrado": "no la encuentra",
                "error": "no respondió"}.get(self.resultado, self.resultado)


def total_qr(total):
    """El total como lo pide la expresión del QR: hasta 6 decimales, sin ceros de más, al menos uno."""
    t = f"{Decimal(total):.6f}".rstrip("0")
    return t + "0" if t.endswith(".") else t


def _rfc_qr(rfc):
    return rfc.replace("&", "&amp;")   # un RFC con «&» va escapado dentro de la expresión


def expresion(f):
    return (f"{VERIFICADOR}?id={f.uuid}&re={_rfc_qr(f.emisor_rfc)}&rr={_rfc_qr(f.receptor_rfc)}"
            f"&tt={total_qr(f.total)}&fe={f.sello8}")


def expresion_vieja(f):
    """El formato de los CFDI 3.2, que el servicio también acepta."""
    return f"?re={_rfc_qr(f.emisor_rfc)}&rr={_rfc_qr(f.receptor_rfc)}&tt={Decimal(f.total):017.6f}&id={f.uuid}"


def _sobre(expr):
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:tem="http://tempuri.org/"><soapenv:Header/><soapenv:Body><tem:Consulta>'
            f"<tem:expresionImpresa>{escape(expr)}</tem:expresionImpresa>"
            "</tem:Consulta></soapenv:Body></soapenv:Envelope>").encode("utf-8")


def leer_respuesta(contenido):
    """EstadoSat a partir de la respuesta SOAP del SAT."""
    try:
        raiz = DET.fromstring(contenido, forbid_dtd=True)
    except (DefusedXmlException, ET.ParseError) as e:
        return EstadoSat("error", detalle=f"respuesta ilegible ({type(e).__name__})")
    campos = {}
    for el in raiz.iter():
        nombre = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
        if nombre in ("CodigoEstatus", "EsCancelable", "Estado", "EstatusCancelacion", "ValidacionEFOS"):
            campos[nombre] = " ".join((el.text or "").split())[:200]
    codigo = campos.get("CodigoEstatus", "")
    estado = campos.get("Estado", "")
    efos_codigo = campos.get("ValidacionEFOS", "")
    comun = {"estado": estado, "cancelable": campos.get("EsCancelable", ""),
             "estatus_cancelacion": campos.get("EstatusCancelacion", ""),
             "efos": bool(efos_codigo) and efos_codigo not in ("200", "201"), "detalle": codigo}
    if codigo.startswith("S"):
        if estado.lower().startswith("vigente"):
            return EstadoSat("vigente", **comun)
        if estado.lower().startswith("cancelado"):
            return EstadoSat("cancelado", **comun)
        return EstadoSat("error", **comun)
    if codigo.startswith("N - 602") or estado.lower().startswith("no encontrado"):
        return EstadoSat("no_encontrado", **comun)
    return EstadoSat("error", **comun)


class ConsultaSat:
    def __init__(self, sesion=None, url=URL, timeout=30, pausa=0.3):
        self.s = sesion or requests.Session()
        self.url = url
        self.timeout = timeout
        self.pausa = pausa       # entre consultas seguidas, por cortesía con el servicio del SAT
        self._ultima = 0.0

    def _pedir(self, expr):
        espera = self._ultima + self.pausa - time.monotonic()
        if espera > 0:
            time.sleep(espera)
        self._ultima = time.monotonic()
        try:
            r = self.s.post(self.url, data=_sobre(expr), timeout=self.timeout,
                            headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{ACCION}"',
                                     "User-Agent": "facturas"})
        except requests.RequestException as e:
            return EstadoSat("error", detalle=f"sin conexión con el SAT ({type(e).__name__})")
        if r.status_code != 200:
            return EstadoSat("error", detalle=f"el SAT respondió {r.status_code}")
        return leer_respuesta(r.content)

    def consultar(self, f):
        r = self._pedir(expresion(f))
        if r.resultado == "error" and r.detalle.startswith("N - 601"):   # expresión no aceptada: formato viejo
            r = self._pedir(expresion_vieja(f))
        return r
