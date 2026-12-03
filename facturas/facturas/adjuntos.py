"""Qué trae un correo: posibles facturas (XML sueltos o dentro de un ZIP) y adjuntos peligrosos.

Los nombres de archivo que trae el correo nunca se usan para guardar nada (solo para el registro), y los ZIP
se abren en memoria, con límites de tamaño y de número de archivos. Los PDF se ignoran: el add-on genera
su propio PDF a partir del XML.

Un XML con contraseña dentro de un ZIP se intenta abrir con las claves que se pasen (tus RFC, completos y sin
homoclave: así lo mandan Telcel y BBVA). El cifrado de siempre (ZipCrypto) lo abre zipfile; el AES de WinZip,
pyzipper.
"""
import io
import zipfile
import zlib
from dataclasses import dataclass, field

try:
    import pyzipper
except ImportError:  # pragma: no cover - sin pyzipper solo se abre el cifrado de siempre
    pyzipper = None

from .cfdi import MAX_XML
from .nombres import desarmar

MAX_PARTE = 30 * 1024 * 1024      # un adjunto más grande no se abre
MAX_ZIP_TOTAL = 20 * 1024 * 1024  # suma de lo que se descomprime de un ZIP
MAX_ENTRADAS = 50

TIPOS_XML = {"application/xml", "text/xml"}
TIPOS_ZIP = {"application/zip", "application/x-zip-compressed", "application/x-zip"}
AES = 99   # método de las entradas con cifrado AES de WinZip
# Lo que puede pasar al leer una entrada (con una clave equivocada: RuntimeError, CRC o zlib)
ERRORES_ZIP = (zipfile.BadZipFile, RuntimeError, ValueError, OSError, EOFError, NotImplementedError, zlib.error)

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
    cerrados: int = 0                               # XML con contraseña que no se pudieron abrir


def extension(nombre):
    n = str(nombre or "").strip().lower().rstrip(". ")
    return n.rsplit(".", 1)[-1] if "." in n else ""


def _peligro(nombre, tipo=""):
    ext = extension(nombre)
    if ext in PELIGROSAS:
        return PELIGROSAS[ext]
    return TIPOS_PELIGROSOS.get(str(tipo or "").lower(), "")


def _variantes(claves):
    """Las claves como bytes; una con Ñ o & se prueba en UTF-8 y en Latin-1 (cada programa ZIP usa una)."""
    vistas = []
    for c in claves:
        for cod in ("utf-8", "latin-1"):
            b = str(c).encode(cod, "ignore")
            if b and b not in vistas:
                vistas.append(b)
    return vistas


def _leer(datos, zf, zi, claves):
    """(contenido, None) si se pudo leer la entrada, o (None, por qué no)."""
    if not zi.flag_bits & 0x1:
        try:
            with zf.open(zi) as f:
                return f.read(MAX_XML + 1), None   # por si el tamaño declarado miente
        except ERRORES_ZIP:
            return None, "no pude leer un XML del ZIP"
    aes = zi.compress_type == AES
    if aes and pyzipper is None:
        return None, "cifrado AES, no lo puedo leer"
    if not claves:
        return None, "no lo puedo leer"
    for clave in _variantes(claves):
        try:
            if aes:
                with pyzipper.AESZipFile(io.BytesIO(datos)) as za, za.open(zi.filename, pwd=clave) as f:
                    return f.read(MAX_XML + 1), None
            with zf.open(zi, pwd=clave) as f:
                return f.read(MAX_XML + 1), None   # hasta el final: ahí se revisa el CRC (o el HMAC en AES)
        except ERRORES_ZIP:
            continue
    return None, f"no abrió con tus RFC (cifrado {'AES' if aes else 'ZipCrypto'})"


def revisar_zip(datos, nombre_zip="archivo.zip", claves=()):
    """Los XML (y los peligros) de un ZIP. `claves`: contraseñas que se prueban si un XML viene cifrado."""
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
        if zi.file_size > MAX_XML:
            rev.notas.append("XML demasiado grande dentro de un ZIP")
            continue
        total += zi.file_size
        if total > MAX_ZIP_TOTAL:
            rev.notas.append("el ZIP descomprime demasiado; dejo de leerlo")
            break
        contenido, problema = _leer(datos, zf, zi, claves)
        if contenido is None:
            if zi.flag_bits & 0x1:
                problema = f"XML con contraseña dentro de {desarmar(nombre_zip, 40)}: {problema}"
                rev.cerrados += 1
            rev.notas.append(problema)
            continue
        if len(contenido) > MAX_XML:
            rev.notas.append("XML demasiado grande dentro de un ZIP")
            continue
        rev.xmls.append((f"{nombre_zip} → {nombre}", contenido))
    return rev


def revisar_correo(msg, claves=()):
    """Las posibles facturas y los adjuntos peligrosos de un correo (`claves`: para los ZIP con contraseña)."""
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
            z = revisar_zip(datos, nombre or "archivo.zip", claves)
            rev.xmls += z.xmls
            rev.peligrosos += z.peligrosos
            rev.notas += z.notas
            rev.cerrados += z.cerrados
    return rev
