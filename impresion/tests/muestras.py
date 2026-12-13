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


def _armar_pdf(objetos):
    """Un PDF a partir de sus objetos (el 1 es el catálogo); cada objeto es texto o bytes."""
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


def _flujo(contenido, extra=""):
    return f"<< {extra}/Length {len(contenido)} >>\nstream\n".encode() + contenido + b"\nendstream"


def pdf_marcado(ancho=792, alto=612, paginas=1, rotar=0, anotacion=False):
    """Páginas con un marco negro y un cuadro negro en la esquina de arriba a la izquierda, para ver con `forma`
    hacia dónde quedó cada una. `rotar`: su /Rotate. `anotacion`: además, un cuadro gris claro que solo existe como
    anotación (como un campo llenado o un sello), abajo a la derecha: su centro está en `centro_anotacion`."""
    m = 0.25 * min(ancho, alto)
    dibujo = f"6 w 0 G 10 10 {ancho - 20} {alto - 20} re S 0 g 20 {alto - 20 - m} {m} {m} re f".encode()
    objetos = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    hijos = []
    for _ in range(paginas):
        n = len(objetos) + 1
        extra = f" /Rotate {rotar}" if rotar else ""
        objetos.append(None)                              # la página, abajo
        objetos.append(_flujo(dibujo))
        if anotacion:
            x, y, lado = centro_anotacion(ancho, alto, m)
            x, y = x - lado / 2, y - lado / 2
            ap = len(objetos) + 1
            objetos.append(_flujo(f"0.7 g 0 0 {lado:.1f} {lado:.1f} re f".encode(),
                                  f"/Type /XObject /Subtype /Form /BBox [0 0 {lado:.1f} {lado:.1f}] "))
            objetos.append(f"<< /Type /Annot /Subtype /Square /F 4 /Rect [{x:.1f} {y:.1f} {x + lado:.1f} "
                           f"{y + lado:.1f}] /AP << /N {ap} 0 R >> >>")
            extra += f" /Annots [{ap + 1} 0 R]"
        objetos[n - 1] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {ancho} {alto}]{extra} "
                          f"/Contents {n + 1} 0 R >>")
        hijos.append(f"{n} 0 R")
    objetos[1] = f"<< /Type /Pages /Kids [{' '.join(hijos)}] /Count {paginas} >>"
    return _armar_pdf(objetos)


def centro_anotacion(ancho, alto, m=None):
    """(x, y, lado) en puntos del cuadro de la anotación de `pdf_marcado` (y hacia arriba, como en PDF)."""
    m = m if m is not None else 0.25 * min(ancho, alto)
    return ancho - 40 - m / 2, 40 + m / 2, m


def jpg_marcado(ancho=1200, alto=900):
    """Foto con marco negro y un cuadro negro arriba a la izquierda (necesita Pillow)."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (ancho, alto), "white")
    d = ImageDraw.Draw(im)
    g = max(4, min(ancho, alto) // 60)
    d.rectangle([g, g, ancho - g - 1, alto - g - 1], outline="black", width=g)
    m = min(ancho, alto) // 4
    d.rectangle([3 * g, 3 * g, 3 * g + m, 3 * g + m], fill="black")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return b.getvalue()


def forma(ruta_pdf, pagina=1, umbral=128):
    """Cómo quedó una página marcada (con pdftoppm y Pillow, a 24 pixeles por pulgada): {"hoja": (ancho, alto) en
    pixeles, "dibujo": (ancho, alto) de lo negro, "marca": dónde quedó el cuadro: "arriba-izq", "arriba-der",
    "abajo-izq" o "abajo-der", "imagen": la página en gris, para ver un punto}."""
    import glob
    import os
    import subprocess
    import tempfile
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", "24", "-gray", "-f", str(pagina), "-l", str(pagina), "-png", str(ruta_pdf),
                        os.path.join(tmp, "p")], check=True)
        im = Image.open(sorted(glob.glob(os.path.join(tmp, "p*.png")))[0]).convert("L")
        im.load()
    ancho, alto = im.size
    px = im.load()
    oscuros = [(x, y) for y in range(alto) for x in range(ancho) if px[x, y] < umbral]
    if not oscuros:
        return {"hoja": (ancho, alto), "dibujo": (0, 0), "marca": None, "imagen": im}
    xs, ys = [p[0] for p in oscuros], [p[1] for p in oscuros]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    cuenta = {}
    for x, y in oscuros:
        lugar = ("arriba" if y < my else "abajo") + "-" + ("izq" if x < mx else "der")
        cuenta[lugar] = cuenta.get(lugar, 0) + 1
    return {"hoja": (ancho, alto), "dibujo": (x1 - x0 + 1, y1 - y0 + 1), "marca": max(cuenta, key=cuenta.get),
            "imagen": im}


def parada(f):
    """La forma de lo dibujado: "parado" (más alto que ancho) o "acostado"."""
    ancho, alto = f["dibujo"]
    return "parado" if alto > ancho else "acostado"
