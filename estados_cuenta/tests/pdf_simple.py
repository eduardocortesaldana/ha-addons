"""Un PDF mínimo con renglones de texto, para probar la lectura del periodo con pdftotext."""


def pdf_con_texto(renglones):
    """renglones: [(x, y, texto)] en puntos. Devuelve los bytes de un PDF de una página (Helvetica)."""
    def escapa(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    flujo = "BT /F1 10 Tf " + " ".join(f"1 0 0 1 {x} {y} Tm ({escapa(t)}) Tj" for x, y, t in renglones) + " ET"
    flujo = flujo.encode("latin-1")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(flujo)).encode() + b" >>\nstream\n" + flujo + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    salida = bytearray(b"%PDF-1.4\n")
    posiciones = []
    for i, obj in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(salida)
    salida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    salida += b"".join(f"{p:010d} 00000 n \n".encode() for p in posiciones)
    salida += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(salida)


# El recuadro del estado de la tarjeta de crédito Hey, como sale en el PDF (sin datos del cliente)
TARJETA_HEY = [
    (330, 700, "TU PAGO REQUERIDO ESTE PERIODO"),
    (60, 680, "CIUDAD DE MEXICO"),
    (300, 680, "Periodo:"), (420, 680, "26-oct-2026   al 25-nov-2026"),
    (300, 666, "Fecha de corte:"), (420, 666, "25-nov-2026"),
    (300, 652, "Numero de dias en el periodo:"), (420, 652, "31 dias"),
]
