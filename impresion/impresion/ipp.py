"""IPP mínimo: lo justo para preguntarle al CUPS de adentro del add-on (por su socket) cómo va un trabajo y
cómo está la impresora, y para preguntarle a la impresora misma si responde. Codifica peticiones sencillas
y decodifica las respuestas; no manda documentos (eso lo hace `lp`)."""
import http.client
import socket
import struct
from urllib.parse import urlsplit

# Grupos
OPERACION, TRABAJO, FIN, IMPRESORA, NO_SOPORTADO = 0x01, 0x02, 0x03, 0x04, 0x05
# Operaciones
CANCEL_JOB = 0x0008
GET_JOB_ATTRIBUTES = 0x0009
GET_PRINTER_ATTRIBUTES = 0x000B
# Tipos de valor que se usan al pedir
ENTERO, BOOLEANO, ENUM = 0x21, 0x22, 0x23
NOMBRE, PALABRA, URI, CHARSET, IDIOMA = 0x42, 0x44, 0x45, 0x47, 0x48

ESTADOS_TRABAJO = {3: "pendiente", 4: "retenido", 5: "imprimiendo", 6: "detenido", 7: "cancelado",
                   8: "abortado", 9: "terminado"}
ESTADOS_IMPRESORA = {3: "lista", 4: "imprimiendo", 5: "detenida"}


class ErrorIpp(RuntimeError):
    pass


def _atributo(etiqueta, nombre, valor):
    if isinstance(valor, str):
        valor = valor.encode("utf-8")
    n = nombre.encode("ascii")
    return bytes([etiqueta]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(valor)) + valor


def _valores(etiqueta, nombre, valores):
    return b"".join(_atributo(etiqueta, nombre if i == 0 else "", v) for i, v in enumerate(valores))


def peticion(operacion, atributos, id_peticion=1, version=(2, 0)):
    """atributos: [(etiqueta, nombre, valor o lista de valores)] del grupo de operación, después del charset
    y el idioma. Los enteros se pasan como int."""
    cuerpo = bytes(version) + struct.pack(">HI", operacion, id_peticion) + bytes([OPERACION])
    cuerpo += _atributo(CHARSET, "attributes-charset", "utf-8")
    cuerpo += _atributo(IDIOMA, "attributes-natural-language", "en")
    for etiqueta, nombre, valor in atributos:
        lista = valor if isinstance(valor, (list, tuple)) else [valor]
        lista = [struct.pack(">i", v) if isinstance(v, int) and not isinstance(v, bool) else
                 (b"\x01" if v is True else b"\x00" if v is False else v) for v in lista]
        cuerpo += _valores(etiqueta, nombre, lista)
    return cuerpo + bytes([FIN])


def _texto(b):
    return b.decode("utf-8", "replace")


def _valor(etiqueta, b):
    if etiqueta in (ENTERO, ENUM) and len(b) == 4:
        return struct.unpack(">i", b)[0]
    if etiqueta == BOOLEANO and len(b) == 1:
        return b != b"\x00"
    if etiqueta == 0x32 and len(b) == 9:                  # resolución
        return struct.unpack(">iib", b)
    if etiqueta == 0x33 and len(b) == 8:                  # rango de enteros
        return struct.unpack(">ii", b)
    if etiqueta in (0x35, 0x36) and len(b) >= 4:          # texto o nombre con idioma
        n = struct.unpack(">H", b[:2])[0]
        m = struct.unpack(">H", b[2 + n:4 + n])[0] if len(b) >= 4 + n else 0
        return _texto(b[4 + n:4 + n + m])
    if 0x40 <= etiqueta <= 0x5F:
        return _texto(b)
    if 0x10 <= etiqueta <= 0x1F:                          # sin valor, desconocido, no soportado
        return None
    return bytes(b)                                        # octetos, fecha y lo demás, tal cual


def respuesta(datos):
    """(código de estado, [(grupo, {nombre: [valores]})]). Las colecciones quedan como diccionarios."""
    if len(datos) < 8:
        raise ErrorIpp("respuesta IPP demasiado corta")
    estado = struct.unpack(">H", datos[2:4])[0]
    grupos, pos, actual, ultimo = [], 8, None, None
    pila = []   # colecciones abiertas: [(dict, nombre del miembro pendiente)]

    def leer():
        nonlocal pos
        n = struct.unpack(">H", datos[pos:pos + 2])[0]
        pos += 2
        v = datos[pos:pos + n]
        if len(v) != n:
            raise ErrorIpp("respuesta IPP cortada")
        pos += n
        return v

    while pos < len(datos):
        etiqueta = datos[pos]
        pos += 1
        if etiqueta == FIN:
            break
        if etiqueta < 0x10:                                # empieza un grupo
            actual = {}
            grupos.append((etiqueta, actual))
            ultimo = None
            continue
        nombre = _texto(leer())
        crudo = leer()
        if actual is None:
            raise ErrorIpp("atributo fuera de un grupo")
        if pila:                                           # dentro de una colección
            col, miembro = pila[-1]
            if etiqueta == 0x4A:                           # nombre del siguiente miembro
                pila[-1] = (col, _texto(crudo))
            elif etiqueta == 0x37:                         # termina la colección
                pila.pop()
            elif etiqueta == 0x34:                         # colección dentro de colección
                nueva = {}
                col.setdefault(miembro, []).append(nueva)
                pila.append((nueva, None))
            elif miembro is not None:
                col.setdefault(miembro, []).append(_valor(etiqueta, crudo))
            continue
        if nombre:
            ultimo = nombre
        if ultimo is None:
            raise ErrorIpp("valor adicional sin atributo")
        if etiqueta == 0x34:
            nueva = {}
            actual.setdefault(ultimo, []).append(nueva)
            pila.append((nueva, None))
        else:
            actual.setdefault(ultimo, []).append(_valor(etiqueta, crudo))
    return estado, grupos


def grupo(grupos, cual):
    """El primer grupo de ese tipo (TRABAJO, IMPRESORA…), o {}."""
    for etiqueta, attrs in grupos:
        if etiqueta == cual:
            return attrs
    return {}


def uno(attrs, nombre, por_omision=None):
    v = attrs.get(nombre)
    return v[0] if v else por_omision


class _ConexionUnix(http.client.HTTPConnection):
    def __init__(self, ruta, timeout):
        super().__init__("localhost", timeout=timeout)
        self._ruta = ruta

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._ruta)
        self.sock = s


class Cliente:
    """Habla IPP por un socket local de CUPS (`socket_cups`) o con una dirección ipp://equipo:puerto/ruta."""

    def __init__(self, socket_cups=None, uri=None, timeout=15):
        if not socket_cups and not uri:
            raise ValueError("falta socket_cups o uri")
        self.socket_cups = socket_cups
        self.timeout = timeout
        self.equipo = self.puerto = None
        self.ruta = "/"
        if uri:
            u = urlsplit(uri)
            if u.scheme not in ("ipp", "http"):
                raise ValueError(f"solo ipp:// o http://: {uri}")
            self.equipo, self.puerto, self.ruta = u.hostname, u.port or 631, u.path or "/"

    def _conexion(self):
        if self.socket_cups:
            return _ConexionUnix(self.socket_cups, self.timeout)
        return http.client.HTTPConnection(self.equipo, self.puerto, timeout=self.timeout)

    def pedir(self, operacion, atributos, ruta=None):
        c = self._conexion()
        try:
            c.request("POST", ruta or self.ruta, body=peticion(operacion, atributos),
                      headers={"Content-Type": "application/ipp"})
            r = c.getresponse()
            datos = r.read()
            if r.status != 200:
                raise ErrorIpp(f"HTTP {r.status} al pedir la operación 0x{operacion:04X}")
            return respuesta(datos)
        except (OSError, http.client.HTTPException) as e:
            raise ErrorIpp(str(e) or e.__class__.__name__) from e
        finally:
            c.close()

    def obtener(self, ruta):
        """GET sencillo (por ejemplo el PPD de una cola: /printers/casa.ppd). Devuelve bytes o None si no está."""
        c = self._conexion()
        try:
            c.request("GET", ruta)
            r = c.getresponse()
            datos = r.read()
            return datos if r.status == 200 else None
        except (OSError, http.client.HTTPException) as e:
            raise ErrorIpp(str(e) or e.__class__.__name__) from e
        finally:
            c.close()
