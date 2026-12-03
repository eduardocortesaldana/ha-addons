"""Lectura de un CFDI (factura electrónica del SAT) a partir de su XML.

El XML viene de afuera (un correo o una descarga), así que:
- se rechaza si pesa más de MAX_XML;
- se lee con defusedxml: sin DTD, sin entidades y sin referencias externas;
- se rechaza si trae instrucciones de procesamiento (por ejemplo una hoja de estilo que un navegador
  bajaría de internet al abrirlo): un CFDI de verdad no las trae;
- cada dato se valida con su formato (UUID, RFC, importes, fecha) antes de usarse.
"""
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree as DET
from defusedxml.common import DefusedXmlException

MAX_XML = 5 * 1024 * 1024

NS_CFDI = {"http://www.sat.gob.mx/cfd/4": "4.0", "http://www.sat.gob.mx/cfd/3": "3.3"}
NS_TFD = "http://www.sat.gob.mx/TimbreFiscalDigital"
NS_PAGOS = ("http://www.sat.gob.mx/Pagos20", "http://www.sat.gob.mx/Pagos")

RE_UUID = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
RE_RFC = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z\d]{3}$")
RE_IMPORTE = re.compile(r"^\d{1,18}(\.\d{1,6})?$")
RE_SELLO = re.compile(r"^[A-Za-z0-9+/=\s]+$")
RE_CODIGO = re.compile(r"^[A-Za-z0-9]{1,10}$")
# Cualquier «<?algo» que no sea la declaración «<?xml ...?>» del principio
RE_INSTRUCCION = re.compile(rb"<\?(?!xml[\s?])", re.I)

TIPOS = {"I": "Ingreso", "E": "Egreso", "T": "Traslado", "N": "Nómina", "P": "Pago"}
FORMAS = {"01": "Efectivo", "02": "Cheque", "03": "Transferencia", "04": "Tarjeta de crédito",
          "05": "Monedero electrónico", "06": "Dinero electrónico", "08": "Vales de despensa",
          "12": "Dación en pago", "13": "Subrogación", "14": "Consignación", "15": "Condonación",
          "17": "Compensación", "23": "Novación", "24": "Confusión", "25": "Remisión de deuda",
          "26": "Prescripción", "27": "A satisfacción del acreedor", "28": "Tarjeta de débito",
          "29": "Tarjeta de servicios", "30": "Aplicación de anticipos", "31": "Intermediario pagos",
          "99": "Por definir"}


class NoEsCfdi(Exception):
    """El XML no es una factura del SAT (se ignora sin avisar)."""


class CfdiInvalido(Exception):
    """Parece factura, pero algo no cuadra (se avisa para revisarla en el correo)."""


class XmlPeligroso(CfdiInvalido):
    """Trae construcciones que un CFDI nunca usa y que sirven para atacar (DTD, entidades, hojas de estilo)."""


@dataclass
class Concepto:
    clave: str
    cantidad: Decimal
    unidad: str
    descripcion: str
    valor_unitario: Decimal
    importe: Decimal
    descuento: Decimal


@dataclass
class Pago:
    fecha: str
    forma: str
    moneda: str
    monto: Decimal
    documentos: list = field(default_factory=list)   # dicts: uuid, parcialidad, saldo_anterior, pagado, insoluto


@dataclass
class Factura:
    version: str
    uuid: str
    fecha: datetime
    tipo: str
    serie: str
    folio: str
    emisor_rfc: str
    emisor_nombre: str
    emisor_regimen: str
    receptor_rfc: str
    receptor_nombre: str
    receptor_uso: str
    receptor_regimen: str
    receptor_cp: str
    subtotal: Decimal
    descuento: Decimal
    total: Decimal
    moneda: str
    tipo_cambio: str
    metodo: str
    forma: str
    lugar: str
    exportacion: str
    iva: Decimal
    ieps: Decimal
    ret_isr: Decimal
    ret_iva: Decimal
    sello8: str
    fecha_timbrado: str
    rfc_pac: str
    no_cert_sat: str
    no_cert_emisor: str
    conceptos: list = field(default_factory=list)
    pagos: list = field(default_factory=list)
    relacionados: list = field(default_factory=list)   # (tipo de relación, UUID)

    @property
    def monto_pagos(self):
        return sum((p.monto for p in self.pagos), Decimal(0))

    @property
    def tipo_texto(self):
        return TIPOS.get(self.tipo, self.tipo)


# ---------------------------------------------------------------------- ayudantes

def _texto(v, largo=300):
    """Texto de un atributo: sin caracteres de control y con largo máximo."""
    t = "".join(c for c in str(v or "") if c.isprintable() or c == " ")
    return " ".join(t.split())[:largo]


def _importe(v, que, obligatorio=False):
    v = str(v or "").strip()
    if not v:
        if obligatorio:
            raise CfdiInvalido(f"le falta {que}")
        return Decimal(0)
    if not RE_IMPORTE.match(v):
        raise CfdiInvalido(f"{que} no es un importe válido")
    try:
        return Decimal(v)
    except InvalidOperation as e:
        raise CfdiInvalido(f"{que} no es un importe válido") from e


def _rfc(v, quien):
    r = _texto(v, 20).upper()
    if not RE_RFC.match(r):
        raise CfdiInvalido(f"el RFC del {quien} no tiene formato válido")
    return r


def _codigo(v):
    v = _texto(v, 10)
    return v if RE_CODIGO.match(v) else ""


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _ns(tag):
    return tag[1:].split("}", 1)[0] if isinstance(tag, str) and tag.startswith("{") else ""


# ---------------------------------------------------------------------- lectura

def leer(datos):
    """Factura a partir de los bytes del XML. NoEsCfdi si no es una factura; CfdiInvalido si lo parece pero
    algo no cuadra; XmlPeligroso si trae construcciones de ataque."""
    if not isinstance(datos, (bytes, bytearray)):
        raise NoEsCfdi("no son bytes")
    if len(datos) > MAX_XML:
        raise CfdiInvalido("el XML es demasiado grande")
    if RE_INSTRUCCION.search(datos):
        raise XmlPeligroso("trae instrucciones de procesamiento (una factura del SAT no las trae)")
    try:
        raiz = DET.fromstring(bytes(datos), forbid_dtd=True)
    except DefusedXmlException as e:
        raise XmlPeligroso(f"trae construcciones peligrosas ({type(e).__name__})") from e
    except ET.ParseError as e:
        raise NoEsCfdi("no es un XML válido") from e
    ns = _ns(raiz.tag)
    if _local(raiz.tag) != "Comprobante" or ns not in NS_CFDI:
        raise NoEsCfdi("no es un CFDI")
    version = raiz.get("Version") or ""
    if version not in ("4.0", "3.3") or NS_CFDI[ns] != version:
        raise NoEsCfdi(f"versión de CFDI no soportada: {_texto(version, 10)}")
    c = "{" + ns + "}"

    emisor = raiz.find(c + "Emisor")
    receptor = raiz.find(c + "Receptor")
    if emisor is None or receptor is None:
        raise CfdiInvalido("le falta el emisor o el receptor")
    complemento = raiz.find(c + "Complemento")
    tfd = None
    pagos_xml = None
    if complemento is not None:
        for hijo in complemento:
            if _ns(hijo.tag) == NS_TFD and _local(hijo.tag) == "TimbreFiscalDigital":
                tfd = hijo
            elif _ns(hijo.tag) in NS_PAGOS and _local(hijo.tag) == "Pagos":
                pagos_xml = hijo
    if tfd is None:
        raise CfdiInvalido("no trae el timbre del SAT (TimbreFiscalDigital)")
    uuid = _texto(tfd.get("UUID"), 40).upper()
    if not RE_UUID.match(uuid):
        raise CfdiInvalido("el UUID no tiene formato válido")

    tipo = _texto(raiz.get("TipoDeComprobante"), 2)
    if tipo not in TIPOS:
        raise CfdiInvalido("tipo de comprobante desconocido")
    try:
        fecha = datetime.fromisoformat(_texto(raiz.get("Fecha"), 30))
    except ValueError as e:
        raise CfdiInvalido("la fecha no tiene formato válido") from e
    if fecha.tzinfo is not None:
        fecha = fecha.replace(tzinfo=None)
    sello = _texto(raiz.get("Sello"), 5000).replace(" ", "")
    if not sello or not RE_SELLO.match(sello):
        raise CfdiInvalido("no trae el sello del emisor")

    iva = ieps = ret_isr = ret_iva = Decimal(0)
    imp = raiz.find(c + "Impuestos")
    if imp is not None:
        for t in imp.findall(f"{c}Traslados/{c}Traslado"):
            monto = _importe(t.get("Importe"), "un impuesto trasladado")
            if t.get("Impuesto") == "002":
                iva += monto
            elif t.get("Impuesto") == "003":
                ieps += monto
        for r in imp.findall(f"{c}Retenciones/{c}Retencion"):
            monto = _importe(r.get("Importe"), "una retención")
            if r.get("Impuesto") == "001":
                ret_isr += monto
            elif r.get("Impuesto") == "002":
                ret_iva += monto

    conceptos = []
    for k in raiz.findall(f"{c}Conceptos/{c}Concepto")[:300]:
        conceptos.append(Concepto(
            clave=_codigo(k.get("ClaveProdServ")),
            cantidad=_importe(k.get("Cantidad"), "la cantidad de un concepto"),
            unidad=_texto(k.get("Unidad") or k.get("ClaveUnidad"), 40),
            descripcion=_texto(k.get("Descripcion"), 1000),
            valor_unitario=_importe(k.get("ValorUnitario"), "el valor unitario de un concepto"),
            importe=_importe(k.get("Importe"), "el importe de un concepto"),
            descuento=_importe(k.get("Descuento"), "el descuento de un concepto")))

    pagos = []
    if pagos_xml is not None:
        p_ns = "{" + _ns(pagos_xml.tag) + "}"
        for p in pagos_xml.findall(p_ns + "Pago")[:100]:
            docs = []
            for d in p.findall(p_ns + "DoctoRelacionado")[:300]:
                u = _texto(d.get("IdDocumento"), 40).upper()
                docs.append({"uuid": u if RE_UUID.match(u) else "",
                             "parcialidad": _texto(d.get("NumParcialidad"), 5),
                             "saldo_anterior": str(_importe(d.get("ImpSaldoAnt"), "un saldo anterior")),
                             "pagado": str(_importe(d.get("ImpPagado"), "un importe pagado")),
                             "insoluto": str(_importe(d.get("ImpSaldoInsoluto"), "un saldo insoluto"))})
            pagos.append(Pago(fecha=_texto(p.get("FechaPago"), 30), forma=_codigo(p.get("FormaDePagoP")),
                              moneda=_codigo(p.get("MonedaP")), monto=_importe(p.get("Monto"), "el monto de un pago"),
                              documentos=docs))

    relacionados = []
    for grupo in raiz.findall(c + "CfdiRelacionados")[:20]:
        for r in grupo.findall(c + "CfdiRelacionado")[:100]:
            u = _texto(r.get("UUID"), 40).upper()
            if RE_UUID.match(u):
                relacionados.append((_codigo(grupo.get("TipoRelacion")), u))

    return Factura(
        version=version, uuid=uuid, fecha=fecha, tipo=tipo,
        serie=_texto(raiz.get("Serie"), 25), folio=_texto(raiz.get("Folio"), 40),
        emisor_rfc=_rfc(emisor.get("Rfc"), "emisor"), emisor_nombre=_texto(emisor.get("Nombre"), 300),
        emisor_regimen=_codigo(emisor.get("RegimenFiscal")),
        receptor_rfc=_rfc(receptor.get("Rfc"), "receptor"), receptor_nombre=_texto(receptor.get("Nombre"), 300),
        receptor_uso=_codigo(receptor.get("UsoCFDI")), receptor_regimen=_codigo(receptor.get("RegimenFiscalReceptor")),
        receptor_cp=_codigo(receptor.get("DomicilioFiscalReceptor")),
        subtotal=_importe(raiz.get("SubTotal"), "el subtotal", True),
        descuento=_importe(raiz.get("Descuento"), "el descuento"),
        total=_importe(raiz.get("Total"), "el total", True),
        moneda=_codigo(raiz.get("Moneda")) or "MXN", tipo_cambio=_texto(raiz.get("TipoCambio"), 20),
        metodo=_codigo(raiz.get("MetodoPago")), forma=_codigo(raiz.get("FormaPago")),
        lugar=_codigo(raiz.get("LugarExpedicion")), exportacion=_codigo(raiz.get("Exportacion")),
        iva=iva, ieps=ieps, ret_isr=ret_isr, ret_iva=ret_iva,
        sello8=sello[-8:], fecha_timbrado=_texto(tfd.get("FechaTimbrado"), 30),
        rfc_pac=_texto(tfd.get("RfcProvCertif"), 20), no_cert_sat=_texto(tfd.get("NoCertificadoSAT"), 30),
        no_cert_emisor=_texto(raiz.get("NoCertificado"), 30),
        conceptos=conceptos, pagos=pagos, relacionados=relacionados)
