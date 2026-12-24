"""Las piezas en físico (filtros, sacos…) que comparten varias publicaciones. Mercado Libre lleva el stock de cada
publicación por separado: vender un kit de 6 no le descuenta nada a la publicación del filtro suelto. Aquí se lleva
la cuenta por pieza: qué usa cada publicación (su «receta»: el kit de 6 usa 6 de polipropileno), cuántas piezas
quedan en físico y qué tanto ofrecen las publicaciones.

La receta sale del título de la publicación (el nombre de la pieza y, si dice «Kit 3», «Pack de 6» o «3 piezas», la
cantidad) y se puede corregir a mano. Todo esto es texto y cuentas: aquí no se le pide nada a Mercado Libre."""
import re
import unicodedata

from . import textos

MAX_CANTIDAD = 999999
MAX_LISTA = 40                 # publicaciones que caben en la respuesta de /piezas
_JUEGO = r"(?:kit|pack|paquete|set|caja|combo|juego|lote)"
_UNIDAD = r"(?:piezas?|pzas?|pz|unidades|filtros|cartuchos|repuestos|sacos|bolsas|packs?|kits?)"
# un número que es una medida («10 pulgadas», «5 micras», «2.5x10», «20 kg») no dice cuántas piezas trae
_NO_MEDIDA = (r"(?!\s*(?:pulgadas?|pulg|in|cm|mm|micras?|micrones|kg|kgs|g|gr|grs|lb|lbs|l|lt|lts|litros?|ml|gpm|x)\b"
              r"|\.\d)")
# «Kit 3 …», «Pack de 6 …» | «3 piezas», «6 filtros»
_CANTIDAD = re.compile(rf"\b{_JUEGO}\s+(?:de\s+|con\s+)?(\d{{1,3}})\b{_NO_MEDIDA}"
                       rf"|(?<!\.)(?<!x\s)\b(\d{{1,3}})\s*{_UNIDAD}\b")
_NOMBRE = re.compile(r"[a-z0-9]+(?: [a-z0-9]+){0,3}")
_RESERVADAS = {"min", "minimo", "borrar", "quitar", "nada", "auto"}
_PIEZA = [(re.compile(r"(.+?) m[ií]n(?:imo)? (\d{1,6})", re.IGNORECASE), "minimo"),
          (re.compile(r"(.+?) (?:borrar|quitar)()", re.IGNORECASE), "borrar"),
          (re.compile(r"(.+?) ?([+-] ?\d{1,6})"), "sumar"),
          (re.compile(r"(.+?) (\d{1,6})"), "fijar")]
_PIEZA_AL_REVES = [(re.compile(r"([+-] ?\d{1,6}) (.+)"), "sumar"), (re.compile(r"(\d{1,6}) (.+)"), "fijar")]
EJEMPLOS = ("/piezas polipropileno 40 (las que tienes para vender)\n"
            "/piezas polipropileno +50 (llegaron 50)\n"
            "/piezas polipropileno -2 (vendiste 2 por fuera)\n"
            "/piezas polipropileno min 15 (avísame con 15 o menos)\n"
            "/piezas polipropileno borrar (ya no la lleves)")
EJEMPLOS_RECETA = ("/receta 3 6 polipropileno\n"
                   "/receta 3 1 polipropileno + 1 carbon\n"
                   "/receta 3 nada (esa publicación no usa piezas)\n"
                   "/receta 3 auto (otra vez lo que diga su título)")


class ErrorPiezas(ValueError):
    """Algo que escribiste no se entiende o no se puede; el texto es para ti (va de respuesta en el bot)."""


def normal(texto):
    """En minúsculas, sin acentos y sin signos: «Carbón  Activado, 2.5x10» -> «carbon activado 2.5x10»."""
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.]+", " ", t)).strip()


def clave_de(nombre):
    """El nombre de una pieza como se guarda y como se busca en los títulos; ErrorPiezas si no sirve de nombre."""
    clave = re.sub(r"\s+", " ", normal(nombre).replace(".", " ")).strip()
    if not _NOMBRE.fullmatch(clave) or not 2 <= len(clave) <= 30 or clave.replace(" ", "").isdigit():
        raise ErrorPiezas("El nombre de la pieza va con letras (hasta cuatro palabras), por ejemplo: polipropileno, "
                          "carbon, plisado, sal.")
    if clave in _RESERVADAS:
        raise ErrorPiezas(f"«{clave}» no sirve como nombre de pieza.")
    return clave


def _visible(nombre):
    """El nombre de la pieza como lo escribiste (con sus acentos), en minúsculas y sin signos."""
    return re.sub(r"\s+", " ", re.sub(r"[\W_]+", " ", str(nombre))).strip().lower()[:30]


# ---------------------------------------------------------------------- la receta que sale del título
def _cantidades(trozo):
    """[(dónde, cuántas)]: lo que en ese trozo del título dice cuántas piezas trae."""
    vistas = {}
    for m in _CANTIDAD.finditer(trozo):
        grupo = 1 if m.group(1) else 2
        if int(m.group(grupo)) >= 1:
            vistas[m.start(grupo)] = int(m.group(grupo))
    return sorted(vistas.items())


def _palabra(w):
    """Una palabra del nombre de la pieza, en singular o en plural («plisado» o «plisados», «micras» o «micra»)."""
    if not w.isalpha():
        return re.escape(w)
    raices = {w}
    if len(w) > 3 and w.endswith("s"):
        raices.add(w[:-1])
        if w.endswith("es") and len(w) > 4:
            raices.add(w[:-2])
    return "(?:" + "|".join(sorted(raices, key=lambda r: (-len(r), r))) + ")(?:s|es)?"


def _nombradas(trozo, claves):
    """[(dónde, pieza)]: las piezas que nombra ese trozo, una vez cada una. Si un nombre va dentro de otro más largo
    («plisado» en «plisado 5 micras»), gana el largo."""
    halladas = []
    for clave in sorted(claves, key=lambda c: (-len(c), c)):
        for m in re.finditer(r"\b" + " ".join(_palabra(w) for w in clave.split()) + r"\b", trozo):
            if not any(a < m.end() and m.start() < b for a, b, _ in halladas):
                halladas.append((m.start(), m.end(), clave))
                break
    return sorted((a, clave) for a, _, clave in halladas)


def receta_del_titulo(titulo, claves):
    """Qué piezas usa una publicación según su título: {pieza: cuántas}, o {} si no nombra ninguna. Cada trozo
    separado por «+» se ve aparte («Filtro Polipropileno + Filtro Carbón» usa una de cada una). La cantidad es la
    que va antes de la pieza («Kit 3 Filtros Polipropileno») o, si el título la pone después, la que le sigue
    («Polipropileno 3 Piezas»). Si el título trae una sola cantidad para varias piezas distintas, se reparte: «Kit
    2 Filtros: Polipropileno + Carbón» es una de cada una y «Kit 6 Filtros Polipropileno Y Carbón», tres y tres."""
    receta, todas, juntas = {}, [], 0
    for trozo in str(titulo or "").split("+"):
        trozo = normal(trozo)
        cantidades = _cantidades(trozo)
        todas += [n for _, n in cantidades]
        piezas = _nombradas(trozo, claves)
        if not piezas:
            continue
        juntas = max(juntas, len(piezas))
        antes = bool(cantidades) and cantidades[0][0] < piezas[0][0]
        for donde, clave in piezas:
            if not cantidades:
                n = 1
            elif antes:
                n = ([c for d, c in cantidades if d < donde] or [cantidades[0][1]])[-1]
            else:
                n = ([c for d, c in cantidades if d > donde] or [cantidades[-1][1]])[0]
            receta[clave] = receta.get(clave, 0) + n
    if len(todas) == 1 and len(receta) >= 2:
        if todas[0] == len(receta):
            return dict.fromkeys(receta, 1)
        if juntas == len(receta) and todas[0] % len(receta) == 0:       # todas en el mismo trozo: a partes iguales
            return dict.fromkeys(receta, todas[0] // len(receta))
    return receta


def sin_reconocer(titulo, claves):
    """Los trozos del título (separados por «+») que no nombran ninguna pieza, cuando otros sí: ahí puede faltar
    algo en la receta («Kit PP + Carbón» con la pieza «polipropileno»)."""
    trozos = [t for t in str(titulo or "").split("+") if normal(t)]
    sin = [textos.limpiar(t, 40) for t in trozos if not _nombradas(normal(t), claves)]
    return sin if len(sin) < len(trozos) else []


# ---------------------------------------------------------------------- lo que escribes en el bot
def leer_pieza(texto):
    """Lo que va después de /piezas: (clave, nombre, qué hacer, número). Qué hacer: «fijar», «sumar» (el número
    puede ser negativo), «minimo» o «borrar». Acepta también el número por delante («40 polipropileno»)."""
    t = re.sub(r"\s+", " ", re.sub(r"[−–—]", "-", str(texto or ""))).strip()
    error = None
    for patrones, al_reves in ((_PIEZA, False), (_PIEZA_AL_REVES, True)):
        for patron, que in patrones:
            m = patron.fullmatch(t)
            if not m:
                continue
            nombre, numero = (m.group(2), m.group(1)) if al_reves else (m.group(1), m.group(2))
            try:
                clave = clave_de(nombre)
            except ErrorPiezas as e:
                if al_reves or que != "fijar":
                    raise error or e
                error = e               # puede que el número vaya por delante («40 polipropileno»)
                break
            return clave, _visible(nombre), que, int(numero.replace(" ", "") or 0)
    raise error or ErrorPiezas("No entendí. Así se usa:\n" + EJEMPLOS)


def leer_receta(texto, piezas):
    """«6 polipropileno + 1 carbon» -> {"polipropileno": 6, "carbon": 1}. Solo con piezas que ya llevas."""
    receta = {}
    for trozo in str(texto or "").split("+"):
        m = re.fullmatch(r"\s*(?:(\d{1,3})\s*(?:x\s+)?)?(\D.*?)\s*", trozo)
        if not m:
            raise ErrorPiezas("No entendí. Así se usa:\n" + EJEMPLOS_RECETA)
        clave = re.sub(r"\s+", " ", normal(m.group(2)).replace(".", " ")).strip()
        clave = next((c for c in (clave, clave[:-1], clave[:-2]) if c in piezas), None)
        if clave is None:
            llevo = ", ".join(sorted(p["nombre"] for p in piezas.values())) or "ninguna todavía"
            raise ErrorPiezas(f"No llevo ninguna pieza «{textos.limpiar(m.group(2), 30)}». Las que llevo: {llevo}.")
        cuantas = int(m.group(1) or 1)
        if cuantas < 1:
            raise ErrorPiezas("La cantidad va de 1 en adelante (o «nada» si esa publicación no usa piezas).")
        receta[clave] = receta.get(clave, 0) + cuantas
    return receta


# ---------------------------------------------------------------------- cuentas y textos
def dicha(receta, piezas):
    """«6 polipropileno + 1 carbon», con el nombre que le pusiste a cada pieza."""
    return " + ".join(f"{n} {(piezas.get(c) or {}).get('nombre') or c}" for c, n in receta.items())


def hay(p):
    """Cuántas quedan de esa pieza (nunca menos de cero, aunque la cuenta se haya pasado)."""
    return max(int(p.get("cantidad") or 0), 0)


def alcanza(receta, piezas):
    """Para cuántas ventas de esa publicación alcanzan las piezas en físico; None si no usa ninguna que lleves."""
    con = [(piezas[c], n) for c, n in receta.items() if c in piezas and n > 0]
    if not con:
        return None
    return min(hay(p) // n for p, n in con)


def quedan(p):
    """«Quedan 9 de polipropileno», «Queda 1 de sal» o «Ya no queda carbon»."""
    n = hay(p)
    if n == 0:
        return f"Ya no queda {p['nombre']}"
    return f"{'Queda' if n == 1 else 'Quedan'} {n} de {p['nombre']}"


def resumen(piezas, publicaciones, ofrecidas, minima, sin_ver=""):
    """La respuesta de /piezas. publicaciones: [(título, ofrece, receta, alcanza, corregida, sin reconocer, si es
    un kit de Mercado Libre)] ya en el orden en que se numeran, o None si no se pudieron ver (sin_ver dice por
    qué); ofrecidas: {pieza: cuántas ofrecen entre todas}."""
    lineas = ["Piezas en físico:"]
    for clave in sorted(piezas):
        p = piezas[clave]
        linea = f"• {p['nombre']}: {int(p.get('cantidad') or 0)}"
        if publicaciones is not None:
            ofrece = int(ofrecidas.get(clave) or 0)
            linea += f" (tus publicaciones ofrecen {ofrece}{' ⚠️' if ofrece > hay(p) else ''})"
        if p.get("minimo") is not None and p["minimo"] != minima:
            linea += f" · aviso con {p['minimo']} o menos" if p["minimo"] else " · sin aviso"
        lineas.append(linea)
    if minima:
        lineas.append(f"Te aviso cuando de una queden {minima} o menos.")
    duda = kits = False
    if publicaciones is None:
        lineas += ["", sin_ver or "No pude ver tus publicaciones ahora; intenta en un rato."]
    elif publicaciones:
        lineas += ["", "Qué usa cada publicación:"]
        for i, (titulo, ofrece, receta, para, corregida, sin, kit) in enumerate(publicaciones[:MAX_LISTA], 1):
            if receta:
                que = dicha(receta, piezas)
                if sin and not corregida and not kit:
                    que, duda = que + " ❓", True
            else:
                que = "no descuenta piezas" if corregida else "no sé qué usa"
            linea = f"{i}. {titulo} — {que} · ofrece {ofrece}"
            if kit:
                linea, kits = linea + " 🧩", True
            if para is not None and para < ofrece:
                linea += f", alcanza para {para} ⚠️"
            lineas.append(linea)
        if len(publicaciones) > MAX_LISTA:
            lineas.append(f"… y {len(publicaciones) - MAX_LISTA} publicaciones más, que no caben aquí.")
    if duda:
        lineas += ["", "❓ No reconocí una parte de su título: revisa que no le falte una pieza."]
    if kits:
        lineas += ["", "🧩 Kit de Mercado Libre: su stock sale del de sus productos, así que no se suma otra vez a lo "
                       "que ofreces."]
    lineas += ["", "Cambiar lo que tienes: /piezas polipropileno 40 (o +50 cuando llegue mercancía, -2 si vendes por "
                   "fuera).", "Corregir una publicación: /receta 3 2 polipropileno + 1 carbon (o /receta 3 nada)."]
    return "\n".join(lineas)
