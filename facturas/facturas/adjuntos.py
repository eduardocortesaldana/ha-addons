"""Qué trae un correo: posibles facturas (XML sueltos o dentro de un ZIP) y adjuntos peligrosos.

Los nombres de archivo que trae el correo nunca se usan para guardar nada (solo para el registro), y los ZIP
se abren en memoria, con límites de tamaño y de número de archivos. Los PDF se ignoran: el add-on genera
su propio PDF a partir del XML.
"""
import io
import zipfile
from dataclasses import dataclass, field

from .cfdi import MAX_XML
from .nombres import desarmar

MAX_PARTE = 30 * 1024 * 1024      # un adjunto más grande no se abre
MAX_ZIP_TOTAL = 20 * 1024 * 1024  # suma de lo que se descomprime de un ZIP
MAX_ENTRADAS = 50

TIPOS_XML = {"application/xml", "text/xml"}
TIPOS_ZIP = {"application/zip", "application/x-zip-compressed", "application/x-zip"}

# Programas, scripts, discos, accesos directos, páginas y documentos con macros: nada de esto es una factura
PELIGROSAS = {
    "exe": "programa de Windows", "scr": "programa de Windows", "com": "programa de Windows",
    "pif": "programa de Windows", "cpl": "programa de Windows", "msi": "instalador", "msp": "instalador",
    "msix": "instalador", "appx": "instalador", "bat": "script", "cmd": "script", "vbs": "script",
    "vbe": "script", "js": "script", "jse": "script", "wsf": "script", "wsh": "script", "ps1": "script",
    "psm1": "script", "hta": "aplicación HTML", "jar": "programa Java", "reg": "cambio al registro de Windows",
    "lnk": "acceso directo", "url": "acceso directo", "iso": "imagen de disco", "img": "imagen de disco",
    "vhd": "disco virtual", "vhdx": "disco virtual", "html": "página web", "htm": "página web",
    "shtml": "página web", "xhtml": "página web", "svg": "imagen con código", "chm": "ayuda compilada",
    "docm": "documento con macros", "xlsm": "hoja con macros", "pptm": "presentación con macros",
    "one": "nota de OneNote",
}
TIPOS_PELIGROSOS = {
    "application/x-msdownload": "programa de Windows", "application/x-msdos-program": "programa de Windows",
    "application/x-ms-installer": "instalador", "application/x-iso9660-image": "imagen de disco",
    "application/hta": "aplicación HTML", "application/javascript": "script", "text/javascript": "script",
    "application/x-javascript": "script", "image/svg+xml": "imagen con código", "text/html": "página web",
    "application/xhtml+xml": "página web",
}


@dataclass
class Revision:
    xmls: list = field(default_factory=list)        # (de dónde salió, bytes)
    peligrosos: list = field(default_factory=list)  # «factura[.]exe (programa de Windows)»
    notas: list = field(default_factory=list)       # cosas raras para el registro


def extension(nombre):
    n = str(nombre or "").strip().lower().rstrip(". ")
    return n.rsplit(".", 1)[-1] if "." in n else ""


def _peligro(nombre, tipo=""):
    ext = extension(nombre)
    if ext in PELIGROSAS:
        return PELIGROSAS[ext]
    return TIPOS_PELIGROSOS.get(str(tipo or "").lower(), "")


def revisar_zip(datos, nombre_zip="archivo.zip"):
    rev = Revision()
    try:
        zf = zipfile.ZipFile(io.BytesIO(datos))
        entradas = zf.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError):
        rev.notas.append(f"ZIP dañado o ilegible: {desarmar(nombre_zip)}")
        return rev
    if len(entradas) > MAX_ENTRADAS:
        rev.notas.append(f"ZIP con {len(entradas)} archivos; solo reviso {MAX_ENTRADAS}")
        entradas = entradas[:MAX_ENTRADAS]
    total = 0
    for zi in entradas:
        if zi.is_dir():
            continue
        nombre = zi.filename
        peligro = _peligro(nombre)
        if peligro:
            rev.peligrosos.append(f"{desarmar(nombre_zip, 40)} con {desarmar(nombre, 40)} ({peligro})")
            continue
        if extension(nombre) == "zip":
            rev.notas.append("ZIP dentro de otro ZIP: no lo abro")
            continue
        if extension(nombre) != "xml":
            continue
        if zi.flag_bits & 0x1:
            rev.notas.append(f"XML con contraseña dentro de {desarmar(nombre_zip, 40)}: no lo puedo leer")
            continue
        if zi.file_size > MAX_XML:
            rev.notas.append("XML demasiado grande dentro de un ZIP")
            continue
        total += zi.file_size
        if total > MAX_ZIP_TOTAL:
            rev.notas.append("el ZIP descomprime demasiado; dejo de leerlo")
            break
        try:
            with zf.open(zi) as f:
                contenido = f.read(MAX_XML + 1)   # por si el tamaño declarado miente
        except (zipfile.BadZipFile, RuntimeError, ValueError, OSError, NotImplementedError):
            rev.notas.append("no pude leer un XML del ZIP")
            continue
        if len(contenido) > MAX_XML:
            rev.notas.append("XML demasiado grande dentro de un ZIP")
            continue
        rev.xmls.append((f"{nombre_zip} → {nombre}", contenido))
    return rev


def revisar_correo(msg):
    """Las posibles facturas y los adjuntos peligrosos de un correo."""
    rev = Revision()
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        nombre = parte.get_filename() or ""
        tipo = parte.get_content_type()
        adjunto = bool(nombre) or parte.get_content_disposition() == "attachment"
        if not adjunto and tipo not in TIPOS_XML:
            continue   # el cuerpo del correo (texto o HTML)
        peligro = _peligro(nombre, tipo) if adjunto else ""
        if peligro:
            rev.peligrosos.append(f"{desarmar(nombre or tipo, 60)} ({peligro})")
            continue
        ext = extension(nombre)
        es_xml = ext == "xml" or (not ext and tipo in TIPOS_XML)
        es_zip = ext == "zip" or (not ext and tipo in TIPOS_ZIP)
        if not es_xml and not es_zip:
            continue
        try:
            datos = parte.get_payload(decode=True) or b""
        except Exception:  # noqa: BLE001
            rev.notas.append("un adjunto no se pudo decodificar")
            continue
        if len(datos) > MAX_PARTE:
            rev.notas.append(f"adjunto demasiado grande: {desarmar(nombre, 40)}")
            continue
        if es_xml:
            if len(datos) <= MAX_XML:
                rev.xmls.append((nombre or "XML sin nombre", datos))
            else:
                rev.notas.append(f"XML demasiado grande: {desarmar(nombre, 40)}")
        else:
            z = revisar_zip(datos, nombre or "archivo.zip")
            rev.xmls += z.xmls
            rev.peligrosos += z.peligrosos
            rev.notas += z.notas
    return rev
