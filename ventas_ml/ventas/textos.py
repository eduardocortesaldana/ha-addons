"""Los textos de los avisos y el nombre del archivo de la etiqueta. Lo que viene de Mercado Libre (títulos, nombres)
se limpia aquí: sin caracteres de control, sin diagonales (en Nextcloud serían carpetas), sin corchetes (ahí van las
opciones que lee el add-on Impresión) y recortado."""
import hashlib
import os
import re
import unicodedata
from datetime import datetime

DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
ESTADOS_ORDEN = {"paid": "pagada", "cancelled": "cancelada", "payment_required": "sin pagar",
                 "payment_in_process": "pago en proceso", "partially_paid": "pago parcial", "invalid": "inválida"}


def limpiar(texto, largo=80):
    t = "".join(c if unicodedata.category(c)[0] != "C" else " " for c in str(texto or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= largo else t[:largo - 1].rstrip() + "…"


def para_archivo(texto, largo=40):
    """Para el nombre del archivo: sin lo que Nextcloud o Windows no aceptan ni corchetes."""
    t = re.sub(r'[\\/:*?"<>|\[\]{}#%~&]', " ", limpiar(texto, 300))
    t = re.sub(r"\s+", " ", t).strip(" .-_")
    if len(t) <= largo:
        return t
    corte = t[:largo]
    if " " in corte[largo // 2:]:       # mejor entre palabras, si no se pierde demasiado
        corte = corte[:corte.rfind(" ")]
    return corte.rstrip(" .-_")


def opciones_impresion(texto):
    """Lo que va entre corchetes en el nombre (por ejemplo «horizontal doble cara»): solo letras, números y espacios."""
    t = re.sub(r"[^\w\s,\-]", " ", str(texto or ""))
    return re.sub(r"\s+", " ", t).strip()


# Las palabras con las que el add-on Impresión entiende «blanco y negro» o «color» (sus opciones._BN y _COLOR)
_DICE_COLOR = re.compile(r"\b(?:b\s+n|byn|bn|blanco y negro|blanco negro|negro|grises|gris|monocromo|monocromatico|"
                         r"sin color|color|colores)\b")


def opciones_etiqueta(texto):
    """Cómo se imprime una etiqueta: lo que diga etiqueta_opciones y, si no dice de qué color, en blanco y negro
    («bn»), que una etiqueta no necesita color. Para que salga a color hay que pedirlo («color»)."""
    o = opciones_impresion(texto)
    llano = "".join(c for c in unicodedata.normalize("NFKD", o.lower()) if not unicodedata.combining(c))
    return o if _DICE_COLOR.search(llano) else f"{o} bn".strip()


def _fecha(iso):
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None   # sin zona no se sabe qué hora es


def segundos(iso):
    """La fecha de Mercado Libre en segundos (0.0 si no viene o no se entiende)."""
    dt = _fecha(iso)
    return dt.timestamp() if dt else 0.0


def dia_hora(dt):
    return f"{DIAS[dt.weekday()]} {dt.day} {MESES[dt.month - 1]}, {dt:%H:%M}"


def dia(dt):
    return f"{DIAS[dt.weekday()]} {dt.day} {MESES[dt.month - 1]}"


def _dia_entero(dt, zona):
    """Si la fecha dice un día y no una hora, ese día; si no, None. A medianoche es ese día tal cual (pasarla a la
    hora de la casa la movería a la noche anterior), y a las 23:59 es «hasta que acabe» ese día."""
    if (dt.hour, dt.minute, dt.second) == (0, 0, 0) or (dt.hour, dt.minute) == (23, 59):
        return dt.date()
    local = dt.astimezone(zona)
    return local.date() if (local.hour, local.minute) == (23, 59) else None


def fecha_limite(iso, zona):
    """«lun 21 dic, 14:00» en la hora de la casa, o solo «lun 21 dic» si la fecha dice un día y no una hora."""
    dt = _fecha(iso)
    if dt is None:
        return ""
    entero = _dia_entero(dt, zona)
    return dia(entero) if entero else dia_hora(dt.astimezone(zona))


def cuando(seg, zona):
    """«17 dic 10:54» para la prueba."""
    if not seg:
        return "¿?"
    dt = datetime.fromtimestamp(seg, zona)
    return f"{dt.day} {MESES[dt.month - 1]} {dt:%H:%M}"


def dinero(x):
    try:
        return f"${float(x):,.2f}"
    except (TypeError, ValueError):
        return ""


def logistica(envio):
    """El tipo de envío: cross_docking (colecta), drop_off, xd_drop_off, fulfillment (Full), self_service (Flex)…"""
    if not isinstance(envio, dict):
        return ""
    l = envio.get("logistic")
    if isinstance(l, dict) and l.get("type"):
        return str(l["type"])
    return str(envio.get("logistic_type") or "")


def _despacho(envio):
    """(de dónde sale, fecha) del día límite de despacho tal como lo da Mercado Libre; ("", "") si no lo dice. Por
    orden: el límite que trae el envío («envio») o el de sus plazos («plazos»), que es estimated_handling_limit; su
    plazo máximo de despacho («sla»); y, si Mercado Libre retiene la etiqueta, el día en que la libera
    («buffering»), que es el día de despacho. Los plazos (/shipments/…/lead_time) y el plazo de despacho
    (/shipments/…/sla) se piden aparte: el servicio los deja dentro del mismo envío, en «_plazos» y «_sla»."""
    if not isinstance(envio, dict):
        return "", ""

    def fecha(fuente, clave):
        d = fuente.get(clave) if isinstance(fuente, dict) else None
        return str(d["date"]) if isinstance(d, dict) and d.get("date") and _fecha(d["date"]) is not None else ""

    fuentes = (("envio", envio.get("lead_time")), ("envio", envio.get("shipping_option")),
               ("plazos", envio.get("_plazos")))
    for nombre, fuente in fuentes:
        if fecha(fuente, "estimated_handling_limit"):
            return nombre, fecha(fuente, "estimated_handling_limit")
    sla = envio.get("_sla")
    if isinstance(sla, dict) and sla.get("expected_date") and _fecha(sla["expected_date"]) is not None:
        return "sla", str(sla["expected_date"])
    for _, fuente in fuentes:
        if fecha(fuente, "buffering"):
            return "buffering", fecha(fuente, "buffering")
    return "", ""


def fuente_despacho(envio):
    """De dónde sale el día límite de despacho de ese envío: «envio», «plazos», «sla» o «buffering»; "" si no lo
    dice."""
    return _despacho(envio)[0]


def limite_propio(envio):
    """El día límite de despacho que Mercado Libre le puso al envío (estimated_handling_limit); "" si no lo trae.
    El envío a secas no siempre lo dice: donde viene seguro es en sus plazos (/shipments/…/lead_time)."""
    nombre, fecha = _despacho(envio)
    return fecha if nombre in ("envio", "plazos") else ""


def _iso_despacho(envio):
    """La fecha límite de despacho tal como la da Mercado Libre; "" si no la dice."""
    return _despacho(envio)[1]


def limite_despacho(envio, zona):
    """Hasta cuándo hay que despacharlo, según el envío; "" si no lo dice."""
    return fecha_limite(_iso_despacho(envio), zona)


def dia_despacho(envio, zona):
    """El día límite de despacho como fecha (para saber si es hoy, ya pasó o falta); None si el envío no lo dice.
    Igual que en fecha_limite: si la fecha dice un día, ese día tal cual; con hora, el día en la hora de la casa."""
    dt = _fecha(_iso_despacho(envio))
    if dt is None:
        return None
    return _dia_entero(dt, zona) or dt.astimezone(zona).date()


RENGLON_LIMITE = "Despacha a más tardar: "


def con_limite(texto, limite):
    """El texto de una venta con su renglón «Despacha a más tardar» puesto (o cambiado): va antes del número de la
    venta, como en el aviso. Sirve para cuando Mercado Libre lo dice después de que ya salió el aviso."""
    lineas = [x for x in str(texto or "").split("\n") if not x.startswith(RENGLON_LIMITE)]
    if not limite:
        return "\n".join(lineas)
    donde = next((i for i, x in enumerate(lineas) if x.startswith(("Venta #", "Ventas #"))), len(lineas))
    lineas.insert(donde, f"{RENGLON_LIMITE}{limite}")
    return "\n".join(lineas)


def _productos(v, con_sku=True):
    lineas = []
    for titulo, cantidad, sku in v.productos:
        linea = f"• {limpiar(titulo, 90)} × {cantidad}"
        if con_sku and sku:
            linea += f" (SKU {limpiar(sku, 40)})"
        lineas.append(linea)
    return lineas


def _numero(v):
    if len(v.ordenes) == 1:
        return f"Venta #{v.ordenes[0]}"
    return "Ventas " + ", ".join(f"#{n}" for n in v.ordenes)


def aviso_venta(v, limite, nota):
    lineas = ["🛒 Venta nueva en Mercado Libre"] + _productos(v)
    for titulo in getattr(v, "kits", {}).values():      # un kit de Mercado Libre llega como sus productos sueltos
        lineas.append(f"🧩 Van juntos, es el kit: {limpiar(titulo, 90)}" if titulo else "🧩 Van juntos: se vendieron "
                      "como kit.")
    if v.comprador:
        lineas.append(f"Comprador: {limpiar(v.comprador, 60)}")
    if v.total:
        lineas.append(f"Total: {dinero(v.total)}")
    if limite:
        lineas.append(f"{RENGLON_LIMITE}{limite}")
    lineas.append(_numero(v))
    if nota:
        lineas += ["", nota]
    return "\n".join(lineas)


def aviso_cancelada(v, nota):
    lineas = ["❌ Se canceló una venta de Mercado Libre"] + _productos(v, con_sku=False)
    if v.comprador:
        lineas.append(f"Comprador: {limpiar(v.comprador, 60)}")
    lineas.append(_numero(v))
    if nota:
        lineas += ["", nota]
    return "\n".join(lineas)


def nombre_etiqueta(v, opciones=""):
    """«ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 [horizontal doble cara bn directo].pdf». El
    número de envío lo hace único; lo de los corchetes lo lee el add-on Impresión: cómo imprimirla y, con «directo»,
    que la imprima sin mandar su tarjeta (ya la pediste con el botón «Imprimir» del bot)."""
    if len(v.productos) == 1:
        titulo, cantidad, _ = v.productos[0]
        que = f"{para_archivo(titulo, 32) or 'Producto'} x{cantidad}"
    else:
        que = f"{sum(c for _, c, _ in v.productos)} productos"
    partes = ["ML " + que]
    quien = para_archivo(v.comprador, 24)
    if quien:
        partes.append(quien)
    partes.append(str(v.envio or v.ordenes[0]))
    return f"{' - '.join(partes)} [{corchetes(opciones)}].pdf"


def corchetes(opciones):
    """Lo que va entre los corchetes: cómo se imprime la etiqueta y «directo» (Impresión imprime sin tarjeta)."""
    return f"{opciones_etiqueta(opciones)} directo"


def con_opciones(nombre, opciones):
    """El mismo archivo con lo que hoy va entre los corchetes. El nombre de una etiqueta se arma cuando llega la
    venta: así, si después cambian las opciones (o la forma de entenderlas), se imprime como son ahora."""
    base, ext = os.path.splitext(str(nombre or ""))
    base = re.sub(r"\s*\[[^\[\]]*\]\s*$", "", base).strip() or "ML"
    return f"{base} [{corchetes(opciones)}]{ext or '.pdf'}"


def nombre_vez(nombre, vez):
    """El nombre para la vez `vez` que se manda a imprimir: «… - 40000000001 (2) [horizontal doble cara bn
    directo].pdf». Cada vez lleva su propio nombre para que los avisos de Impresión de una no se confundan con los de
    otra."""
    if vez <= 1:
        return nombre
    base, ext = os.path.splitext(nombre)
    i = base.find(" [")
    if i < 0:
        return f"{base} ({vez}){ext}"
    return f"{base[:i]} ({vez}){base[i:]}{ext}"


def id_aviso(nombre):
    """Cómo reconoce el add-on Impresión el archivo en sus avisos (eventos `impresion_aviso`), sin decir su nombre:
    los primeros 16 caracteres del SHA-256 del nombre en NFC. Tiene que ser igual que `archivos.id_aviso` de
    Impresión."""
    nombre = unicodedata.normalize("NFC", os.path.basename(str(nombre or "")))
    return hashlib.sha256(nombre.encode("utf-8")).hexdigest()[:16]


def hora(seg, zona):
    return datetime.fromtimestamp(seg, zona).strftime("%H:%M")


def resumen_venta(v):
    """Lo corto de una venta, para los mensajes que llegan después del aviso (la etiqueta ya salió, la prueba)."""
    lineas = _productos(v, con_sku=False)
    if v.comprador:
        lineas.append(f"Comprador: {limpiar(v.comprador, 60)}")
    lineas.append(_numero(v))
    return "\n".join(lineas)


def libera(envio, zona):
    """Cuándo libera Mercado Libre una etiqueta retenida (substatus «buffered»): «mié 24 dic»; "" si no lo dice."""
    if not isinstance(envio, dict) or str(envio.get("substatus") or "") != "buffered":
        return ""
    for fuente in (envio.get("lead_time"), envio.get("shipping_option"), envio.get("_plazos")):
        if isinstance(fuente, dict) and isinstance(fuente.get("buffering"), dict):
            texto = fecha_limite(fuente["buffering"].get("date"), zona)
            if texto:
                return texto
    return ""


def resumen_prueba(v, envio, zona):
    """Un renglón por venta para «probar»: cuándo, cómo va la orden, cómo va el envío y qué se vendió."""
    estado = "/".join(sorted(ESTADOS_ORDEN.get(e, e or "?") for e in v.estados))
    if not v.envio:
        env = "sin envío de Mercado Libre"
    elif envio is None:
        env = "envío ¿?"
    else:
        env = f"envío {envio.get('status') or '?'}"
        if envio.get("substatus"):
            env += f"/{envio['substatus']}"
        if logistica(envio):
            env += f" ({logistica(envio)})"
    titulo = limpiar(v.productos[0][0], 40) if v.productos else "?"
    return f"{cuando(v.fecha, zona)} · {estado} · {env} · {titulo}"


def _que(v, largo=50):
    """«Kit 3 Filtros… × 1» o, en un carrito, «Kit 3 Filtros… × 1 y 2 más»."""
    if not v.productos:
        return "Producto"
    titulo, cantidad, _ = v.productos[0]
    texto = f"{limpiar(titulo, largo)} × {cantidad}"
    return texto if len(v.productos) == 1 else f"{texto} y {len(v.productos) - 1} más"


def _paquetes(n):
    return "1 paquete" if n == 1 else f"{n} paquetes"


def sin_fecha(despues):
    """De los paquetes que no son de hoy ni van atrasados, los que Mercado Libre no dijo para cuándo son."""
    return [x for x in despues if x[1] is None]


def aviso_despachos(hoy, atrasados, despues, sin_ver=0):
    """El recordatorio de despacho. Cada lista trae (venta, día límite o None, cómo va su etiqueta). "" si no hay
    nada que decir. Los que vienen sin día no se pueden acomodar: van aparte, uno por uno, para que los revises."""
    def renglon(v, dia_limite, etiqueta, atrasado=False):
        partes = [_que(v)]
        if v.comprador:
            partes.append(limpiar(v.comprador, 40))
        if atrasado and dia_limite:
            partes.append(f"era para el {dia(dia_limite)}")
        partes.append(etiqueta)
        return "• " + " · ".join(partes)

    bloques = []
    if hoy:
        bloques.append([f"📦 Hoy despachas {_paquetes(len(hoy))}"] + [renglon(*x) for x in hoy])
    if atrasados:
        cabeza = f"⚠️ Atrasados: {len(atrasados)}" if hoy else f"⚠️ Tienes {_paquetes(len(atrasados))} sin despachar"
        bloques.append([cabeza] + [renglon(*x, atrasado=True) for x in atrasados])
    dudosos = sin_fecha(despues)
    if dudosos:
        bloques.append([f"❓ Sin fecha de despacho: {_paquetes(len(dudosos))}. Mercado Libre no me dijo para cuándo; "
                        "revísalo allá."] + [renglon(*x) for x in dudosos])
    por_dia = {}
    for _, dia_limite, _ in despues:
        if dia_limite is not None:
            por_dia[dia_limite] = por_dia.get(dia_limite, 0) + 1
    if por_dia:
        con_fecha = sorted(por_dia.items())
        trozos = [f"{n} para el {dia(d)}" for d, n in con_fecha[:5]]
        if len(con_fecha) > 5:
            trozos.append(f"{sum(n for _, n in con_fecha[5:])} más adelante")
        bloques.append(["Después: " + ", ".join(trozos) + "."])
    if sin_ver:
        bloques.append([f"⚠️ No pude revisar {sin_ver} envío(s); míralos en Mercado Libre."])
    return "\n\n".join("\n".join(b) for b in bloques)


def nombre_publicacion(item, variante=None, largo=70):
    """El título de la publicación y, si es una variante, lo que la distingue: «Filtro… (Blanco, 10 pulgadas)»."""
    titulo = limpiar(item.get("title"), largo) or str(item.get("id") or "Publicación")
    if not isinstance(variante, dict):
        return titulo
    valores = [limpiar(a.get("value_name"), 30) for a in variante.get("attribute_combinations") or []
               if isinstance(a, dict) and a.get("value_name")]
    return f"{titulo} ({', '.join(valores)})" if valores else titulo


def renglon_stock(p):
    """«• 3 — Kit 3 Filtros…» o «• agotada — …», para las listas de stock."""
    cuanto = "agotada" if p.get("nivel") == "agotado" else str(p.get("cantidad"))
    return f"• {cuanto} — {p.get('titulo')}"
