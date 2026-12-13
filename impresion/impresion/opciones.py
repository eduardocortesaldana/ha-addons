"""Las opciones de impresión (color, caras, copias, páginas, papel, orientación y calidad) y lo que se entiende del
texto que acompaña al archivo (el comentario en Telegram, o lo que va entre corchetes en el nombre en Nextcloud).
Reglas fijas, sin IA; lo que no entiende lo ignora: la tarjeta de botones enseña cómo quedó todo antes de imprimir."""
import math
import re
import unicodedata
from dataclasses import asdict, dataclass, fields, replace

PAPELES = {   # opción -> (nombre en los avisos, tamaño IPP de la Brother)
    "carta": ("carta", "na_letter_8.5x11in"),
    "oficio": ("oficio", "na_oficio_8.5x13.4in"),
    "a4": ("A4", "iso_a4_210x297mm"),
    "legal": ("legal", "na_legal_8.5x14in"),
}
MEDIDAS = {   # opción -> (ancho, alto) de la hoja vertical, en puntos (1/72 de pulgada)
    "carta": (612.0, 792.0),
    "oficio": (612.0, 964.8),
    "a4": (595.28, 841.89),
    "legal": (612.0, 1008.0),
}
CARAS = {"una": "one-sided", "larga": "two-sided-long-edge", "corta": "two-sided-short-edge"}
ORIENTACIONES = ("auto", "vertical", "horizontal")
NUMEROS = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
           "ocho": 8, "nueve": 9, "diez": 10}
MAX_COPIAS = 99


class ErrorOpciones(ValueError):
    """Algo que sí se entendió pero no se puede hacer (por ejemplo, la página 9 de un PDF de 5)."""


@dataclass(frozen=True)
class Opciones:
    color: str = "color"          # "color" o "bn"
    caras: str = "una"            # "una", "larga" o "corta"
    copias: int = 1
    paginas: str = ""             # "" = todas; si no, por ejemplo "1-3,5"
    papel: str = "carta"
    calidad_alta: bool = False
    orientacion: str = "auto"     # "auto" (CUPS gira lo acostado para llenar la hoja), "vertical" u "horizontal"

    def para_cups(self, es_imagen=False):
        """Opciones de `lp` (-o) sin las copias, que van aparte (-n)."""
        o = {"media": PAPELES[self.papel][1], "sides": CARAS[self.caras],
             "print-color-mode": "monochrome" if self.color == "bn" else "color"}
        if self.paginas and not es_imagen:
            o["page-ranges"] = self.paginas
        if self.calidad_alta:
            o["print-quality"] = "5"
        if es_imagen:
            o["print-scaling"] = "fit"   # la foto completa en la hoja, sin recortarla
        return o

    def a_dict(self):
        return asdict(self)

    @classmethod
    def de_dict(cls, d, base=None):
        """Desde lo guardado; lo que falte o no tenga sentido se toma de `base`."""
        base = base or cls()
        limpio = {f.name: d[f.name] for f in fields(cls) if isinstance(d, dict) and f.name in d}
        o = replace(base, **limpio)
        if o.color not in ("color", "bn"):
            o = replace(o, color=base.color)
        if o.caras not in CARAS:
            o = replace(o, caras=base.caras)
        if o.papel not in PAPELES:
            o = replace(o, papel=base.papel)
        if o.orientacion not in ORIENTACIONES:
            o = replace(o, orientacion=base.orientacion)
        if not isinstance(o.copias, int) or not 1 <= o.copias <= MAX_COPIAS:
            o = replace(o, copias=1)
        return o


def _normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9/,\-–—\s]", " ", t).replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", t).strip()


def _numero(palabra):
    return int(palabra) if palabra.isdigit() else NUMEROS.get(palabra)


_NUM = r"(\d{1,3}|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)"
_COPIAS = [re.compile(rf"\b{_NUM}\s*(?:copias?|veces|juegos?|tantos)\b"),
           re.compile(r"\b(?:copias?|juegos?)\s*:?\s*(\d{1,3})\b"),
           re.compile(r"(?:^|\s)x\s*(\d{1,3})\b"),
           re.compile(r"\b(\d{1,3})\s*x(?:\s|$)")]
_PAGINAS = re.compile(r"\b(?:pags?|paginas?|pag|hojas?|p)\s*:?\s*"
                      r"(\d+(?:\s*(?:-|a|al|y|,)\s*\d+)*)")
_DE_LA_A_LA = re.compile(r"\bde la (\d+) a la (\d+)\b")
_BN = re.compile(r"\b(?:b\s*/\s*n|b\s+n|byn|bn|blanco y negro|blanco negro|negro|grises|gris|escala de grises|"
                 r"monocromo|monocromatico|sin color)\b")
_COLOR = re.compile(r"\b(?:a color|en color|color|colores|a colores)\b")
_DOBLE = re.compile(r"\b(?:doble cara|doble lado|doble faz|a doble cara|ambas caras|ambos lados|dos caras|"
                    r"dos lados|duplex|frente y vuelta|frente y reverso|por los dos lados|doble)\b")
_CORTO = re.compile(r"\b(?:borde corto|lado corto|vuelta corta|volteo corto)\b")
_UNA = re.compile(r"\b(?:una cara|una sola cara|un lado|un solo lado|sencillo|simple|sin doble cara)\b")
_PAPEL = re.compile(r"\b(?:papel|tamano|hojas?|en) (?:tamano )?(carta|oficio|a4|legal)\b")
_HORIZONTAL = re.compile(r"\b(?:horizontal|horizontalmente|apaisad[oa]|landscape)\b")
_VERTICAL = re.compile(r"\b(?:vertical|verticalmente|portrait)\b")
_CALIDAD = re.compile(r"\b(?:calidad alta|alta calidad|mejor calidad|calidad maxima|maxima calidad)\b")


def _rango(texto):
    """«1 a 3 y 5» -> «1-3,5»; ErrorOpciones si un tramo está al revés o empieza en 0."""
    t = re.sub(r"\s*(?:\ba\b|\bal\b|-)\s*", "-", texto)
    t = re.sub(r"\s*(?:\by\b|,)\s*", ",", t)
    t = re.sub(r"\s+", ",", t.strip(" ,-"))
    tramos = [x for x in t.split(",") if x]
    limpio = []
    for x in tramos:
        partes = x.split("-")
        if len(partes) > 2 or not all(p.isdigit() for p in partes):
            raise ErrorOpciones(f"no entendí las páginas «{texto}»")
        a, b = int(partes[0]), int(partes[-1])
        if a < 1 or b < a:
            raise ErrorOpciones(f"las páginas «{x}» no tienen sentido")
        limpio.append(f"{a}-{b}" if b != a else str(a))
    return ",".join(limpio)


def interpretar(texto, base=None):
    """Opciones a partir del texto, sobre las de `base` (las de la configuración)."""
    o = base or Opciones()
    t = _normalizar(texto)
    if not t:
        return o
    cambios = {}
    for patron in _COPIAS:
        m = patron.search(t)
        if m:
            n = _numero(m.group(1))
            if n is not None:
                if not 1 <= n <= MAX_COPIAS:
                    raise ErrorOpciones(f"{n} copias es demasiado (máximo {MAX_COPIAS})")
                cambios["copias"] = n
                t = t[:m.start()] + " " + t[m.end():]   # que el número no se lea también como página
                break
    m = _DE_LA_A_LA.search(t)
    if m:
        cambios["paginas"] = _rango(f"{m.group(1)}-{m.group(2)}")
    else:
        m = _PAGINAS.search(t)
        if m:
            cambios["paginas"] = _rango(m.group(1))
    if _BN.search(t):
        cambios["color"] = "bn"
    elif _COLOR.search(t):
        cambios["color"] = "color"
    if _UNA.search(t):
        cambios["caras"] = "una"
    elif _CORTO.search(t):
        cambios["caras"] = "corta"
    elif _DOBLE.search(t):
        cambios["caras"] = "larga"
    # «Carta poder» u «Oficio del SAT» son documentos, no tamaños: el papel solo cuenta si se dice como papel
    m = _PAPEL.search(t)
    if m:
        cambios["papel"] = m.group(1)
    elif re.search(r"\ba4\b", t):
        cambios["papel"] = "a4"
    if _CALIDAD.search(t):
        cambios["calidad_alta"] = True
    if _HORIZONTAL.search(t):
        cambios["orientacion"] = "horizontal"
    elif _VERTICAL.search(t):
        cambios["orientacion"] = "vertical"
    o = replace(o, **cambios)
    return con_orientacion(o, o.orientacion)


def con_orientacion(o, orientacion):
    """Cambia la orientación. Acostada, la doble cara voltea por el lado corto de la hoja, que es como se pasan
    las páginas de un documento horizontal; al dejar de ser horizontal regresa al lado largo."""
    caras = o.caras
    if orientacion == "horizontal" and caras == "larga":
        caras = "corta"
    elif orientacion != "horizontal" and o.orientacion == "horizontal" and caras == "corta":
        caras = "larga"
    return replace(o, orientacion=orientacion, caras=caras)


def rango_escrito(texto):
    """Las páginas que alguien escribe («1-3, 5», «2 a 4 y 7», «págs 1-2») como «1-3,5». ErrorOpciones si no se
    entiende."""
    t = _normalizar(texto)
    t = re.sub(r"^(?:(?:solo|nada mas|las?|paginas?|pags?|pag|hojas?|p)\b\s*:?\s*)+", "", t)
    palabras = set(re.findall(r"[a-z]+", t))
    if not re.search(r"\d", t) or palabras - {"a", "al", "y"}:
        raise ErrorOpciones(f"no entendí las páginas «{str(texto).strip()[:30]}»")
    return _rango(t)


def hojas(o, por_copia, es_imagen=False):
    """Hojas de papel que se van a usar (a doble cara, cada copia empieza en hoja nueva)."""
    por_hoja = 2 if (o.caras != "una" and not es_imagen) else 1
    return math.ceil(por_copia / por_hoja) * o.copias


def paginas_elegidas(rango, total):
    """Cuántas páginas salen de un documento de `total` páginas con el rango dado ("" = todas)."""
    if not rango:
        return total
    cuenta = set()
    for tramo in rango.split(","):
        a, _, b = tramo.partition("-")
        a, b = int(a), int(b or a)
        if a > total:
            raise ErrorOpciones(f"pediste la página {a} y el documento tiene {total}")
        cuenta.update(range(a, min(b, total) + 1))
    return len(cuenta)


def resumen(o, paginas, total_doc=None, es_imagen=False, base=None):
    """«3 págs · blanco y negro · doble cara · horizontal · 2 copias» (la orientación, el papel y la calidad solo si
    no son los de siempre)."""
    partes = []
    if es_imagen:
        partes.append("1 hoja")
    elif o.paginas and total_doc:
        partes.append(f"págs {o.paginas.replace(',', ', ')} de {total_doc}")
    else:
        partes.append(f"{paginas} pág" + ("s" if paginas != 1 else ""))
    partes.append("blanco y negro" if o.color == "bn" else "color")
    if not es_imagen or o.caras != "una":
        partes.append({"una": "una cara", "larga": "doble cara",
                       "corta": "doble cara (vuelta por el lado corto)"}[o.caras])
    if o.orientacion != "auto":
        partes.append(o.orientacion)
    if o.copias > 1:
        partes.append(f"{o.copias} copias")
    if base is None or o.papel != base.papel:
        partes.append(f"papel {PAPELES[o.papel][0]}")
    if o.calidad_alta:
        partes.append("calidad alta")
    return " · ".join(partes)
