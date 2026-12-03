"""El PDF propio de cada factura, generado a partir de los datos del XML (decisión de Lalo, 2 dic 2026:
nunca se guarda el PDF que manda el proveedor, para que nada de terceros llegue a su PC; el original sigue
en el correo).

Todo el texto del XML entra como texto plano: sin ligas, sin formato y sin código.
"""
import os
from datetime import datetime

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from .cfdi import FORMAS
from .sat import expresion

FUENTES = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
USOS = {"G01": "Adquisición de mercancías", "G02": "Devoluciones, descuentos o bonificaciones",
        "G03": "Gastos en general", "I01": "Construcciones", "I02": "Mobiliario y equipo de oficina",
        "I03": "Equipo de transporte", "I04": "Equipo de cómputo", "I08": "Otra maquinaria y equipo",
        "D01": "Honorarios médicos", "S01": "Sin efectos fiscales", "CP01": "Pagos", "CN01": "Nómina"}


def _dinero(v):
    return f"{v:,.2f}"


class _Pdf(FPDF):
    def __init__(self, unicode_ok):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.unicode_ok = unicode_ok
        self.set_margins(12, 12, 12)
        self.set_auto_page_break(True, margin=14)

    def t(self, texto):
        """Texto seguro para la letra que haya: con DejaVu va completo; sin ella, solo latin-1."""
        texto = str(texto or "")
        return texto if self.unicode_ok else texto.encode("latin-1", "replace").decode("latin-1")

    def footer(self):
        self.set_y(-10)
        self.letra(7)
        self.cell(0, 5, self.t(f"Página {self.page_no()} · Representación generada por el add-on Facturas a partir "
                               "del XML; no es la del emisor. El original está en el correo."), align="C")

    def letra(self, tam, negrita=False):
        self.set_font("Letra" if self.unicode_ok else "Helvetica", "B" if negrita else "", tam)

    def renglon(self, etiqueta, valor, ancho=40):
        if not valor:
            return
        self.letra(8, True)
        self.cell(ancho, 4.5, self.t(etiqueta), new_x=XPos.RIGHT, new_y=YPos.TOP)
        self.letra(8)
        self.multi_cell(0, 4.5, self.t(valor), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def titulo(self, texto):
        self.ln(2)
        self.letra(10, True)
        self.cell(0, 6, self.t(texto), new_x=XPos.LMARGIN, new_y=YPos.NEXT, border="B")
        self.ln(1)


def generar(f, estado_sat=None, cuando=None):
    """Bytes del PDF de la factura `f` (cfdi.Factura). `estado_sat` es lo que dijo el SAT al guardarla."""
    unicode_ok = all(os.path.exists(p) for p in FUENTES)
    pdf = _Pdf(unicode_ok)
    if unicode_ok:
        pdf.add_font("Letra", "", FUENTES[0])
        pdf.add_font("Letra", "B", FUENTES[1])
    pdf.set_title(pdf.t(f"CFDI {f.uuid}"))
    pdf.set_creator("Add-on Facturas")
    pdf.add_page()

    pdf.letra(14, True)
    pdf.cell(0, 8, pdf.t(f"Factura · {f.tipo_texto}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.letra(8)
    pdf.cell(0, 5, pdf.t(f"CFDI {f.version} · Folio fiscal (UUID) {f.uuid}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if estado_sat is not None and estado_sat.resultado == "cancelado":
        pdf.set_text_color(180, 0, 0)
        pdf.letra(12, True)
        pdf.cell(0, 7, pdf.t("CANCELADA EN EL SAT"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(0, 0, 0)

    pdf.titulo("Emisor")
    pdf.renglon("Nombre", f.emisor_nombre)
    pdf.renglon("RFC", f.emisor_rfc)
    pdf.renglon("Régimen fiscal", f.emisor_regimen)
    pdf.renglon("Lugar de expedición", f.lugar)

    pdf.titulo("Receptor")
    pdf.renglon("Nombre", f.receptor_nombre)
    pdf.renglon("RFC", f.receptor_rfc)
    pdf.renglon("Uso del CFDI", " · ".join(x for x in (f.receptor_uso, USOS.get(f.receptor_uso, "")) if x))
    pdf.renglon("Régimen fiscal", f.receptor_regimen)
    pdf.renglon("Código postal", f.receptor_cp)

    pdf.titulo("Comprobante")
    pdf.renglon("Fecha", f.fecha.strftime("%d/%m/%Y %H:%M:%S"))
    pdf.renglon("Serie y folio", " ".join(x for x in (f.serie, f.folio) if x))
    pdf.renglon("Forma de pago", " · ".join(x for x in (f.forma, FORMAS.get(f.forma, "")) if x))
    pdf.renglon("Método de pago", {"PUE": "PUE · Pago en una sola exhibición",
                                   "PPD": "PPD · Pago en parcialidades o diferido"}.get(f.metodo, f.metodo))
    pdf.renglon("Moneda", f.moneda + (f" · tipo de cambio {f.tipo_cambio}" if f.tipo_cambio else ""))
    for tipo_rel, u in f.relacionados[:20]:
        pdf.renglon("CFDI relacionado", f"{u} (relación {tipo_rel})")

    if f.conceptos:
        pdf.titulo("Conceptos")
        pdf.letra(7.5)
        with pdf.table(col_widths=(14, 18, 16, 80, 24, 24), text_align=("RIGHT", "LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT"),
                       line_height=4, first_row_as_headings=True) as tabla:
            enc = tabla.row()
            for titulo in ("Cantidad", "Unidad", "Clave", "Descripción", "Valor unitario", "Importe"):
                enc.cell(pdf.t(titulo))
            for k in f.conceptos:
                fila = tabla.row()
                fila.cell(pdf.t(f"{k.cantidad.normalize():f}"))
                fila.cell(pdf.t(k.unidad))
                fila.cell(pdf.t(k.clave))
                fila.cell(pdf.t(k.descripcion + (f" (descuento {_dinero(k.descuento)})" if k.descuento else "")))
                fila.cell(pdf.t(_dinero(k.valor_unitario)))
                fila.cell(pdf.t(_dinero(k.importe)))

    if f.pagos:
        pdf.titulo("Pagos (complemento de recepción de pagos)")
        for p in f.pagos:
            pdf.renglon("Pago", f"{p.fecha} · {_dinero(p.monto)} {p.moneda} · forma {p.forma} "
                                f"{FORMAS.get(p.forma, '')}".strip())
            for d in p.documentos[:50]:
                pdf.renglon("  Factura pagada", f"{d['uuid']} · parcialidad {d['parcialidad']} · saldo anterior "
                                                f"{d['saldo_anterior']} · pagado {d['pagado']} · insoluto {d['insoluto']}")

    pdf.titulo("Importes")
    pdf.renglon("Subtotal", _dinero(f.subtotal))
    if f.descuento:
        pdf.renglon("Descuento", _dinero(f.descuento))
    if f.iva:
        pdf.renglon("IVA trasladado", _dinero(f.iva))
    if f.ieps:
        pdf.renglon("IEPS trasladado", _dinero(f.ieps))
    if f.ret_isr:
        pdf.renglon("ISR retenido", _dinero(f.ret_isr))
    if f.ret_iva:
        pdf.renglon("IVA retenido", _dinero(f.ret_iva))
    pdf.renglon("Total", f"{_dinero(f.total)} {f.moneda}")
    if f.tipo == "P":
        pdf.renglon("Monto de los pagos", _dinero(f.monto_pagos))

    pdf.titulo("Timbre del SAT")
    pdf.renglon("Folio fiscal (UUID)", f.uuid)
    pdf.renglon("Fecha de timbrado", f.fecha_timbrado)
    pdf.renglon("RFC del certificador", f.rfc_pac)
    pdf.renglon("Certificado del SAT", f.no_cert_sat)
    pdf.renglon("Certificado del emisor", f.no_cert_emisor)
    pdf.renglon("Sello (últimos 8)", f.sello8)
    if estado_sat is not None:
        cuando = cuando or datetime.now()
        texto = {"vigente": "Vigente", "cancelado": "Cancelada", "no_encontrado": "No encontrada",
                 "error": "No se pudo consultar"}.get(estado_sat.resultado, estado_sat.resultado)
        pdf.renglon("Estado en el SAT", f"{texto} (consultado el {cuando:%d/%m/%Y %H:%M})")
    pdf.renglon("Verificar en el SAT", expresion(f))
    return bytes(pdf.output())
