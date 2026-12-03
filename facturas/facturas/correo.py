"""Lectura de correo por IMAP, siempre en solo lectura: abre las carpetas con EXAMINE (solo lectura) y baja
los correos con BODY.PEEK, así que no marca nada como leído. Este módulo no tiene ninguna función para
mandar, mover ni borrar correos."""
import base64
import email
import email.policy
import imaplib
import re
import ssl
from email.utils import parsedate_to_datetime

_MESES_IMAP = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MAX_CORREO = 30 * 1024 * 1024

# Carpetas que no se revisan: enviados, papelera, spam, borradores y la bandeja de salida
_BANDERAS_FUERA = {"\\noselect", "\\nonexistent", "\\sent", "\\trash", "\\junk", "\\drafts"}
_NOMBRES_FUERA = {"sent", "sent items", "sent messages", "sent mail", "enviados", "elementos enviados",
                  "correo enviado", "trash", "deleted items", "deleted messages", "papelera", "elementos eliminados",
                  "junk", "junk e-mail", "junk email", "spam", "correo no deseado", "drafts", "borradores",
                  "outbox", "bandeja de salida"}
_LISTA = re.compile(r'^\((?P<banderas>[^)]*)\)\s+(?P<sep>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<nombre>.+)$', re.I)


def _cadena_imap(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def utf7_imap(texto):
    """Nombre de carpeta IMAP (UTF-7 modificado, RFC 3501) a texto: «Telefon&AO0-a» -> «Telefonía»."""
    def _uno(m):
        trozo = m.group(1)
        if trozo == "":
            return "&"
        b = trozo.replace(",", "/")
        b += "=" * (-len(b) % 4)
        try:
            return base64.b64decode(b).decode("utf-16-be")
        except Exception:  # noqa: BLE001
            return m.group(0)
    return re.sub(r"&([A-Za-z0-9+,]*)-", _uno, texto)


def _desentrecomillar(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return re.sub(r'\\(.)', r'\1', s[1:-1])
    return s


def carpetas_de_lista(respuesta):
    """[(nombre crudo para SELECT, nombre legible)] a partir de la respuesta de LIST, sin las de fuera."""
    lineas = []
    for item in respuesta or []:
        if isinstance(item, tuple):   # nombre como literal: (b'(\\Flags) "/" {12}', b'Nombre')
            lineas.append(item[0].decode("utf-8", "replace").rsplit("{", 1)[0] + '"'
                          + item[1].decode("utf-8", "replace").replace("\\", "\\\\").replace('"', '\\"') + '"')
        elif isinstance(item, bytes):
            lineas.append(item.decode("utf-8", "replace"))
    salida = []
    for linea in lineas:
        m = _LISTA.match(linea.strip())
        if not m:
            continue
        banderas = {b.lower() for b in m.group("banderas").split()}
        if banderas & _BANDERAS_FUERA:
            continue
        crudo = _desentrecomillar(m.group("nombre"))
        sep = _desentrecomillar(m.group("sep")) if m.group("sep").upper() != "NIL" else ""
        legible = utf7_imap(crudo)
        ultimo = legible.rsplit(sep, 1)[-1] if sep else legible
        if ultimo.strip().lower() in _NOMBRES_FUERA:
            continue
        salida.append((crudo, legible.replace(sep, "/") if sep and sep != "/" else legible))
    return salida


class Lector:
    """Uso: with Lector(buzon) as lec: for crudo, nombre in lec.carpetas(): ..."""

    def __init__(self, buzon):
        self.buzon = buzon
        self.m = None

    def __enter__(self):
        b = self.buzon
        self.m = imaplib.IMAP4_SSL(b.servidor, b.puerto, ssl_context=ssl.create_default_context(), timeout=60)
        try:
            self.m.login(b.usuario, b.clave)
        except imaplib.IMAP4.error as e:
            raise RuntimeError(f"El buzón {b.usuario} rechazó la contraseña: {e}") from e
        return self

    def __exit__(self, *exc):
        try:
            self.m.logout()
        except Exception:  # noqa: BLE001
            pass

    def carpetas(self):
        """Las carpetas a revisar: las que diga la opción `carpetas` del buzón o, si dice «*», todas."""
        typ, data = self.m.list()
        if typ != "OK":
            raise RuntimeError(f"No pude listar las carpetas de {self.buzon.usuario}")
        todas = carpetas_de_lista(data)
        if not self.buzon.carpetas:
            return todas
        pedidas = {c.strip().lower() for c in self.buzon.carpetas}
        elegidas = [(c, n) for c, n in todas if n.lower() in pedidas]
        faltan = pedidas - {n.lower() for _, n in elegidas}
        if faltan:
            raise RuntimeError(f"En {self.buzon.usuario} no existen las carpetas: {', '.join(sorted(faltan))}")
        return elegidas

    def abrir(self, crudo):
        """Abre una carpeta en solo lectura; devuelve (uidvalidity, uidnext)."""
        typ, _ = self.m.select(_cadena_imap(crudo), readonly=True)
        if typ != "OK":
            raise RuntimeError(f"No pude abrir la carpeta {crudo}")
        uv = int((self.m.untagged_responses.get("UIDVALIDITY") or [b"0"])[0])
        un = int((self.m.untagged_responses.get("UIDNEXT") or [b"0"])[0])
        if not un:
            typ, data = self.m.uid("SEARCH", "ALL")
            un = max((int(x) for x in (data[0] or b"").split()), default=0) + 1
        return uv, un

    def buscar(self, desde_uid=None, desde_fecha=None):
        crit = []
        if desde_uid:
            crit += ["UID", f"{desde_uid}:*"]
        if desde_fecha:
            crit += ["SINCE", f"{desde_fecha.day:02d}-{_MESES_IMAP[desde_fecha.month - 1]}-{desde_fecha.year}"]
        typ, data = self.m.uid("SEARCH", *(crit or ["ALL"]))
        if typ != "OK":
            raise RuntimeError(f"La búsqueda falló: {data}")
        uids = [int(x) for x in (data[0] or b"").split()]
        # «UID n:*» siempre devuelve al menos el último correo aunque sea anterior a n
        return sorted(u for u in uids if not desde_uid or u >= desde_uid)

    def traer(self, uid):
        """El correo, sin marcarlo como leído; None si es demasiado grande o ya no está."""
        typ, data = self.m.uid("FETCH", str(uid), "(RFC822.SIZE)")
        m = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(x if isinstance(x, bytes) else b"" for x in data or []))
        if m and int(m.group(1)) > MAX_CORREO:
            return None
        typ, data = self.m.uid("FETCH", str(uid), "(BODY.PEEK[])")
        for item in data or []:
            if isinstance(item, tuple):
                return email.message_from_bytes(item[1], policy=email.policy.default)
        return None


def fecha(msg, zona):
    try:
        return parsedate_to_datetime(msg["Date"]).astimezone(zona)
    except (TypeError, ValueError):
        return None


def remitente(msg):
    return str(msg.get("From") or "")
