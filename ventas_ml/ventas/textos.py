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


def fecha_limite(iso, zona):
    """«lun 21 dic, 14:00» en la hora de la casa. Si la fecha viene a medianoche es un día, no una hora: se deja ese
    día tal cual (pasarla a la hora de la casa la movería a la noche anterior)."""
    dt = _fecha(iso)
    if dt is None:
        return ""
    if (dt.hour, dt.minute, dt.second) == (0, 0, 0):
        return dia(dt)
    return dia_hora(dt.astimezone(zona))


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


def limite_despacho(envio, zona):
    """Hasta cuándo hay que despacharlo, según el envío; "" si no lo dice."""
    if not isinstance(envio, dict):
        return ""
    for fuente in (envio.get("lead_time"), envio.get("shipping_option")):
        if not isinstance(fuente, dict):
            continue
        for clave in ("estimated_handling_limit", "buffering"):
            d = fuente.get(clave)
            if isinstance(d, dict) and d.get("date"):
                texto = fecha_limite(d["date"], zona)
                if texto:
                    return texto
    return ""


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
    if v.comprador:
        lineas.append(f"Comprador: {limpiar(v.comprador, 60)}")
    if v.total:
        lineas.append(f"Total: {dinero(v.total)}")
    if limite:
        lineas.append(f"Despacha a más tardar: {limite}")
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
    """«ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 [horizontal doble cara directo].pdf». El número
    de envío lo hace único; lo de los corchetes lo lee el add-on Impresión: cómo imprimirla y, con «directo», que la
    imprima sin mandar su tarjeta (ya la pediste con el botón «Imprimir» del bot)."""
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
    """Lo que va entre los corchetes: las opciones de impresión y «directo» (Impresión imprime sin tarjeta)."""
    return " ".join(x for x in (opciones_impresion(opciones), "directo") if x)


def nombre_vez(nombre, vez):
    """El nombre para la vez `vez` que se manda a imprimir: «… - 40000000001 (2) [horizontal doble cara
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
    for fuente in (envio.get("lead_time"), envio.get("shipping_option")):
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
