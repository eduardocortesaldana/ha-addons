"""Revisa cada archivo antes de mandarlo a imprimir: qué es de verdad (por su contenido, no por su nombre),
cuántas páginas tiene, y si se puede abrir. Solo PDF, JPG y PNG."""
import hashlib
import os
import re
import struct
import subprocess
import unicodedata

TIPOS = {"pdf": "PDF", "jpg": "JPG", "png": "PNG"}
EXTENSIONES = {".pdf": "pdf", ".jpg": "jpg", ".jpeg": "jpg", ".jpe": "jpg", ".png": "png"}
MIMES = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/jpg": "jpg", "image/pjpeg": "jpg",
         "image/png": "png"}
MAX_MEGAPIXELES = 100        # una foto de teléfono anda entre 12 y 50
MAX_PAGINAS_DOC = 2000


class Rechazo(Exception):
    """El archivo no se imprime; el texto es para la persona (va en el aviso de Telegram)."""


def tipo_por_contenido(cabeza):
    """'pdf', 'jpg', 'png' o None, viendo los primeros bytes (al menos 1 KB)."""
    if cabeza.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if cabeza.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if b"%PDF-" in cabeza[:1024]:
        return "pdf"
    return None


def tipo_declarado(nombre="", mime=""):
    """Lo que el archivo dice ser, por su tipo MIME o su extensión; None si no es de los que se imprimen."""
    t = MIMES.get(str(mime or "").lower().split(";")[0].strip())
    if t:
        return t
    return EXTENSIONES.get(os.path.splitext(str(nombre or ""))[1].lower())


def medidas_png(datos):
    if len(datos) < 24 or datos[12:16] != b"IHDR":
        raise Rechazo("el PNG está dañado")
    return struct.unpack(">II", datos[16:24])


def medidas_jpg(datos):
    """Ancho y alto del JPG, leyendo sus marcadores hasta el de inicio de cuadro (SOF)."""
    pos, n = 2, len(datos)
    while pos + 4 <= n:
        if datos[pos] != 0xFF:
            pos += 1
            continue
        marca = datos[pos + 1]
        if marca in (0xD8, 0x01) or 0xD0 <= marca <= 0xD7 or marca == 0xFF:
            pos += 1 if marca == 0xFF else 2
            continue
        largo = struct.unpack(">H", datos[pos + 2:pos + 4])[0]
        if marca in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if pos + 9 > n:
                break
            alto, ancho = struct.unpack(">HH", datos[pos + 5:pos + 9])
            return ancho, alto
        if marca == 0xDA:   # empiezan los datos de la imagen sin haber dicho su tamaño
            break
        pos += 2 + largo
    raise Rechazo("el JPG está dañado")


def revisar_imagen(ruta, tipo):
    with open(ruta, "rb") as f:
        datos = f.read(8 * 1024 * 1024)   # el tamaño va antes de la imagen, después de EXIF y miniaturas
    ancho, alto = medidas_png(datos) if tipo == "png" else medidas_jpg(datos)
    if not ancho or not alto:
        raise Rechazo(f"el {TIPOS[tipo]} no dice su tamaño")
    if ancho * alto > MAX_MEGAPIXELES * 1_000_000:
        raise Rechazo(f"la imagen es enorme ({ancho}×{alto}); mándala más chica")
    return ancho, alto


def paginas_pdf(ruta, correr=subprocess.run):
    """Número de páginas con pdfinfo (poppler). Rechazo si tiene contraseña para abrirlo o está dañado."""
    try:
        r = correr(["pdfinfo", ruta], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired as e:
        raise Rechazo("el PDF tarda demasiado en abrirse") from e
    salida = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        if "password" in salida.lower():
            raise Rechazo("el PDF tiene contraseña para abrirlo; quítasela (o mándalo como foto)")
        raise Rechazo("no pude abrir el PDF (¿está dañado?)")
    m = re.search(r"^Pages:\s+(\d+)", r.stdout or "", re.M)
    if not m:
        raise Rechazo("no pude contar las páginas del PDF")
    n = int(m.group(1))
    if n < 1:
        raise Rechazo("el PDF no tiene páginas")
    if n > MAX_PAGINAS_DOC:
        raise Rechazo(f"el PDF tiene {n} páginas; eso no lo imprimo desde aquí")
    return n


def revisar(ruta, declarado, correr=subprocess.run):
    """(tipo real, páginas del documento). Rechazo si no es PDF, JPG o PNG, si no coincide con lo que dice
    ser, o si no se puede abrir."""
    with open(ruta, "rb") as f:
        cabeza = f.read(2048)
    if not cabeza:
        raise Rechazo("llegó vacío")
    real = tipo_por_contenido(cabeza)
    if real is None:
        raise Rechazo("no es un PDF, JPG ni PNG de verdad")
    if declarado and real != declarado:
        raise Rechazo(f"dice ser {TIPOS[declarado]} pero por dentro es {TIPOS[real]}; revísalo")
    if real == "pdf":
        return real, paginas_pdf(ruta, correr)
    revisar_imagen(ruta, real)
    return real, 1


def imagen_a_pdf(ruta, destino, gris=False):
    """La foto como una hoja PDF: derecha según su EXIF, con lo transparente en blanco y, si se pidió, en gris.
    Así CUPS la trata como cualquier PDF: la ajusta a la hoja completa y la gira si viene acostada."""
    from PIL import Image, ImageOps   # Pillow: solo hace falta aquí
    Image.MAX_IMAGE_PIXELS = MAX_MEGAPIXELES * 1_000_000
    try:
        with Image.open(ruta) as original:
            im = ImageOps.exif_transpose(original)
            if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                im = im.convert("RGBA")
                fondo = Image.new("RGB", im.size, "white")
                fondo.paste(im, mask=im.getchannel("A"))
                im = fondo
            im = im.convert("L" if gris else "RGB")
            # tamaño de la página: que quepa en 8 × 10.5 pulgadas; CUPS la escala a la hoja de verdad
            ancho, alto = im.size
            lados = (10.5, 8.0) if ancho > alto else (8.0, 10.5)
            ppp = max(ancho / lados[0], alto / lados[1], 1.0)
            im.save(destino, "PDF", resolution=ppp, quality=92)
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise Rechazo("no pude abrir la imagen (¿está dañada?)") from e
    return destino


def pdf_con_ghostscript(ruta, destino, paginas="", gris=False, aplanar=False, correr=subprocess.run):
    """Copia del PDF hecha con Ghostscript: solo con esas páginas (si se dan), en escala de grises (si se pide) y,
    con `aplanar`, recortada a lo que se ve de cada página y con sus anotaciones (campos llenados, sellos, firmas)
    dibujadas en la página misma, sin contraseña de dueño: así se puede acomodar sin perder nada."""
    args = ["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite"]
    if gris:
        args += ["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray", "-dPassThroughJPEGImages=false",
                 "-dPassThroughJPXImages=false"]
    if aplanar:
        args += ["-dUseCropBox", "-dPreserveAnnots=false"]
    args += ["-dAutoRotatePages=/None", f"-sOutputFile={destino}"]
    if paginas:
        args.append(f"-sPageList={paginas}")
    que = "pasarse a blanco y negro" if gris else "prepararse para imprimir"
    try:
        r = correr(args + ["-f", ruta], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired as e:
        raise Rechazo(f"tardó demasiado en {que}") from e
    if r.returncode != 0 or not os.path.exists(destino) or os.path.getsize(destino) == 0:
        raise Rechazo("no pude pasarlo a blanco y negro" if gris else "no pude prepararlo para imprimir")
    return destino


def pdf_a_gris(ruta, destino, paginas="", correr=subprocess.run):
    """Copia del PDF en escala de grises (y solo con esas páginas, si se dan), con Ghostscript. Se hace aquí y
    no en CUPS para que la impresora reciba gris de verdad, sin depender de cómo interprete el «blanco y negro»."""
    return pdf_con_ghostscript(ruta, destino, paginas, gris=True, correr=correr)


def orientar(ruta, destino, orientacion, medidas):
    """Pone cada página del PDF, completa y centrada, en una hoja vertical de `medidas` (ancho, alto en puntos):
    «vertical», tal como se ve; «horizontal», girada un cuarto de vuelta a la izquierda (lo de arriba queda en la
    orilla izquierda de la hoja, como imprime cualquier impresora en horizontal). Las páginas salen ya del tamaño
    de la hoja y paradas, así CUPS ya no las gira."""
    from pypdf import PdfReader, PdfWriter, Transformation   # pypdf: solo hace falta aquí
    ancho, alto = (float(x) for x in medidas)
    try:
        fuente, escritor = PdfWriter(clone_from=PdfReader(ruta)), PdfWriter()
        for pagina in fuente.pages:
            pagina.transfer_rotation_to_content()       # lo que diga /Rotate, ya dentro del dibujo
            caja = pagina.cropbox
            x0, y0, w, h = float(caja.left), float(caja.bottom), float(caja.width), float(caja.height)
            if w <= 0 or h <= 0:
                raise Rechazo("una página del PDF no tiene tamaño")
            hoja = escritor.add_blank_page(ancho, alto)
            if orientacion == "horizontal":
                # se acomoda en la hoja acostada (alto × ancho) y luego se gira +90° para que quepa parada
                s = min(alto / w, ancho / h)
                t = (Transformation().translate(-x0, -y0).scale(s, s)
                     .translate((alto - w * s) / 2, (ancho - h * s) / 2).rotate(90).translate(ancho, 0))
            else:
                s = min(ancho / w, alto / h)
                t = (Transformation().translate(-x0, -y0).scale(s, s)
                     .translate((ancho - w * s) / 2, (alto - h * s) / 2))
            hoja.merge_transformed_page(pagina, t)
        with open(destino, "wb") as f:
            escritor.write(f)
    except Rechazo:
        raise
    except Exception as e:      # un PDF raro puede fallar de muchas formas dentro de pypdf: para la persona es lo mismo
        raise Rechazo("no pude acomodar las páginas en la hoja") from e
    return destino


def nombre_visible(nombre, por_omision="archivo", largo=60):
    """El nombre para los avisos: sin extensión, sin lo que va entre corchetes, sin caracteres de control,
    y recortado."""
    base = os.path.splitext(os.path.basename(str(nombre or "")))[0]
    base = re.sub(r"\[[^\]]*\]", " ", base)
    base = "".join(c if unicodedata.category(c)[0] != "C" else " " for c in base)
    base = re.sub(r"\s+", " ", base).strip(" .-_")
    if not base:
        return por_omision
    return base if len(base) <= largo else base[:largo - 1].rstrip() + "…"


def opciones_del_nombre(nombre):
    """Lo que va entre corchetes en el nombre: «Contrato [bn 2 copias].pdf» -> «bn 2 copias»."""
    return " ".join(re.findall(r"\[([^\]]*)\]", os.path.basename(str(nombre or ""))))


def pide_directo(texto):
    """«directo» entre los corchetes: se imprime sin tarjeta, porque quien lo dejó ya preguntó (el add-on Ventas
    Mercado Libre, cuando aprietas «Imprimir» en su chat)."""
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    return re.search(r"\bdirecto\b", t) is not None


def id_aviso(nombre):
    """Cómo se reconoce un archivo «directo» en los avisos de su estado, sin decir su nombre: los primeros 16
    caracteres del SHA-256 del nombre (en NFC, como lo guarda Nextcloud)."""
    nombre = unicodedata.normalize("NFC", os.path.basename(str(nombre or "")))
    return hashlib.sha256(nombre.encode("utf-8")).hexdigest()[:16]


def borrar(ruta):
    try:
        if ruta:
            os.remove(ruta)
    except FileNotFoundError:
        pass
