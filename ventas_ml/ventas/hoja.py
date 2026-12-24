"""La hoja de prueba de «probar»: un PDF de dos páginas hecho a mano (sin librerías), para ver que el botón
«Imprimir» del bot llega hasta la impresora antes de la primera venta. Helvetica con WinAnsiEncoding (cp1252), que
alcanza para los acentos, la ñ y las comillas « »."""


def _texto(t):
    b = str(t).encode("cp1252", "replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def pdf(paginas):
    """Un PDF tamaño carta con una página por cada lista de renglones; el primer renglón va grande."""
    n = len(paginas)
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(n))}] /Count {n} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, renglones in enumerate(paginas):
        flujo = [b"0.5 w 36 36 540 720 re S", b"BT"]       # un marco a media pulgada de la orilla
        y = 690
        for j, renglon in enumerate(renglones):
            tam = 26 if j == 0 else 15
            flujo.append(f"/F1 {tam} Tf 1 0 0 1 72 {y} Tm (".encode() + _texto(renglon) + b") Tj")
            y -= 46 if j == 0 else 24
        flujo.append(b"ET")
        contenido = b"\n".join(flujo)
        objetos.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> "
                       f">> /Contents {5 + 2 * i} 0 R >>".encode())
        objetos.append(f"<< /Length {len(contenido)} >>\nstream\n".encode() + contenido + b"\nendstream")
    salida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    posiciones = []
    for k, obj in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += f"{k} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(salida)
    salida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    for pos in posiciones:
        salida += f"{pos:010d} 00000 n \n".encode()
    salida += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(salida)


def hoja_prueba(cuando, opciones):
    """La hoja de prueba: dos páginas, para ver también la doble cara."""
    return pdf([
        ["Prueba de Ventas ML", "Página 1 de 2 (frente)",
         "Si tienes esta hoja en la mano, el botón «Imprimir» del bot funciona.",
         f"Sale como las etiquetas: {opciones or 'con lo de siempre de Impresión'}.",
         f"Mandada el {cuando}."],
        ["Prueba de Ventas ML", "Página 2 de 2 (reverso)",
         "Con doble cara, esta página queda atrás de la primera."],
    ])
