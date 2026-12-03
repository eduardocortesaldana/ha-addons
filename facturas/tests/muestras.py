"""Facturas y correos de ejemplo, inventados (RFC, nombres y UUID ficticios)."""
from email.message import EmailMessage

RFC_EMPRESA = "WCA200101AB2"
RFC_PERSONAL = "COAE800101AB3"
RFC_GAS = "GME101010AB1"
RFC_NUEVO = "FER111111AB4"
UUID1 = "6F1B2C3D-4E5F-4A6B-8C7D-9E0F1A2B3C4D"
UUID2 = "7A2B3C4D-5E6F-4A7B-8C9D-0E1F2A3B4C5D"
UUID3 = "8B3C4D5E-6F70-4B8C-9DAE-1F2A3B4C5D6E"


def cfdi(uuid=UUID1, emisor=(RFC_GAS, "GAS MEXICO, S.A. DE C.V."), receptor=(RFC_EMPRESA, "EMPRESA EJEMPLO SAS DE CV"),
         tipo="I", subtotal="1000.00", total="1160.00", iva="160.00", ieps=None, ret_isr=None, ret_iva=None,
         fecha="2026-11-15T10:20:30", version="4.0", metodo="PUE", forma="03", moneda="MXN", uso="G03",
         conceptos=None, pagos=None, timbre=True, antes="", serie="A", folio="123",
         descripcion="Gasolina Magna 20 litros"):
    ns = "http://www.sat.gob.mx/cfd/4" if version == "4.0" else "http://www.sat.gob.mx/cfd/3"
    traslados = ""
    if iva is not None or ieps is not None:
        filas = ""
        if iva is not None:
            filas += f'<cfdi:Traslado Base="{subtotal}" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="{iva}"/>'
        if ieps is not None:
            filas += f'<cfdi:Traslado Base="{subtotal}" Impuesto="003" TipoFactor="Cuota" TasaOCuota="5.000000" Importe="{ieps}"/>'
        traslados = f"<cfdi:Traslados>{filas}</cfdi:Traslados>"
    retenciones = ""
    if ret_isr is not None or ret_iva is not None:
        filas = ""
        if ret_isr is not None:
            filas += f'<cfdi:Retencion Impuesto="001" Importe="{ret_isr}"/>'
        if ret_iva is not None:
            filas += f'<cfdi:Retencion Impuesto="002" Importe="{ret_iva}"/>'
        retenciones = f"<cfdi:Retenciones>{filas}</cfdi:Retenciones>"
    impuestos = f"<cfdi:Impuestos>{retenciones}{traslados}</cfdi:Impuestos>" if (traslados or retenciones) else ""
    conceptos = conceptos if conceptos is not None else (
        f'<cfdi:Concepto ClaveProdServ="15101514" Cantidad="20" ClaveUnidad="LTR" Unidad="Litro" '
        f'Descripcion="{descripcion}" ValorUnitario="50.00" Importe="{subtotal}" ObjetoImp="02"/>')
    complemento_pagos = ""
    if pagos:
        docs = "".join(f'<pago20:DoctoRelacionado IdDocumento="{u}" MonedaDR="MXN" NumParcialidad="1" '
                       f'ImpSaldoAnt="{m}" ImpPagado="{m}" ImpSaldoInsoluto="0.00" ObjetoImpDR="01"/>' for u, m in pagos)
        monto = sum(float(m) for _, m in pagos)
        complemento_pagos = (f'<pago20:Pagos Version="2.0"><pago20:Totales MontoTotalPagos="{monto:.2f}"/>'
                             f'<pago20:Pago FechaPago="2026-11-20T12:00:00" FormaDePagoP="03" MonedaP="MXN" '
                             f'TipoCambioP="1" Monto="{monto:.2f}">{docs}</pago20:Pago></pago20:Pagos>')
    tfd = (f'<tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid}" FechaTimbrado="{fecha}" RfcProvCertif="SAT970701NN3" '
           f'SelloCFD="QUJDREVGR0g=" NoCertificadoSAT="00001000000505211329" SelloSAT="SUpLTE1OT1A="/>') if timbre else ""
    forma_attr = f' FormaPago="{forma}"' if forma else ""
    metodo_attr = f' MetodoPago="{metodo}"' if metodo else ""
    xml = (f'<?xml version="1.0" encoding="UTF-8"?>{antes}'
           f'<cfdi:Comprobante xmlns:cfdi="{ns}" xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" '
           f'xmlns:pago20="http://www.sat.gob.mx/Pagos20" Version="{version}" Serie="{serie}" Folio="{folio}" '
           f'Fecha="{fecha}" Sello="bG9yZW1pcHN1bWRvbG9yc2l0YW1ldEFCQ0RFRkdI"{forma_attr} '
           f'NoCertificado="00001000000500000001" SubTotal="{subtotal}" Moneda="{moneda}" Total="{total}" '
           f'TipoDeComprobante="{tipo}" Exportacion="01"{metodo_attr} LugarExpedicion="64000">'
           f'<cfdi:Emisor Rfc="{emisor[0]}" Nombre="{emisor[1]}" RegimenFiscal="601"/>'
           f'<cfdi:Receptor Rfc="{receptor[0]}" Nombre="{receptor[1]}" DomicilioFiscalReceptor="64000" '
           f'RegimenFiscalReceptor="601" UsoCFDI="{uso}"/>'
           f'<cfdi:Conceptos>{conceptos}</cfdi:Conceptos>{impuestos}'
           f'<cfdi:Complemento>{tfd}{complemento_pagos}</cfdi:Complemento></cfdi:Comprobante>')
    return xml.encode("utf-8")


def correo(adjuntos=(), de="facturacion@proveedor.mx", asunto="Factura electrónica", fecha="Sun, 15 Nov 2026 10:37:00 -0600",
           cuerpo="Le enviamos su factura."):
    msg = EmailMessage()
    msg["From"] = de
    msg["To"] = "invoice@ejemplo.mx"
    msg["Subject"] = asunto
    msg["Date"] = fecha
    msg.set_content(cuerpo)
    msg.add_alternative(f"<html><body><p>{cuerpo}</p></body></html>", subtype="html")
    for nombre, datos, tipo in adjuntos:
        principal, sub = tipo.split("/", 1)
        msg.add_attachment(datos, maintype=principal, subtype=sub, filename=nombre)
    return msg


def zip_con(archivos):
    import io
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, datos in archivos:
            z.writestr(nombre, datos)
    return b.getvalue()


def zip_cifrado(archivos, clave, aes=False):
    """ZIP con contraseña: AES de WinZip (con pyzipper) o el cifrado de siempre, ZipCrypto (con el programa zip)."""
    import io
    import os
    import shutil
    import subprocess
    import tempfile

    import pytest
    if aes:
        import pyzipper
        b = io.BytesIO()
        with pyzipper.AESZipFile(b, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
            z.setpassword(clave.encode())
            for nombre, datos in archivos:
                z.writestr(nombre, datos)
        return b.getvalue()
    if not shutil.which("zip"):
        pytest.skip("falta el programa zip para armar un ZIP con ZipCrypto")
    with tempfile.TemporaryDirectory() as d:
        for nombre, datos in archivos:
            with open(os.path.join(d, nombre), "wb") as f:
                f.write(datos)
        subprocess.run(["zip", "-q", "-P", clave, "z.zip"] + [n for n, _ in archivos], cwd=d, check=True)
        with open(os.path.join(d, "z.zip"), "rb") as f:
            return f.read()
