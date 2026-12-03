import io
import re
import shutil
import subprocess

import pytest
from muestras import RFC_GAS, UUID1, UUID3, cfdi
from openpyxl import load_workbook

from facturas import cfdi as C
from facturas import pdf, tabla
from facturas.sat import EstadoSat


def texto_de_pdf(datos, tmp_path):
    if not shutil.which("pdftotext"):
        pytest.skip("sin pdftotext")
    ruta = tmp_path / "f.pdf"
    ruta.write_bytes(datos)
    return subprocess.run(["pdftotext", "-layout", str(ruta), "-"], capture_output=True, text=True, check=True).stdout


def test_pdf_propio_trae_los_datos(tmp_path):
    f = C.leer(cfdi())
    datos = pdf.generar(f, EstadoSat("vigente", estado="Vigente"))
    assert datos.startswith(b"%PDF")
    t = texto_de_pdf(datos, tmp_path)
    assert UUID1 in t and "GAS MEXICO" in t and RFC_GAS in t and "1,160.00" in t and "Vigente" in t
    assert "Gasolina Magna" in t


def test_pdf_sin_codigo_ligas_ni_archivos_incrustados():
    f = C.leer(cfdi(emisor=(RFC_GAS, "&lt;script&gt;alert(1)&lt;/script&gt; javascript:alert(2) http://malo.example"),
                    descripcion="/JavaScript /OpenAction (app.alert)"))
    datos = pdf.generar(f, None)
    for prohibido in (b"/URI", b"/Annots", b"/Launch", b"/EmbeddedFile", b"/AA "):
        assert prohibido not in datos
    assert not re.search(rb"/(JavaScript|JS)\s*[(<]", datos)   # el texto queda como texto, no como acción


def test_pdf_de_pago_y_cancelada(tmp_path):
    f = C.leer(cfdi(uuid=UUID3, tipo="P", subtotal="0", total="0", iva=None, moneda="XXX", metodo=None, forma=None,
                    uso="CP01", pagos=[(UUID1, "1160.00")]))
    t = texto_de_pdf(pdf.generar(f, EstadoSat("cancelado", estado="Cancelado")), tmp_path)
    assert "CANCELADA EN EL SAT" in t and UUID1 in t and "1,160.00" in t


def test_tabla_sin_formulas():
    regs = [{"uuid": UUID1, "fecha": "2026-11-15T10:20:30", "emisor_nombre": '=HYPERLINK("http://malo","clic")',
             "emisor_rfc": RFC_GAS, "tipo": "I", "total": "1160.00", "subtotal": "1000.00", "iva": "160.00",
             "moneda": "MXN", "forma": "03", "archivo": "=1+1", "origen": "@SUM(A1)", "sat_estado": "Vigente"}]
    datos = tabla.libro(regs, "recibida", {RFC_GAS: {"estado": "conocido"}}, 2026)
    wb = load_workbook(io.BytesIO(datos))
    ws = wb["Facturas"]
    for hoja in wb.worksheets:
        for fila in hoja.iter_rows():
            for celda in fila:
                assert celda.data_type != "f", f"fórmula en {hoja.title}!{celda.coordinate}"
    valores = [c.value for c in ws[2]]
    assert '=HYPERLINK("http://malo","clic")' in valores and "=1+1" in valores
    assert ws["L2"].value == 1160.0   # el total, como número
    emisores = wb["Emisores"]
    assert emisores["A2"].value == RFC_GAS and emisores["C2"].value == 1 and "Conocido" in emisores["G2"].value
