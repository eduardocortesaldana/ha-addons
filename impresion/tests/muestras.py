"""Archivos de prueba hechos a mano: PDF de N páginas, PNG y JPG."""
import io
import struct
import zlib


def pdf(paginas=1, texto="Prueba", ancho=612, alto=792):
    """Un PDF válido de `paginas` páginas con un renglón de texto cada una."""
    objetos = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    hijos = []
    for i in range(paginas):
        n_pagina, n_contenido = len(objetos) + 1, len(objetos) + 2
        flujo = (f"BT /F1 24 Tf 72 {alto - 100} Td ({texto} {i + 1}) Tj ET "
                 f"1 0 0 rg 72 {alto - 300} 300 120 re f").encode()   # un rectángulo rojo
        objetos.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {ancho} {alto}] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {n_contenido} 0 R >>")
        objetos.append((f"<< /Length {len(flujo)} >>\nstream\n".encode() + flujo + b"\nendstream"))
        hijos.append(f"{n_pagina} 0 R")
    objetos[1] = f"<< /Type /Pages /Kids [{' '.join(hijos)}] /Count {paginas} >>"
    salida = io.BytesIO()
    salida.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    posiciones = []
    for i, obj in enumerate(objetos, 1):
        posiciones.append(salida.tell())
        cuerpo = obj if isinstance(obj, bytes) else obj.encode()
        salida.write(f"{i} 0 obj\n".encode() + cuerpo + b"\nendobj\n")
    xref = salida.tell()
    salida.write(f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode())
    for p in posiciones:
        salida.write(f"{p:010d} 00000 n \n".encode())
    salida.write(f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return salida.getvalue()


def png(ancho=40, alto=30, color=(200, 30, 30)):
    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))
    fila = b"\x00" + bytes(color) * ancho
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(fila * alto)) + trozo(b"IEND", b""))


def jpg(ancho=64, alto=48):
    """JPG real (con Pillow si está; si no, solo la cabecera con el tamaño, que es lo que se revisa)."""
    try:
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", (ancho, alto), (30, 120, 200)).save(b, "JPEG", quality=80)
        return b.getvalue()
    except ImportError:
        sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, alto, ancho, 1) + b"\x01\x11\x00"
        return b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof \
            + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + b"\x00" * 16 + b"\xff\xd9"
