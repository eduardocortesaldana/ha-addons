"""La tabla por año (Excel). La rehace el add-on cada vez que cambia algo, a partir de su memoria.

Todo el texto que viene del XML se escribe como texto: un nombre que empiece con «=» no se vuelve fórmula
al abrir la tabla. El add-on no escribe fórmulas ni ligas.
"""
import io
from datetime import datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .cfdi import FORMAS, TIPOS

COLUMNAS = [  # (título, clave del registro, ancho, tipo)
    ("Fecha", "fecha", 18, "fecha"),
    ("{otro}", "otro_nombre", 34, "texto"),
    ("RFC {otro_min}", "otro_rfc", 15, "texto"),
    ("Tipo", "tipo", 11, "tipo"),
    ("Serie y folio", "serie_folio", 14, "texto"),
    ("Subtotal", "subtotal", 13, "dinero"),
    ("Descuento", "descuento", 11, "dinero"),
    ("IVA", "iva", 12, "dinero"),
    ("IEPS", "ieps", 11, "dinero"),
    ("Ret. ISR", "ret_isr", 11, "dinero"),
    ("Ret. IVA", "ret_iva", 11, "dinero"),
    ("Total", "total", 13, "dinero"),
    ("Pagado (complementos)", "monto_pagos", 13, "dinero"),
    ("Moneda", "moneda", 8, "texto"),
    ("Método", "metodo", 8, "texto"),
    ("Forma de pago", "forma", 18, "forma"),
    ("Uso CFDI", "uso", 9, "texto"),
    ("UUID", "uuid", 38, "texto"),
    ("Estado en el SAT", "sat_estado", 14, "texto"),
    ("Consultado", "sat_fecha", 12, "texto"),
    ("Archivo", "archivo", 44, "texto"),
    ("Llegó por", "origen", 28, "texto"),
]


def _texto(celda, valor):
    """Siempre como texto, nunca como fórmula."""
    celda.value = "" if valor is None else str(valor)
    celda.data_type = "s"


def _poner(celda, valor, tipo):
    if tipo == "dinero":
        try:
            celda.value = float(Decimal(str(valor or "0")))
        except Exception:  # noqa: BLE001
            celda.value = 0.0
        celda.number_format = "#,##0.00"
    elif tipo == "numero":
        celda.value = int(valor or 0)
    elif tipo == "fecha":
        try:
            celda.value = datetime.fromisoformat(str(valor))
            celda.number_format = "yyyy-mm-dd hh:mm"
        except ValueError:
            _texto(celda, valor)
    elif tipo == "tipo":
        _texto(celda, f"{valor} {TIPOS.get(valor, '')}".strip())
    elif tipo == "forma":
        _texto(celda, f"{valor} {FORMAS.get(valor, '')}".strip() if valor else "")
    else:
        _texto(celda, valor)


def _hoja(ws, titulos, filas, anchos):
    for j, t in enumerate(titulos, 1):
        c = ws.cell(row=1, column=j)
        _texto(c, t)
        c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, fila in enumerate(filas, 2):
        for j, (valor, tipo) in enumerate(fila, 1):
            _poner(ws.cell(row=i, column=j), valor, tipo)
    for j, ancho in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(j)].width = ancho
    ws.freeze_panes = "A2"


def libro(registros, lado, emisores=None, anio=None, generado=None):
    """Bytes del .xlsx con las facturas de un año (`registros`: dicts de la memoria del add-on)."""
    otro = "Emisor" if lado == "recibida" else "Cliente"
    wb = Workbook()
    ws = wb.active
    ws.title = "Facturas"
    registros = sorted(registros, key=lambda r: (r.get("fecha", ""), r.get("uuid", "")))
    filas = []
    for r in registros:
        datos = dict(r)
        datos["otro_nombre"] = r.get("emisor_nombre" if lado == "recibida" else "receptor_nombre", "")
        datos["otro_rfc"] = r.get("emisor_rfc" if lado == "recibida" else "receptor_rfc", "")
        datos["serie_folio"] = " ".join(x for x in (r.get("serie", ""), r.get("folio", "")) if x)
        filas.append([(datos.get(clave, ""), tipo) for _, clave, _, tipo in COLUMNAS])
    _hoja(ws, [t.format(otro=otro, otro_min=otro.lower()) for t, _, _, _ in COLUMNAS], filas,
          [a for _, _, a, _ in COLUMNAS])

    if lado == "recibida":
        resumen = {}
        for r in registros:
            e = resumen.setdefault(r.get("emisor_rfc", ""), {"nombre": r.get("emisor_nombre", ""), "n": 0,
                                                             "total": Decimal(0), "primera": r.get("fecha", ""),
                                                             "ultima": r.get("fecha", "")})
            e["n"] += 1
            e["total"] += Decimal(str(r.get("total") or "0"))
            e["primera"] = min(e["primera"], r.get("fecha", ""))
            e["ultima"] = max(e["ultima"], r.get("fecha", ""))
        estados = {"conocido": "Conocido (lo aprobaste)", "historial": "Del historial",
                   "no_reconocido": "No reconocido"}
        hoja = wb.create_sheet("Emisores")
        filas = [[(rfc, "texto"), (e["nombre"], "texto"), (e["n"], "numero"), (e["total"], "dinero"),
                  (e["primera"][:10], "texto"), (e["ultima"][:10], "texto"),
                  (estados.get(((emisores or {}).get(rfc) or {}).get("estado", ""), ""), "texto")]
                 for rfc, e in sorted(resumen.items(), key=lambda x: x[1]["nombre"])]
        _hoja(hoja, ["RFC", "Nombre", "Facturas", "Total", "Primera", "Última", "Estado"], filas,
              [15, 40, 9, 14, 11, 11, 24])

    nota = wb.create_sheet("Léeme")
    generado = generado or datetime.now()
    for i, linea in enumerate([
        f"Facturas {'recibidas' if lado == 'recibida' else 'emitidas'}{f' {anio}' if anio else ''}.",
        "Esta tabla la rehace el add-on Facturas cada vez que guarda una factura: no la edites aquí, "
        "porque tus cambios se perderían. Para notas, usa otro archivo.",
        "Los importes salen del XML de cada factura; el estado en el SAT es el de la última consulta.",
        "Si algo es deducible o acreditable lo decide tu contador.",
        f"Generada el {generado:%d/%m/%Y %H:%M}.",
    ], 1):
        _texto(nota.cell(row=i, column=1), linea)
    nota.column_dimensions["A"].width = 110
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()
