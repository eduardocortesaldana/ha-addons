"""Lo que hace el add-on: en cada vuelta ve tus ventas recientes en Mercado Libre y te avisa las nuevas por el bot
«Ventas ML», con un botón para imprimir su etiqueta. La etiqueta se baja de Mercado Libre hasta que aprietas el
botón (al bajarla, Mercado Libre ya la cuenta como impresa) y se deja en la carpeta «Imprimir» de Nextcloud con
«directo» en el nombre: el add-on Impresión la imprime sin mandar su tarjeta y avisa cómo va con eventos de Home
Assistant, que aquí cambian el mismo mensaje (imprimiendo, impresa, falta papel…). También avisa si una venta ya
avisada se cancela, manda cada mañana el recordatorio de lo que hay que despachar, avisa cuando a una publicación le
queda poco stock, lleva la cuenta de las piezas en físico que comparten varias publicaciones (piezas.py) y atiende los
comandos del bot.

La primera vuelta solo toma nota de las ventas que ya había: avisa de las que lleguen después. En el registro van
números (de orden y de envío), nunca nombres."""
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import date, datetime

from . import piezas as inventario
from . import textos
from .hoja import hoja_prueba
from .mercadolibre import ErrorMl, SinAutorizacion, SinPermiso, leer_codigo, liga_autorizacion, pkce
from .nextcloud import AccesoNegado, FaltaCarpeta, YaExiste

log = logging.getLogger("ventas")

DIAS_VENTANA = 30              # una orden más vieja que esto ya no es «nueva», aunque ya no tenga registro
DIAS_GUARDAR = 45              # lo que se recuerda de cada envío se borra después de esto
MIN_AVISAR_FALLA = 30          # minutos fallando seguido antes de avisar (una vez al día)
HORAS_LIGA = 24                # la liga para autorizar se cambia por una nueva después de esto
MIN_MISMO_MENSAJE = 60         # si la etiqueta sale antes de esto, el botón aparece en el mismo aviso de la venta
SEG_SIN_RESPUESTA = 180        # sin noticias de Impresión en este tiempo, se dice en la tarjeta
DIAS_DESPACHO = 20             # el recordatorio de despacho ve las ventas de estos últimos días
HORAS_RECORDATORIO = 6         # si el add-on arranca más tarde que esto después de la hora, ese día ya no lo manda
MIN_REINTENTAR = 10            # minutos para reintentar el recordatorio o el stock si Mercado Libre no contestó
MIN_PLAZOS = 30                # si Mercado Libre no dijo hasta cuándo se despacha un envío, se le pregunta cada tanto
MIN_REVISAR_STOCK = 60         # el stock se revisa después de cada venta y, además, cada hora
HORAS_CERRADA = 24             # por una publicación finalizada no se vuelve a preguntar en este tiempo
MAX_PIEZAS = 50                # tipos de pieza que se pueden llevar
PEOR = ("ok", "baja", "agotada")                             # cómo anda una pieza en físico, de mejor a peor
FINALES = {"shipped", "delivered", "not_delivered", "cancelled"}
# Con el envío en ready_to_ship: el paquete ya no está en tus manos (lo demás sigue por despachar)
EN_PAQUETERIA = {"picked_up", "dropped_off", "in_hub", "authorized_by_carrier", "in_transit", "in_warehouse",
                 "rejected_in_hub", "waiting_for_last_mile_authorization"}
# El envío ya pasó por la impresión: si la etiqueta no la bajé yo, la imprimiste desde Mercado Libre
YA_IMPRESA = {"printed", "ready_for_pickup", "ready_for_dropoff", "in_pickup_list", "in_packing_list", "in_plp",
              "ready_for_dispatch"} | EN_PAQUETERIA

# Cómo va la etiqueta de cada envío (reg["etiqueta"])
VIGILAR = {"pendiente", "lista", "no_baja"}              # en cada vuelta se le pregunta a Mercado Libre por el envío
EN_CURSO = {"bajando", "en_cola", "imprimiendo", "esperando"}
BOTONES = {"lista": "🖨️ Imprimir etiqueta", "no_baja": "🖨️ Imprimir etiqueta",
           "impresa": "🔁 Reimprimir", "perdido": "🔁 Reimprimir", "por_fuera": "🔁 Reimprimir aquí",
           "fallo": "🔁 Volver a intentar", "rechazado": "🔁 Volver a intentar", "cancelado": "🔁 Volver a intentar",
           "simulado": "🔁 Volver a intentar", "no_sube": "🔁 Volver a intentar", "interrumpido": "🔁 Volver a intentar"}
# Los estados que avisa Impresión (eventos impresion_aviso) -> el de aquí
DE_IMPRESION = {"imprimiendo": "imprimiendo", "esperando": "esperando", "impreso": "impresa", "fallo": "fallo",
                "cancelado": "cancelado", "rechazado": "rechazado", "perdido": "perdido", "simulado": "simulado"}
ENVIO_DICHO = {"shipped": "en camino", "delivered": "entregado", "not_delivered": "no entregado",
               "cancelled": "cancelado"}
# De dónde salió el día límite de despacho (textos.fuente_despacho): qué tanto se le cree y cómo se dice en el registro
FIABLE = {"": 0, "buffering": 1, "sla": 2, "plazos": 3, "envio": 3}
FUENTE_DICHA = {"envio": "el envío", "plazos": "sus plazos (lead_time)", "sla": "su plazo de despacho (sla)",
                "buffering": "el día en que liberan su etiqueta"}
CORTO = {"pendiente": "su etiqueta todavía no sale", "lista": "etiqueta por imprimir",
         "no_baja": "etiqueta por imprimir", "bajando": "imprimiéndose", "en_cola": "imprimiéndose",
         "imprimiendo": "imprimiéndose", "esperando": "no sale de la impresora", "impresa": "etiqueta impresa",
         "por_fuera": "impresa desde Mercado Libre", "fallo": "no se imprimió", "rechazado": "no se imprimió",
         "cancelado": "no se imprimió", "perdido": "¿se imprimió?", "simulado": "simulada",
         "sin_respuesta": "Impresión no ha contestado", "no_sube": "no se imprimió", "interrumpido": "no se imprimió",
         "no": "ya salió",
         "full": "va desde Full", "sin_envio": "sin envío de Mercado Libre",
         "sin_nextcloud": "imprímela desde Mercado Libre"}
AYUDA = ("Aquí te llega cada venta nueva de Mercado Libre, con un botón para imprimir su etiqueta en la impresora "
         "de la casa. Mientras no lo aprietes, en Mercado Libre sigue saliendo «Imprimir etiqueta». Si la venta se "
         "cancela, también te aviso aquí. Cada mañana te recuerdo lo que hay que despachar y te aviso cuando a una "
         "publicación le queda poco stock.\n\n"
         "/ultimas: tus últimas ventas y cómo va cada etiqueta\n"
         "/despachos: los paquetes que tienes por despachar\n"
         "/stock: cuántas piezas le quedan a cada publicación\n"
         "/piezas: las piezas que tienes en físico y qué usa cada publicación\n"
         "/receta: corregir qué piezas usa una publicación\n"
         "/autorizar: una liga para autorizarme otra vez en Mercado Libre")
SIN_PIEZAS = ("Todavía no llevo la cuenta de ninguna pieza. Dime cuántas tienes para vender de cada una, sin contar "
              "las de ventas que ya te avisé y no has despachado. Por ejemplo:\n"
              "/piezas polipropileno 40\n/piezas carbon 20\n/piezas plisado 30\n/piezas sal 16\n\n"
              "Ponle a cada pieza el nombre con el que sale en el título de tus publicaciones: de ahí saco qué usa "
              "cada una (un «Kit 3 Filtros Polipropileno» usa 3 de polipropileno). Después mándame /piezas para "
              "ver qué entendí y corregirlo.")
PERMISO_STOCK = ("Para ver el stock de tus publicaciones me falta un permiso en tu app de Mercado Libre:\n"
                 "1. Entra a developers.mercadolibre.com.mx/devcenter, abre tu app y elige «Editar».\n"
                 "2. En los permisos, pon «Publicación y sincronización» en «Lectura» y guarda.\n"
                 "3. Mándame /stock para probar. Si sigo sin verlo, mándame /autorizar para autorizarme otra vez.")


@dataclass
class Venta:
    """Un envío con sus órdenes: un carrito con varios productos son varias órdenes con una sola etiqueta."""
    clave: str                     # el número de envío, o «orden-…» si la venta no lleva envío de Mercado Libre
    envio: int = None
    ordenes: list = field(default_factory=list)
    productos: list = field(default_factory=list)    # [(título, cantidad, sku)]
    comprador: str = ""
    total: float = 0.0
    estados: set = field(default_factory=set)
    fecha: float = 0.0             # la orden más vieja del envío, en segundos
    items: list = field(default_factory=list)        # [(número de publicación, título, cantidad)]
    kits: dict = field(default_factory=dict)         # kit de Mercado Libre del que salieron: publicación -> título

    @property
    def pagada(self):
        return "paid" in self.estados

    @property
    def cancelada(self):
        return bool(self.estados) and self.estados <= {"cancelled", "invalid"}


def _comprador(o):
    b = o.get("buyer") or {}
    nombre = " ".join(x for x in (str(b.get("first_name") or "").strip(), str(b.get("last_name") or "").strip()) if x)
    return nombre or str(b.get("nickname") or "").strip()


def _ya_impresa(envio):
    """La etiqueta de ese envío ya se imprimió (por su subestado o porque Mercado Libre anotó cuándo)."""
    return str(envio.get("substatus") or "") in YA_IMPRESA or bool(envio.get("date_first_printed"))


def _ya_salio(envio):
    """El paquete ya no está en tus manos: es de Full, ya lo tiene la paquetería, va en camino, llegó o se canceló."""
    estado, sub = str(envio.get("status") or ""), str(envio.get("substatus") or "")
    return (textos.logistica(envio) == "fulfillment" or estado in FINALES
            or (estado == "ready_to_ship" and sub in EN_PAQUETERIA))


def _dia(texto):
    """El día que se guardó como «2026-12-28»; None si no hay o no se entiende."""
    try:
        return date.fromisoformat(str(texto)) if texto else None
    except ValueError:
        return None


def _componentes(item):
    """Si la publicación es un kit de Mercado Libre (su stock no es suyo: sale del de los productos que lo arman),
    esos productos: [(user_product_id, cuántos lleva el kit)], o [] si no vienen. None si no es un kit."""
    b = item.get("bundle")
    if isinstance(b, dict):
        if str(b.get("type") or "") != "kit":
            return None
    elif "bundle" not in (item.get("tags") or []):
        return None
    componentes = []
    for c in (b.get("components") if isinstance(b, dict) else None) or []:
        if isinstance(c, dict) and c.get("user_product_id"):
            try:
                n = max(int(c.get("quantity") or 1), 1)
            except (TypeError, ValueError):
                n = 1
            componentes.append((str(c["user_product_id"]), n))
    return componentes


def agrupar(ordenes):
    """Las órdenes por envío."""
    ventas = {}
    for o in ordenes:
        if not isinstance(o, dict) or not o.get("id"):
            continue
        envio = (o.get("shipping") or {}).get("id")
        clave = str(envio) if envio else f"orden-{o['id']}"
        v = ventas.setdefault(clave, Venta(clave, int(envio) if envio else None))
        if int(o["id"]) in v.ordenes:
            continue
        v.ordenes.append(int(o["id"]))
        v.estados.add(str(o.get("status") or ""))
        for it in o.get("order_items") or []:
            item = it.get("item") or {}
            try:
                cantidad = int(it.get("quantity") or 1)
            except (TypeError, ValueError):
                cantidad = 1
            v.productos.append((str(item.get("title") or "Producto"), cantidad,
                                str(item.get("seller_sku") or item.get("seller_custom_field") or "")))
            if item.get("id"):
                v.items.append((str(item["id"]), str(item.get("title") or ""), cantidad))
            # un kit de Mercado Libre se vende como una orden por cada producto que lo arma, con el kit aparte
            kit = ((it.get("bundle") or {}).get("parent_item") or {}) if isinstance(it.get("bundle"), dict) else {}
            if isinstance(kit, dict) and kit.get("id"):
                v.kits.setdefault(str(kit["id"]), "")
        try:
            v.total += float(o.get("total_amount") or 0)
        except (TypeError, ValueError):
            pass
        v.comprador = v.comprador or _comprador(o)
        f = textos.segundos(o.get("date_created"))
        if f and (not v.fecha or f < v.fecha):
            v.fecha = f
    for v in ventas.values():
        v.ordenes.sort()
    return ventas


class Servicio:
    def __init__(self, cfg, estado, ml, nc, tg, simular=False, reloj=time.time):
        self.cfg = cfg
        self.estado = estado
        self.ml = ml
        self.nc = nc            # None = sin Nextcloud: avisa las ventas, pero no manda etiquetas a imprimir
        self.tg = tg
        self.simular = simular
        self.reloj = reloj
        self._stock_pendiente = False      # hubo una venta: el stock se revisa en cuanto se pueda

    @property
    def envios(self):
        return self.estado.d["envios_sim" if self.simular else "envios"]

    @property
    def meta(self):
        return self.estado.d["meta"]

    def _hoy(self):
        return datetime.fromtimestamp(self.reloj(), self.cfg.zona).date().isoformat()

    def _aviso_diario(self, clave, texto, siempre=False):
        if self.meta.get(f"aviso_{clave}") == self._hoy():
            return
        self.meta[f"aviso_{clave}"] = self._hoy()
        self.tg.enviar(texto, siempre=siempre)
        self.estado.guardar()

    def _falla(self, clave, texto):
        """Algo falla: si lleva más de media hora, avisa (una vez al día)."""
        k = f"falla_{clave}"
        desde = self.meta.setdefault(k, self.reloj())
        if self.reloj() - desde >= MIN_AVISAR_FALLA * 60:
            hora = datetime.fromtimestamp(desde, self.cfg.zona).strftime("%H:%M")
            self._aviso_diario(k, f"{texto}, desde las {hora}. Lo sigo intentando.")
            self.meta[f"{k}_avisada"] = True

    def _sin_falla(self, clave, texto):
        """Ya funciona: si se había avisado la falla, avisa que ya quedó."""
        k = f"falla_{clave}"
        if self.meta.pop(k, None) is not None and self.meta.pop(f"{k}_avisada", False):
            self.meta.pop(f"aviso_{k}", None)
            self.tg.enviar(texto)

    # ------------------------------------------------------------------ autorización
    def liga(self):
        """La liga para autorizar: la misma mientras no se use (o pase un día), para que reiniciar no la cambie."""
        a = self.estado.d["autorizacion"]
        if not a.get("state") or self.reloj() - float(a.get("creada") or 0) > HORAS_LIGA * 3600:
            verificador, reto = pkce() if self.cfg.pkce else ("", "")
            a.clear()
            a.update(state=secrets.token_urlsafe(16), verificador=verificador, reto=reto, creada=self.reloj())
            self.estado.guardar()
        return liga_autorizacion(self.cfg.sitio_auth, self.cfg.app_id, self.cfg.redirect_uri, a["state"],
                                 a.get("reto") or None)

    def pedir_autorizacion(self, vencida=False, forzar=False, renovar=False):
        """Manda la liga para autorizar (una vez al día, salvo con forzar) y la deja en el registro. Con renovar,
        es porque la pediste con /autorizar: la autorización de ahora sigue sirviendo mientras no uses la liga."""
        if not forzar and self.meta.get("aviso_autorizar") == self._hoy():
            return
        url = self.liga()
        if renovar:
            log.info("Liga para autorizar otra vez la app en Mercado Libre (va a tu chat de Telegram): %s", url)
            inicio = ("🔑 Ventas Mercado Libre: liga para autorizarlo otra vez con tu cuenta de Mercado Libre (por "
                      "ejemplo, después de cambiar los permisos de la app). Mientras no la uses, sigo con la "
                      "autorización de ahora.")
        else:
            log.warning("Falta autorizar la app en Mercado Libre. La liga va a tu chat de Telegram y está aquí: %s",
                        url)
            inicio = ("⚠️ Ventas Mercado Libre: Mercado Libre ya no acepta la autorización del add-on (se venció o "
                      "se revocó). Mientras no la renueves, no veo tus ventas." if vencida else
                      "🔑 Ventas Mercado Libre: falta autorizarlo con tu cuenta de Mercado Libre.")
        texto = (f"{inicio}\n\n"
                 f"1. Abre esta liga y entra con la cuenta de la tienda:\n{url}\n\n"
                 "2. Al aceptar, Mercado Libre te manda a otra dirección (no importa si esa página no abre): "
                 "cópiala completa.\n\n"
                 "3. Pégala en la opción «ml_autorizacion» del add-on, guarda y reinícialo. Hazlo enseguida: el "
                 "código caduca en unos minutos.")
        if not renovar:
            self.meta["aviso_autorizar"] = self._hoy()     # así las vueltas de ese día no la repiten
        self.estado.guardar()
        self.tg.enviar(texto, siempre=True)

    def canjear(self, pegado):
        """Canjea lo que pegaste en ml_autorizacion (la dirección completa o solo el código)."""
        codigo, state = leer_codigo(pegado)
        if not codigo:
            raise ErrorMl("no encuentro el código en lo que pegaste (pega la dirección completa a la que te mandó "
                          "Mercado Libre)")
        a = self.estado.d["autorizacion"]
        if state and state != a.get("state"):
            raise ErrorMl("esa dirección no es de la última liga que te mandé; usa la más reciente")
        try:
            self.ml.canjear(codigo, a.get("verificador") or None)
        except SinAutorizacion as e:
            raise ErrorMl(f"Mercado Libre no aceptó el código ({e}); suele pasar si caducó o ya se usó") from e
        a.clear()
        self.meta.pop("aviso_autorizar", None)
        tokens = self.estado.d["ml"]
        try:
            yo = self.ml.yo()
            tokens["user_id"] = yo.get("id") or tokens.get("user_id")
            tokens["apodo"] = str(yo.get("nickname") or "")
        except ErrorMl as e:
            log.warning("Quedó autorizado, pero no pude leer tu usuario: %s", e)
        self.estado.guardar()
        cuenta = textos.limpiar(tokens.get("apodo"), 40)
        log.info("Mercado Libre autorizado.")
        self.tg.enviar(f"✅ Ventas Mercado Libre quedó conectado a {'la cuenta ' + cuenta if cuenta else 'tu cuenta'}.",
                       siempre=True)

    def _vendedor(self):
        t = self.estado.d["ml"]
        if not t.get("user_id"):
            yo = self.ml.yo()
            t["user_id"] = yo.get("id")
            t["apodo"] = str(yo.get("nickname") or "")
            self.estado.guardar()
        return t["user_id"]

    # ------------------------------------------------------------------ la vuelta
    def ciclo(self):
        """Una vuelta; True si pudo ver tus ventas."""
        self.tg.reintentar()
        self._redibujar_pendientes()
        if not self.ml.autorizado:
            self.pedir_autorizacion()
            return False
        try:
            ordenes = self.ml.ventas(self._vendedor())
        except SinAutorizacion:
            self.pedir_autorizacion(vencida=True)
            return False
        except ErrorMl as e:
            log.error("No pude ver tus ventas: %s", e)
            self._falla("ml", f"⚠️ Ventas Mercado Libre: no he podido revisar tus ventas ({e})")
            self.estado.guardar()
            return False
        self._sin_falla("ml", "✅ Ventas Mercado Libre: ya puedo revisar tus ventas otra vez.")
        ventas = agrupar(ordenes)
        inicio = "inicio_sim" if self.simular else "inicio"
        if not self.meta.get(inicio):
            self._tomar_nota(ventas)
            self.meta[inicio] = self.reloj()
            self.estado.guardar()
            return True
        viejas = self.reloj() - DIAS_VENTANA * 86400
        try:
            for v in sorted(ventas.values(), key=lambda x: x.fecha):
                if v.fecha and v.fecha < viejas and v.clave not in self.envios:
                    continue
                self._uno(self._atender, v.clave, v)
            # etiquetas por imprimir de ventas que ya no salen entre las recientes
            for clave, reg in list(self.envios.items()):
                if (clave not in ventas and reg.get("etiqueta") in VIGILAR and not reg.get("cancelada")
                        and reg.get("envio")):
                    self._uno(self._vigilar, clave, clave, reg)
        except SinAutorizacion:
            self.pedir_autorizacion(vencida=True)
            self.estado.guardar()
            return False
        self._podar()
        self.estado.guardar()
        return True

    def _uno(self, funcion, clave, *args):
        """Atiende un envío; si falla, lo deja para la próxima vuelta sin detener a los demás."""
        try:
            funcion(*args)
        except SinAutorizacion:
            raise
        except Exception as e:  # noqa: BLE001
            log.error("Falló el envío %s (lo reintento en la próxima vuelta): %s", clave, e)
        self.estado.guardar()

    def _tomar_nota(self, ventas):
        n = 0
        for v in ventas.values():
            if v.pagada or v.cancelada:
                self.envios[v.clave] = {"ordenes": list(v.ordenes), "fecha": v.fecha or self.reloj(), "base": True}
                n += 1
        log.info("Primera vuelta: tomé nota de %d venta(s) que ya había; aviso de las que lleguen después.", n)
        self.tg.enviar(f"✅ Ventas Mercado Libre ya está revisando tus ventas cada {self.cfg.revisar_cada_min} min. "
                       f"Tomé nota de {n} venta(s) que ya había; te aviso de las nuevas.")

    def _atender(self, v):
        reg = self.envios.get(v.clave)
        if reg is None:
            if not v.pagada:
                return          # sin pagar todavía, o cancelada antes de que te avisara: nada que hacer
            if not v.envio:
                etiqueta = "sin_envio"
            else:
                etiqueta = "sin_nextcloud" if self.nc is None else "pendiente"
            reg = self.envios[v.clave] = {
                "ordenes": list(v.ordenes), "fecha": v.fecha or self.reloj(), "envio": v.envio, "etiqueta": etiqueta,
                "archivo": textos.nombre_etiqueta(v, self.cfg.etiqueta_opciones)}
        elif reg.get("base"):
            return
        else:
            reg["ordenes"] = sorted(set(reg.get("ordenes") or []) | set(v.ordenes))
        if v.cancelada:
            if reg.get("avisada") and not reg.get("cancelada"):
                reg["cancelada"] = True
                self._avisar_cancelada(v, reg)
            reg["cancelada"] = True       # cancelada antes de que saliera el aviso: ya no se avisa
            return
        if not reg.get("avisada"):
            envio = self._envio(v.envio) if v.envio else None
            if envio is not None:
                self._con_plazos(v.envio, envio, reg)
                self._vigilar(v.clave, reg, envio, avisada=False)
            self._avisar_venta(v, reg, envio)
        elif reg.get("etiqueta") in VIGILAR and v.envio:
            self._vigilar(v.clave, reg)
        elif v.envio and self._falta_limite(reg):
            self._buscar_limite(v.clave, reg)

    def _envio(self, envio_id):
        """El envío, o None si Mercado Libre no lo da ahora (se vuelve a pedir en la próxima vuelta)."""
        try:
            return self.ml.envio(envio_id)
        except SinAutorizacion:
            raise
        except ErrorMl as e:
            log.warning("No pude ver el envío %s: %s", envio_id, e)
            return None

    # ------------------------------------------------------------------ hasta cuándo se despacha
    def _con_plazos(self, envio_id, envio, reg=None):
        """El envío a secas no siempre dice hasta cuándo hay que despacharlo. Si no lo trae y el paquete sigue en tus
        manos, se le piden a Mercado Libre sus plazos (/lead_time) y, si tampoco ahí viene, su plazo máximo de
        despacho (/sla). Lo que contesten queda dentro del mismo envío («_plazos», «_sla»: con guion bajo, para que
        no se confunda con nada de lo que manda Mercado Libre), que es donde lo leen los textos. Con reg, si Mercado
        Libre no lo dijo, no se le vuelve a preguntar por ese envío hasta dentro de MIN_PLAZOS."""
        if not isinstance(envio, dict) or textos.limite_propio(envio) or _ya_salio(envio):
            return
        if "_plazos" in envio or "_sla" in envio:
            return              # por este envío ya se preguntó en esta vuelta
        if reg is not None and self.reloj() - float(reg.get("plazos_en") or 0) < MIN_PLAZOS * 60:
            return
        for donde, que, pedir in (("_plazos", "los plazos (lead_time)", self.ml.plazos),
                                  ("_sla", "el plazo de despacho (sla)", self.ml.sla)):
            try:
                envio[donde] = pedir(envio_id)
            except SinAutorizacion:
                raise
            except ErrorMl as e:
                log.info("Mercado Libre no dio %s del envío %s: %s", que, envio_id, e)
            if textos.limite_propio(envio):
                break
        dia = textos.dia_despacho(envio, self.cfg.zona)
        if dia is not None:
            log.info("Envío %s: se despacha a más tardar el %s, según %s.", envio_id, dia.isoformat(),
                     FUENTE_DICHA.get(textos.fuente_despacho(envio), "Mercado Libre"))
            if reg is not None:
                reg.pop("plazos_en", None)
            return
        if reg is not None:
            reg["plazos_en"] = self.reloj()
            log.warning("Mercado Libre no dice hasta cuándo se despacha el envío %s; le pregunto otra vez en %d min.",
                        envio_id, MIN_PLAZOS)

    def _anotar_limite(self, reg, envio):
        """Deja en lo que se recuerda de la venta hasta cuándo hay que despacharla, si Mercado Libre lo dice. True
        si su aviso ya había salido y hubo que ponerle (o cambiarle) el renglón «Despacha a más tardar»."""
        limite = textos.limite_despacho(envio, self.cfg.zona)
        fuente = textos.fuente_despacho(envio)
        if not limite or (reg.get("limite") and FIABLE[fuente] < FIABLE.get(reg.get("limite_de"), 0)):
            return False        # no lo dice, o lo que ya se sabía viene de mejor fuente que esto
        dia = textos.dia_despacho(envio, self.cfg.zona)
        if dia is not None:
            reg["dia"] = dia.isoformat()
        reg["limite_de"] = fuente
        if limite == reg.get("limite"):
            return False
        reg["limite"] = limite          # el día de dejarlo en la agencia (o de la colecta)
        if not reg.get("texto"):
            return False
        reg["texto"] = textos.con_limite(reg["texto"], limite)
        return True

    def _falta_limite(self, reg):
        """Una venta ya avisada, con el paquete en tus manos, de la que todavía no se sabe hasta cuándo se despacha."""
        return (not reg.get("limite") and not reg.get("limite_no") and not reg.get("despachado")
                and not reg.get("cancelada") and reg.get("etiqueta") not in ("no", "full", "sin_envio")
                and self.reloj() - float(reg.get("fecha") or 0) < DIAS_DESPACHO * 86400)

    def _buscar_limite(self, clave, reg):
        """A una venta que se avisó sin su «Despacha a más tardar» (Mercado Libre no lo dijo a tiempo) se lo pregunta
        otra vez, sin prisa, y lo pone en su tarjeta. Deja de preguntar cuando el paquete ya salió."""
        if self.reloj() - float(reg.get("plazos_en") or 0) < MIN_PLAZOS * 60:
            return
        envio = self._envio(reg["envio"])
        if envio is None:
            return
        if _ya_salio(envio):
            reg["limite_no"] = True
            return
        self._con_plazos(reg["envio"], envio, reg)
        if self._anotar_limite(reg, envio) and reg.get("msg"):
            self._redibujar(clave, reg)

    def _avisar_venta(self, v, reg, envio):
        self._anotar_limite(reg, envio)
        limite = reg.get("limite") or ""
        for kit in v.kits:                 # el título del kit, si ya se vio entre tus publicaciones
            v.kits[kit] = str((self.estado.d["stock"].get(kit) or {}).get("titulo") or "")
        reg["texto"] = textos.aviso_venta(v, limite, "")
        reg["resumen"] = textos.resumen_venta(v)
        texto, botones = self._tarjeta(v.clave, reg)
        numero = self.tg.enviar(texto, sonido=self.cfg.sonido, botones=botones, guardar=False)
        if numero is None and self.tg.puede_mandar:
            log.warning("No salió el aviso de la venta del envío %s; lo intento otra vez en la próxima vuelta.",
                        v.clave)
            return
        reg.update(msg=numero, avisada=True, avisada_en=self.reloj())
        self._stock_pendiente = True       # se vendió algo: a ver cómo quedó el stock
        self._descontar(v, reg)
        log.info("Venta nueva: orden(es) %s, envío %s.", ", ".join(map(str, v.ordenes)), v.envio or "-")

    def _avisar_cancelada(self, v, reg):
        if reg.get("bajada"):
            nota = "No la mandes. Ya habías mandado a imprimir su etiqueta: si ya salió, tírala."
        else:
            nota = "No la mandes ni imprimas su etiqueta."
        de_piezas = self._regresar(v, reg)
        if de_piezas:
            nota += f"\n\n{de_piezas}"
        self.tg.enviar(textos.aviso_cancelada(v, nota), sonido=self.cfg.sonido)
        if reg.get("msg"):
            self._redibujar(v.clave, reg)
        log.info("Venta cancelada: envío %s.", v.clave)

    def _vigilar(self, clave, reg, envio=None, avisada=True):
        """Ve en Mercado Libre cómo va el envío de una etiqueta que todavía no se imprime: cuándo sale, si ya la
        imprimiste desde ahí o si el envío ya no la necesita. Con avisada=False (antes del aviso) solo deja el
        estado, para que el aviso salga ya con su botón."""
        antes, cambio = reg.get("etiqueta"), False
        if self.nc is None:
            reg["etiqueta"] = "sin_nextcloud"
        else:
            if envio is None:
                envio = self._envio(reg["envio"])
                if envio is None:
                    return
            estado = str(envio.get("status") or "")
            if not reg.get("limite"):
                self._con_plazos(reg["envio"], envio, reg)
            cambio = self._anotar_limite(reg, envio)
            if textos.logistica(envio) == "fulfillment":
                reg["etiqueta"] = "full"
            elif estado in FINALES:
                reg["etiqueta"], reg["detalle"] = "no", ENVIO_DICHO.get(estado, estado)
                log.info("El envío %s ya está «%s» y su etiqueta no se imprimió aquí.", clave, estado)
            elif estado != "ready_to_ship":
                reg["libera"] = textos.libera(envio, self.cfg.zona)   # Mercado Libre todavía no la libera
            elif _ya_impresa(envio) and not reg.get("bajada"):
                reg["etiqueta"] = "por_fuera"
                log.info("La etiqueta del envío %s ya se imprimió desde Mercado Libre.", clave)
            elif antes == "pendiente":
                reg["etiqueta"] = "lista"
        if not avisada or (reg.get("etiqueta") == antes and not cambio):
            return              # sigue igual; con cambio, ya se supo hasta cuándo se despacha y va a su tarjeta
        if antes == "pendiente" and reg["etiqueta"] == "lista" and reg.get("msg") and \
                self.reloj() - float(reg.get("avisada_en") or 0) > MIN_MISMO_MENSAJE * 60:
            # ya pasó un rato desde el aviso: el botón llega en un mensaje nuevo, para que lo veas
            self.tg.editar(reg["msg"], f"{reg['texto']}\n\n🏷️ Su etiqueta ya salió: te la mandé en otro mensaje.")
            lineas = textos.con_limite(reg.get("resumen"), reg.get("limite")).split("\n")
            reg["texto"] = "\n".join(["🏷️ Ya puedes imprimir la etiqueta"] + [x for x in lineas if x])
            self._redibujar(clave, reg, nuevo=True)
            return
        self._redibujar(clave, reg)

    def _podar(self):
        limite = self.reloj() - DIAS_GUARDAR * 86400
        for clave in [c for c, r in self.envios.items() if float(r.get("fecha") or 0) < limite]:
            del self.envios[clave]

    # ------------------------------------------------------------------ el recordatorio de despacho
    def _despachos(self):
        """Los paquetes pagados que siguen en tus manos, por su día límite de despacho: (hoy, atrasados, después,
        envíos que no se pudieron ver). Cada paquete es (venta, día límite o None, cómo va su etiqueta). Lo que ya
        salió se anota, para no volver a preguntarle a Mercado Libre por él."""
        hoy_dia = datetime.fromtimestamp(self.reloj(), self.cfg.zona).date()
        desde = self.reloj() - DIAS_DESPACHO * 86400
        hoy, atrasados, despues, sin_ver = [], [], [], 0
        ventas = agrupar(self.ml.ventas(self._vendedor())).values()
        for v in sorted(ventas, key=lambda x: (x.fecha, x.ordenes[:1])):       # la venta más vieja primero
            if not v.envio or not v.pagada or v.cancelada or (v.fecha and v.fecha < desde):
                continue
            reg = self.envios.get(v.clave)
            if reg is not None and (reg.get("despachado") or reg.get("cancelada")):
                continue
            envio = self._envio(v.envio)
            if envio is None:
                sin_ver += 1
                continue
            if _ya_salio(envio):
                if reg is not None:
                    reg["despachado"] = True
                continue
            if str(envio.get("status") or "") != "ready_to_ship":
                etiqueta = "Mercado Libre aún no libera su etiqueta"
            elif _ya_impresa(envio):
                etiqueta = "etiqueta impresa"
            else:
                etiqueta = "falta imprimir su etiqueta"
            self._con_plazos(v.envio, envio)
            limite = textos.dia_despacho(envio, self.cfg.zona)
            if reg is not None and limite is not None:
                reg["dia"] = limite.isoformat()
            elif reg is not None:
                limite = _dia(reg.get("dia"))       # hoy Mercado Libre no lo dijo: vale el día que ya se sabía
            paquete = (v, limite, etiqueta)
            if limite is None or limite > hoy_dia:
                despues.append(paquete)
            elif limite == hoy_dia:
                hoy.append(paquete)
            else:
                atrasados.append(paquete)
        self.estado.guardar()
        return hoy, atrasados, despues, sin_ver

    def recordatorio(self):
        """El recordatorio de despacho: una vez al día, a partir de recordatorio_hora (y no más de
        HORAS_RECORDATORIO después, por si el add-on arranca tarde). Solo llega si hay paquetes para hoy, atrasados
        o alguno del que Mercado Libre no dijo para cuándo es (ese hay que revisarlo allá)."""
        hora = self.cfg.recordatorio_hora
        if not hora or not self.ml.autorizado:
            return
        clave = "recordatorio_sim" if self.simular else "recordatorio"
        if self.meta.get(clave) == self._hoy():
            return
        ahora = datetime.fromtimestamp(self.reloj(), self.cfg.zona)
        h, m = (int(x) for x in hora.split(":"))
        pasados = (ahora.hour * 60 + ahora.minute) - (h * 60 + m)
        if pasados < 0:
            return
        if pasados > HORAS_RECORDATORIO * 60:
            self.meta[clave] = self._hoy()          # ya es tarde para el de hoy
            self.estado.guardar()
            return
        if self.reloj() - float(self.meta.get("recordatorio_intento") or 0) < MIN_REINTENTAR * 60:
            return
        self.meta["recordatorio_intento"] = self.reloj()
        try:
            hoy, atrasados, despues, sin_ver = self._despachos()
        except SinAutorizacion:
            return                                  # la vuelta de ventas ya pide autorizar
        except ErrorMl as e:
            log.warning("No pude armar el recordatorio de despacho (%s); lo intento en %d min.", e, MIN_REINTENTAR)
            return
        if sin_ver and not (hoy or atrasados):
            log.warning("No pude ver %d envío(s) para el recordatorio de despacho; lo intento en %d min.", sin_ver,
                        MIN_REINTENTAR)
            return
        self.meta[clave] = self._hoy()
        self.meta.pop("recordatorio_intento", None)
        dudosos = textos.sin_fecha(despues)
        if hoy or atrasados or dudosos:
            self.tg.enviar(textos.aviso_despachos(hoy, atrasados, despues, sin_ver), sonido=self.cfg.sonido)
            log.info("Recordatorio de despacho: %d para hoy, %d atrasado(s), %d sin fecha.", len(hoy),
                     len(atrasados), len(dudosos))
        else:
            log.info("Recordatorio de despacho: hoy no hay paquetes por despachar.")
        self.estado.guardar()

    def _despachos_dicho(self):
        """Lo que contesta /despachos."""
        if not self.ml.autorizado:
            return "Todavía falta autorizarme en Mercado Libre: busca la liga que te mandé."
        try:
            hoy, atrasados, despues, sin_ver = self._despachos()
        except ErrorMl as e:
            return f"No pude ver tus envíos: {e}"
        texto = textos.aviso_despachos(hoy, atrasados, despues, sin_ver)
        if hoy or atrasados or textos.sin_fecha(despues):
            return texto
        return "Hoy no tienes paquetes por despachar." + (f"\n\n{texto}" if texto else "")

    # ------------------------------------------------------------------ el stock de las publicaciones
    def _leer_stock(self):
        """Cómo está el stock de tus publicaciones activas y de las que Mercado Libre pausó por agotarse:
        {clave: {"titulo", "cantidad", "nivel", "pausada", "item", "titulo_item", "titulo_completo", "producto",
        "kit"}}. La clave es la publicación o, si tiene variantes, publicación:variante (su publicación va en
        "item"). "producto" es su user product y "kit", si es un kit de Mercado Libre, los productos que lo arman.
        Una pausada a mano no cuenta: no es cosa de stock. Por una finalizada no se vuelve a preguntar hasta el día
        siguiente."""
        vendedor, minimo, actual, ahora = self._vendedor(), self.cfg.stock_minimo, {}, self.reloj()
        ids = self.ml.publicaciones(vendedor)
        cerradas = self.meta.get("stock_cerradas")
        cerradas = {i: t for i, t in cerradas.items() if i in ids} if isinstance(cerradas, dict) else {}
        for item_id in ids:
            if ahora - float(cerradas.get(item_id) or 0) < HORAS_CERRADA * 3600:
                continue
            item = self.ml.publicacion(item_id)
            como = str(item.get("status") or "")
            if como == "closed":
                cerradas[item_id] = ahora
                continue
            cerradas.pop(item_id, None)
            agotada = como == "paused" and "out_of_stock" in (item.get("sub_status") or [])
            if como != "active" and not agotada:
                continue
            variantes = [x for x in item.get("variations") or [] if isinstance(x, dict) and x.get("id")]
            kit = _componentes(item)
            if variantes:
                partes = [(f"{item_id}:{x['id']}", x, x.get("available_quantity")) for x in variantes]
            else:
                partes = [(item_id, None, item.get("available_quantity"))]
            for clave, variante, cantidad in partes:
                try:
                    n = max(int(cantidad or 0), 0)
                except (TypeError, ValueError):
                    n = 0
                nivel = "agotado" if (n == 0 or agotada) else "bajo" if n <= minimo else "ok"
                actual[clave] = {"titulo": textos.nombre_publicacion(item, variante), "cantidad": n,
                                 "nivel": nivel, "pausada": agotada, "item": item_id,
                                 "titulo_item": textos.nombre_publicacion(item),
                                 "titulo_completo": textos.limpiar(item.get("title"), 200),
                                 "producto": str((variante or {}).get("user_product_id")
                                                 or item.get("user_product_id") or ""), "kit": kit}
        self.meta["stock_cerradas"] = cerradas
        return actual

    def revisar_stock(self, forzar=False):
        """Revisa el stock de tus publicaciones (después de cada venta o de cambiar una pieza y, además, cada hora)
        y avisa de la que bajó a stock_minimo o se agotó, y de las que ofrecen más piezas de las que tienes en
        físico. Devuelve cómo está cada una, o None si no tocaba revisar o no se pudo."""
        if not (self.cfg.stock_minimo or self.piezas) or not self.ml.autorizado:
            return None
        ahora = self.reloj()
        toca = ahora - float(self.meta.get("stock_revisado") or 0) >= MIN_REVISAR_STOCK * 60
        if not (forzar or self._stock_pendiente or toca):
            return None
        self._stock_pendiente = False
        self.meta["stock_revisado"] = ahora
        sin_permiso = self._clave_sin_permiso()
        try:
            try:
                actual = self._leer_stock()
            except SinPermiso:
                if self.meta.get(sin_permiso) and not forzar:
                    raise
                self.ml.renovar()       # por si el permiso es nuevo y el token es de antes de dárselo
                actual = self._leer_stock()
        except SinPermiso:
            if not self.meta.get(sin_permiso):
                self.meta[sin_permiso] = True
                log.warning("La app de Mercado Libre no tiene permiso para ver tus publicaciones: no hay avisos de "
                            "stock. Falta «Publicación y sincronización» en lectura.")
                if not forzar:
                    self.tg.enviar("⚠️ Ventas Mercado Libre: no puedo avisarte del stock.\n\n" + PERMISO_STOCK)
            self.estado.guardar()
            return None
        except SinAutorizacion:
            self.estado.guardar()
            return None                 # la vuelta de ventas pide autorizar
        except ErrorMl as e:
            log.warning("No pude revisar el stock (%s); lo intento en %d min.", e, MIN_REINTENTAR)
            self.meta["stock_revisado"] = ahora - (MIN_REVISAR_STOCK - MIN_REINTENTAR) * 60
            self.estado.guardar()
            return None
        self.meta.pop(sin_permiso, None)
        if self.cfg.stock_minimo:
            self._avisar_stock(actual)
        self._avisar_piezas(actual)
        self.estado.guardar()
        return actual

    def _clave_sin_permiso(self):
        """Dónde se anota que ya se avisó que falta el permiso (aparte en simulación, que no manda avisos)."""
        return "stock_sin_permiso_sim" if self.simular else "stock_sin_permiso"

    def _avisar_stock(self, actual):
        """La primera vez dice de una vez todo lo que ya está bajo; después, solo lo que cambia: una publicación
        que baja a stock_minimo (un aviso, no uno por cada pieza que se vende) o que se agota."""
        minimo, previo = self.cfg.stock_minimo, self.estado.d["stock"]
        if self.simular or not self.meta.get("stock_inicio"):
            bajos = sorted((p for p in actual.values() if p["nivel"] != "ok"),
                           key=lambda p: (p["cantidad"], p["titulo"]))
            if bajos:
                self.tg.enviar("\n".join([f"📉 Publicaciones con {minimo} piezas o menos:"]
                                         + [textos.renglon_stock(p) for p in bajos]
                                         + ["", f"Te aviso cuando otra baje a {minimo}."]))
            log.info("Stock: %d publicación(es), %d con %d piezas o menos.", len(actual), len(bajos), minimo)
            if self.simular:
                return                  # la simulación no gasta el primer aviso del modo normal
            self.meta["stock_inicio"] = self.reloj()
        else:
            avisos = []                 # (piezas, título, texto): primero lo agotado
            for clave, p in actual.items():
                antes = (previo.get(clave) or {}).get("nivel")
                if p["nivel"] == "agotado" and antes != "agotado":
                    pausada = " (Mercado Libre la pausó)" if p["pausada"] else ""
                    avisos.append((0, p["titulo"], f"⛔ Se agotó: {p['titulo']}{pausada}"))
                elif p["nivel"] == "bajo" and antes in (None, "ok"):
                    cuantas = "Queda 1 pieza" if p["cantidad"] == 1 else f"Quedan {p['cantidad']} piezas"
                    avisos.append((p["cantidad"], p["titulo"], f"📉 {cuantas} de: {p['titulo']}"))
            if avisos:
                self.tg.enviar("\n".join(texto for _, _, texto in sorted(avisos)))
                log.info("Stock: %d aviso(s) de publicaciones con poco stock o agotadas.", len(avisos))
        self.estado.d["stock"] = {c: {"nivel": p["nivel"], "cantidad": p["cantidad"], "titulo": p["titulo"]}
                                  for c, p in actual.items()}

    def _stock_dicho(self):
        """Lo que contesta /stock."""
        if not self.cfg.stock_minimo:
            return "Los avisos de stock están apagados (stock_minimo en 0)."
        if not self.ml.autorizado:
            return "Todavía falta autorizarme en Mercado Libre: busca la liga que te mandé."
        actual = self.revisar_stock(forzar=True)
        if actual is None:
            if self.meta.get(self._clave_sin_permiso()):
                return PERMISO_STOCK
            return "No pude revisar tu stock ahora; intenta en un rato."
        if not actual:
            return "No veo publicaciones activas."
        orden = sorted(actual.values(), key=lambda p: (p["cantidad"], p["titulo"]))
        return "\n".join(["Stock de tus publicaciones:"]
                         + [textos.renglon_stock(p) + (" ⚠️" if p["nivel"] != "ok" else "") for p in orden])

    # ------------------------------------------------------------------ las piezas en físico
    @property
    def piezas(self):
        """{clave: {"nombre", "cantidad", "minimo"?, "nivel", "sobra"}}: lo que tienes para vender de cada pieza."""
        return self.estado.d["piezas"]

    def _receta(self, item_id, titulo):
        """Qué piezas usa esa publicación: lo que corregiste con /receta o, si no, lo que dice su título."""
        corregida = self.estado.d["recetas"].get(str(item_id))
        if isinstance(corregida, dict):
            return {c: int(n) for c, n in corregida.items() if c in self.piezas}
        return inventario.receta_del_titulo(titulo, list(self.piezas))

    def _minimo(self, p):
        return p["minimo"] if p.get("minimo") is not None else self.cfg.pieza_minima

    def _nivel(self, p):
        """Anota cómo anda esa pieza («ok», «baja» o «agotada») y devuelve True si acaba de empeorar, para
        avisarlo una sola vez. Con el mínimo en 0 no hay avisos de esa pieza."""
        minimo, n = self._minimo(p), inventario.hay(p)
        nivel = "ok" if not minimo or n > minimo else "agotada" if n == 0 else "baja"
        peor = PEOR.index(nivel) > PEOR.index(p.get("nivel") if p.get("nivel") in PEOR else "ok")
        p["nivel"] = nivel
        return peor

    def _descontar(self, v, reg):
        """Con una venta nueva (ya avisada), descuenta sus piezas de lo que tienes y avisa si alguna quedó baja o
        se acabó. Lo descontado se anota en el envío, por si la venta se cancela."""
        if self.simular or not self.piezas:
            return
        usadas = {}
        for item_id, titulo, cantidad in v.items:
            for clave, n in self._receta(item_id, titulo).items():
                usadas[clave] = usadas.get(clave, 0) + n * cantidad
        if not usadas:
            return
        avisos = []
        for clave, n in usadas.items():
            p = self.piezas[clave]
            p["cantidad"] = int(p.get("cantidad") or 0) - n
            if self._nivel(p):
                avisos.append(f"📦 {inventario.quedan(p)} en físico.")
        reg["piezas"] = usadas
        log.info("Venta del envío %s: descontadas %d pieza(s) de %d tipo(s).", v.clave, sum(usadas.values()),
                 len(usadas))
        if avisos:
            self.tg.enviar("\n".join(avisos + ["Con /piezas ves para cuánto alcanza en cada publicación."]))

    def _regresar(self, v, reg):
        """Venta cancelada: si el paquete no había salido, regresa sus piezas a lo que tienes. Devuelve qué decir
        de eso en el aviso de la cancelación ("" si esa venta no descontó piezas)."""
        usadas = {c: int(n) for c, n in (reg.get("piezas") or {}).items() if c in self.piezas}
        if not usadas or self.simular:
            return ""
        cuales = inventario.dicha(usadas, self.piezas)
        envio = self._envio(v.envio) if v.envio else None
        if envio is None and v.envio:
            return (f"No supe si el paquete ya había salido, así que no regresé sus piezas ({cuales}). Si no salió, "
                    "súmalas con /piezas.")
        estado, sub = str((envio or {}).get("status") or ""), str((envio or {}).get("substatus") or "")
        if (reg.get("despachado") or estado in ("shipped", "delivered", "not_delivered")
                or (estado == "ready_to_ship" and sub in EN_PAQUETERIA)):
            return (f"El paquete ya había salido, así que no regresé sus piezas ({cuales}). Cuando vuelva, súmalas "
                    "con /piezas.")
        for clave, n in usadas.items():
            p = self.piezas[clave]
            p["cantidad"] = int(p.get("cantidad") or 0) + n
            self._nivel(p)
        reg.pop("piezas", None)
        self._stock_pendiente = True
        return f"Regresé sus piezas a lo que tienes en físico: {cuales}."

    def _por_publicacion(self, actual):
        """De lo que se leyó del stock, por publicación: {número: {"titulo", "completo", "ofrece", "receta",
        "corregida", "alcanza", "kit"}}, y cuántas piezas de cada tipo ofrecen entre todas.

        En Mercado Libre el stock es del producto, no de la publicación, así que no se cuenta dos veces lo mismo:
        dos publicaciones del mismo producto (dos condiciones de venta) ofrecen las mismas piezas, y un kit de
        Mercado Libre no tiene stock propio: el suyo sale del de los productos que lo arman. Si todos esos
        productos tienen su publicación, lo que usa el kit es lo que usan ellas."""
        pubs, ofrecidas, de_producto = {}, {}, {}
        for p in actual.values():
            d = pubs.setdefault(p["item"], {"titulo": p["titulo_item"], "completo": p["titulo_completo"],
                                            "ofrece": 0, "repetidas": 0, "kit": p.get("kit")})
            d["ofrece"] += p["cantidad"]
            if p.get("producto") and p.get("kit") is None:
                if de_producto.setdefault(p["producto"], p["item"]) != p["item"]:
                    d["repetidas"] += p["cantidad"]      # ya las ofrece otra publicación del mismo producto
        sueltas = [i for i, d in pubs.items() if d["kit"] is None]
        for item_id in sueltas + [i for i in pubs if i not in sueltas]:
            d = pubs[item_id]
            d["corregida"] = isinstance(self.estado.d["recetas"].get(item_id), dict)
            partes = [(pubs[de_producto[up]]["receta"], n) for up, n in d["kit"] or [] if up in de_producto]
            if d["kit"] and len(partes) == len(d["kit"]) and not d["corregida"]:
                d["receta"] = {}
                for receta, n in partes:
                    for clave, m in receta.items():
                        d["receta"][clave] = d["receta"].get(clave, 0) + m * n
            else:
                d["receta"] = self._receta(item_id, d["completo"])
            d["alcanza"] = inventario.alcanza(d["receta"], self.piezas)
            if d["kit"] is None:
                ya = set()
            elif d["kit"]:                 # las piezas que ya ofrecen las publicaciones de sus productos
                ya = {clave for receta, _ in partes for clave in receta}
            else:                          # no se sabe qué productos lo arman: las que ya ofrece alguna otra
                ya = {clave for i in sueltas for clave in pubs[i]["receta"]}
            for clave, n in d["receta"].items():
                if clave not in ya:
                    ofrecidas[clave] = ofrecidas.get(clave, 0) + (d["ofrece"] - d["repetidas"]) * n
        return pubs, ofrecidas

    def _avisar_piezas(self, actual):
        """Después de ver el stock: de una pieza recién dada de alta dice cuántas publicaciones la usan (así se ve
        si su nombre salió en los títulos); avisa de la publicación que sigue a la venta y ya no tiene piezas que
        la surtan, y de la pieza de la que tus publicaciones ofrecen más de lo que hay. Una vez cada cosa, hasta
        que se arregle y vuelva a pasar."""
        if not self.piezas:
            return
        pubs, ofrecidas = self._por_publicacion(actual)
        nuevas = [c for c in self.meta.pop("piezas_nuevas", None) or [] if c in self.piezas]
        if nuevas:
            lineas = []
            for clave in nuevas:
                p, usan = self.piezas[clave], sum(1 for d in pubs.values() if clave in d["receta"])
                ofrece, hay = int(ofrecidas.get(clave) or 0), inventario.hay(p)
                if not usan:
                    lineas.append(f"⚠️ {p['nombre']}: ninguna de tus publicaciones la nombra en su título, así que "
                                  "ninguna venta la descuenta. Ponle el nombre con el que sale en los títulos, o "
                                  "dime qué publicación la usa con /receta.")
                    continue
                linea = (f"{p['nombre']}: la usa{'n' if usan > 1 else ''} {usan} de tus publicaciones, que "
                         f"ofrece{'n' if usan > 1 else ''} {ofrece}")
                lineas.append(f"{linea}: más de las {hay} que tienes. ⚠️" if ofrece > hay else f"{linea}.")
            self.tg.enviar("\n".join(lineas + ["Con /piezas ves qué usa cada una y lo corriges si hace falta."]),
                           siempre=True)
        if self.simular:
            return
        avisos, antes, sin_alcance = [], set(self.meta.get("no_alcanza") or []), set()
        for item_id, d in sorted(pubs.items(), key=lambda x: (x[1]["titulo"], x[0])):
            if d["alcanza"] != 0 or d["ofrece"] <= 0:
                continue
            sin_alcance.add(item_id)
            if item_id in antes:
                continue
            falta = ", ".join(f"{inventario.hay(self.piezas[c])} de {self.piezas[c]['nombre']}"
                              for c, n in d["receta"].items() if inventario.hay(self.piezas[c]) < n)
            avisos.append(f"⛔ Ya no alcanza para: {d['titulo']}\nUsa {inventario.dicha(d['receta'], self.piezas)} y "
                          f"en físico hay {falta}. Mercado Libre la sigue ofreciendo ({d['ofrece']}): bájale el "
                          "stock o páusala.")
        self.meta["no_alcanza"] = sorted(sin_alcance)
        de_mas = []
        for clave in sorted(self.piezas):
            p = self.piezas[clave]
            ofrece, hay = int(ofrecidas.get(clave) or 0), inventario.hay(p)
            sobra = ofrece > hay
            if sobra and not p.get("sobra") and clave not in nuevas:
                de_mas.append(f"⚠️ Ofreces más {p['nombre']} del que tienes: {ofrece} en tus publicaciones y {hay} "
                              "en físico.")
            p["sobra"] = sobra
        cuantos = len(avisos) + len(de_mas)
        if de_mas:
            avisos.append("\n".join(de_mas + ["Con /piezas ves para cuánto alcanza en cada publicación."]))
        if avisos:
            self.tg.enviar("\n\n".join(avisos))
            log.info("Piezas: %d aviso(s) de publicaciones que ofrecen más de lo que hay.", cuantos)

    def _piezas_dicho(self, pedido=""):
        """/piezas: lo que tienes de cada pieza y qué usa cada publicación, numeradas para /receta. Con algo
        después («/piezas polipropileno 40», «+50», «-2», «min 15», «borrar»), cambia la cuenta de esa pieza."""
        if pedido.strip():
            return self._cambiar_pieza(pedido)
        if not self.piezas:
            return SIN_PIEZAS
        if not self.ml.autorizado:
            return inventario.resumen(self.piezas, None, {}, self.cfg.pieza_minima,
                                      "No veo tus publicaciones: todavía falta autorizarme en Mercado Libre (busca "
                                      "la liga que te mandé).")
        actual = self.revisar_stock(forzar=True)
        if actual is None:
            return inventario.resumen(self.piezas, None, {}, self.cfg.pieza_minima,
                                      PERMISO_STOCK if self.meta.get(self._clave_sin_permiso()) else "")
        pubs, ofrecidas = self._por_publicacion(actual)
        orden = sorted(pubs.items(), key=lambda x: (inventario.normal(x[1]["titulo"]), x[0]))
        self.meta["lista_recetas"] = [[item_id, d["titulo"], d["completo"]]
                                      for item_id, d in orden[:inventario.MAX_LISTA]]
        self.estado.guardar()
        filas = [(d["titulo"], d["ofrece"], d["receta"], d["alcanza"], d["corregida"],
                  inventario.sin_reconocer(d["completo"], list(self.piezas)), d["kit"] is not None)
                 for _, d in orden]
        return inventario.resumen(self.piezas, filas, ofrecidas, self.cfg.pieza_minima)

    def _cambiar_pieza(self, pedido):
        """Fija, suma o resta lo que tienes de una pieza, cambia su mínimo o deja de llevarla."""
        try:
            clave, nombre, que, numero = inventario.leer_pieza(pedido)
        except inventario.ErrorPiezas as e:
            return str(e)
        p = self.piezas.get(clave)
        nueva = p is None
        if nueva:
            if que != "fijar":
                return (f"No llevo ninguna pieza «{nombre}». Para empezar a llevarla, dime cuántas tienes: "
                        f"/piezas {nombre} 40")
            if len(self.piezas) >= MAX_PIEZAS:
                return f"Ya llevas {MAX_PIEZAS} piezas; borra alguna antes de agregar otra."
            p = {"nombre": nombre, "cantidad": 0}
        antes = int(p.get("cantidad") or 0)
        if que == "borrar":
            del self.piezas[clave]
            self.estado.guardar()
            return f"Ya no llevo la cuenta de {p['nombre']}."
        cantidad = numero if que == "fijar" else antes + numero if que == "sumar" else antes
        if abs(cantidad) > inventario.MAX_CANTIDAD:
            return "Ese número es demasiado grande."
        if que == "minimo":
            p["minimo"] = numero
        p["cantidad"] = cantidad
        texto = f"{p['nombre']}: {antes} → {cantidad} en físico." if que == "sumar" else \
            f"{p['nombre']}: {cantidad} en físico."
        self.piezas[clave] = p
        self._nivel(p)
        minimo = self._minimo(p)
        if not minimo:
            texto += " No te aviso cuando queden pocas." if que == "minimo" else ""
        elif p["nivel"] == "ok":
            texto += f" Te aviso cuando queden {minimo} o menos."
        elif p["nivel"] == "baja":
            texto += f" Ya son {minimo} o menos; te aviso cuando se acaben."
        if nueva:                          # en cuanto vea tus publicaciones, dice cuántas la usan
            self.meta["piezas_nuevas"] = [c for c in self.meta.get("piezas_nuevas") or [] if c != clave] + [clave]
        self._stock_pendiente = True       # a ver si alcanza para lo que ofrecen tus publicaciones
        self.estado.guardar()
        return texto

    def _receta_dicho(self, pedido):
        """/receta N …: corrige qué piezas usa la publicación N de la lista de /piezas."""
        m = re.fullmatch(r"\s*(\d{1,3})\s+(.+?)\s*", str(pedido or ""), re.DOTALL)
        if not m:
            return ("Así se usa, con el número que tiene la publicación en /piezas:\n"
                    + inventario.EJEMPLOS_RECETA)
        lista = self.meta.get("lista_recetas") or []
        if not lista:
            return "Primero mándame /piezas para ver el número de cada publicación."
        n = int(m.group(1))
        if not 1 <= n <= len(lista):
            return f"Ese número no está en la lista de /piezas (va del 1 al {len(lista)})."
        item_id, titulo, completo = lista[n - 1]
        recetas, que = self.estado.d["recetas"], inventario.normal(m.group(2))
        if que == "auto":
            recetas.pop(item_id, None)
            receta = self._receta(item_id, completo)
            texto = (f"{titulo}: otra vez lo que dice su título, {inventario.dicha(receta, self.piezas)}." if receta
                     else f"{titulo}: otra vez lo que dice su título, y ahí no veo ninguna pieza.")
        elif que == "nada":
            recetas[item_id] = {}
            texto = f"{titulo}: ya no descuenta piezas."
        else:
            try:
                recetas[item_id] = inventario.leer_receta(m.group(2), self.piezas)
            except inventario.ErrorPiezas as e:
                return str(e)
            texto = f"{titulo}: ahora usa {inventario.dicha(recetas[item_id], self.piezas)}."
        self._stock_pendiente = True
        self.estado.guardar()
        return texto

    # ------------------------------------------------------------------ la tarjeta (el mensaje con el botón)
    def _linea(self, reg, prueba=False):
        """El renglón de abajo de la tarjeta: cómo va la etiqueta."""
        e = reg.get("etiqueta") or reg.get("estado")
        d = textos.limpiar(reg.get("detalle"), 200)
        h = textos.hora(reg["hora"], self.cfg.zona) if reg.get("hora") else ""
        carpeta = self.cfg.nc_carpeta
        if reg.get("cancelada"):
            return "🚫 Se canceló: no la mandes." + (" Si su etiqueta ya salió, tírala." if reg.get("bajada") else "")
        lineas = {
            "pendiente": ("🏷️ Mercado Libre todavía no libera la etiqueta"
                          + (f" (la libera el {reg['libera']})" if reg.get("libera") else "")
                          + "; te la mando aquí en cuanto salga."),
            "lista": "🏷️ Etiqueta lista para imprimir.",
            "no_baja": (f"❌ Mercado Libre no me dio la etiqueta ({d}). Intenta otra vez en un rato o imprímela "
                        "desde Mercado Libre."),
            "bajando": "⏳ Bajando la etiqueta de Mercado Libre…",
            "en_cola": (f"📨 La mandé a la impresora a las {h}." if prueba else
                        f"📨 La mandé a la impresora a las {h}. En Mercado Libre ya cuenta como impresa."),
            "imprimiendo": f"🖨️ Imprimiendo ({d})…" if d else "🖨️ Imprimiendo…",
            "esperando": f"⏳ No sale: la impresora {d}. Si no se arregla, Impresión la cancela en un rato.",
            "impresa": (f"✅ Impresa a las {h}. Así van a salir las etiquetas." if prueba else
                        f"✅ Impresa a las {h}."),
            "fallo": f"❌ No se imprimió: {d}. Quedó en «{carpeta}/No impresos».",
            "rechazado": f"❌ Impresión no la imprimió: {d}.",
            "cancelado": f"🚫 Se canceló la impresión ({d})." if d else "🚫 Se canceló la impresión.",
            "perdido": "⚠️ Impresión se reinició y no sé si salió completa: revisa la impresora.",
            "simulado": "🧪 Impresión está en simulación: no salió nada.",
            "sin_respuesta": ("⚠️ Impresión no me ha dicho nada. Revisa que esté prendido y en la versión 0.4.0 o más "
                              f"nueva; el archivo sigue en «{carpeta}»."),
            "no_sube": f"❌ No pude dejarla en Nextcloud ({d}).",
            "interrumpido": "⚠️ Se interrumpió mientras la mandaba a imprimir: vuelve a intentarlo.",
            "por_fuera": "🏷️ Ya la imprimiste desde Mercado Libre.",
            "no": (f"📦 Ya no hay etiqueta que imprimir: el envío está {d}." if d else
                   "📦 Ya no hay etiqueta que imprimir."),
            "full": "📦 Va desde Full: la manda Mercado Libre.",
            "sin_envio": "🤝 No lleva envío de Mercado Libre: acuerda la entrega con el comprador.",
            "sin_nextcloud": "🏷️ Imprime su etiqueta desde Mercado Libre.",
        }
        return lineas.get(e, "")

    def _tarjeta(self, clave, reg):
        linea = self._linea(reg)
        texto = f"{reg.get('texto') or ''}\n\n{linea}".strip() if linea else str(reg.get("texto") or "")
        boton = None if reg.get("cancelada") else BOTONES.get(reg.get("etiqueta"))
        return texto, ([(boton, f"imp:{clave}")] if boton else None)

    def _redibujar(self, clave, reg, nuevo=False, sonido=False):
        """Cambia la tarjeta de la venta; si ya no se puede (la borraste) o se pide nuevo, manda otra."""
        texto, botones = self._tarjeta(clave, reg)
        if not nuevo and reg.get("msg") and self.tg.editar(reg["msg"], texto, botones):
            reg.pop("redibujar", None)
            return
        numero = self.tg.enviar(texto, sonido=sonido, botones=botones, guardar=False)
        if numero:
            reg["msg"] = numero
            reg.pop("redibujar", None)
        elif self.tg.puede_mandar:
            reg["redibujar"] = True            # Telegram no contestó: se intenta en la próxima vuelta

    def _redibujar_pendientes(self):
        for clave, reg in self.envios.items():
            if reg.get("redibujar"):
                self._redibujar(clave, reg)

    # ------------------------------------------------------------------ el botón «Imprimir»
    def _imprimir(self, clave, cb):
        reg = self.envios.get(clave)
        if self.simular:
            self.tg.contestar(cb, "Estoy en simulación: no bajo etiquetas.")
            return
        if reg is None or not reg.get("envio"):
            self.tg.contestar(cb, "Ya no tengo esa venta (pasó mucho tiempo).")
            return
        if reg.get("cancelada"):
            self.tg.contestar(cb, "Esa venta se canceló: no imprimo su etiqueta.")
            self._redibujar(clave, reg)
            return
        if self.nc is None:
            self.tg.contestar(cb, "Sin Nextcloud no puedo mandarla a imprimir.")
            return
        if reg.get("etiqueta") in EN_CURSO and self.reloj() - float(reg.get("hora") or 0) < SEG_SIN_RESPUESTA:
            self.tg.contestar(cb, "Ya la estoy mandando a imprimir.")
            return
        self.tg.contestar(cb, "Bajando la etiqueta…")
        self._cambiar(clave, reg, "bajando")
        envio = self._envio(reg["envio"])
        if envio is not None and str(envio.get("status") or "") in FINALES:
            estado = str(envio.get("status"))
            self._cambiar(clave, reg, "no", ENVIO_DICHO.get(estado, estado))
            return
        try:
            pdf = self.ml.etiqueta(reg["envio"])
        except SinAutorizacion:
            self._cambiar(clave, reg, "no_baja", "ya no acepta la autorización del add-on")
            self.pedir_autorizacion(vencida=True)
            return
        except ErrorMl as e:
            log.warning("La etiqueta del envío %s no bajó (%s).", clave, e)
            self._cambiar(clave, reg, "no_baja", str(e))
            return
        reg["bajada"] = True            # desde aquí Mercado Libre ya la cuenta como impresa
        reg["veces"] = vez = int(reg.get("veces") or 0) + 1
        base = textos.con_opciones(reg.get("archivo") or f"ML {clave}.pdf", self.cfg.etiqueta_opciones)
        nombre = textos.nombre_vez(base, vez)
        problema = self._subir(nombre, pdf)
        if problema:
            self._cambiar(clave, reg, "no_sube", problema)
            return
        reg["impresion"] = {"id": textos.id_aviso(nombre), "desde": self.reloj()}
        self._cambiar(clave, reg, "en_cola")
        log.info("Etiqueta del envío %s a «%s» (%d KB, vez %d).", clave, self.cfg.nc_carpeta, len(pdf) // 1024, vez)

    def _subir(self, nombre, pdf):
        """Deja el archivo en «Imprimir». None si quedó (o ya estaba); si no, qué pasó, para la tarjeta."""
        try:
            self.nc.subir(self.cfg.nc_carpeta, nombre, pdf)
        except YaExiste:
            log.info("Ese archivo ya estaba en «%s»: Impresión lo toma de ahí.", self.cfg.nc_carpeta)
        except FaltaCarpeta:
            return f"no encuentro la carpeta «{self.cfg.nc_carpeta}»; ¿se dejó de compartir con el usuario del add-on?"
        except AccesoNegado:
            return "rechazó el usuario o la contraseña del add-on; revisa nc_usuario y nc_clave"
        except Exception as e:  # noqa: BLE001
            log.error("No pude dejar un archivo en Nextcloud: %s", e)
            return str(e)
        return None

    def _cambiar(self, clave, reg, estado, detalle=""):
        reg.update(etiqueta=estado, detalle=detalle, hora=self.reloj())
        self._redibujar(clave, reg)
        self.estado.guardar()

    # ------------------------------------------------------------------ lo que avisa Impresión
    def aviso_impresion(self, d):
        """Un evento impresion_aviso: {"id", "estado", "detalle"?}. Cambia la tarjeta de esa etiqueta."""
        if not isinstance(d, dict):
            return
        aviso, estado = str(d.get("id") or ""), DE_IMPRESION.get(str(d.get("estado") or ""))
        if not aviso or not estado:
            return
        detalle = textos.limpiar(d.get("detalle"), 200)
        p = self.meta.get("prueba")
        if isinstance(p, dict) and p.get("id") == aviso:
            p.update(estado=estado, detalle=detalle, hora=self.reloj())
            self._redibujar_prueba()
            self.estado.guardar()
            return
        for envios in (self.estado.d["envios"], self.estado.d["envios_sim"]):
            for clave, reg in envios.items():
                if (reg.get("impresion") or {}).get("id") == aviso:
                    reg.update(etiqueta=estado, detalle=detalle, hora=self.reloj())
                    self._redibujar(clave, reg)
                    self.estado.guardar()
                    log.info("Impresión dice que la etiqueta del envío %s está «%s».", clave, estado)
                    return
        log.info("Llegó un aviso de Impresión de un archivo que no es de este add-on.")

    def revisar_impresiones(self):
        """Si Impresión no dice nada de una etiqueta en unos minutos, lo dice en la tarjeta."""
        ahora = self.reloj()
        cambio = False
        for clave, reg in self.envios.items():
            if ahora - float(reg.get("hora") or ahora) <= SEG_SIN_RESPUESTA:
                continue
            if reg.get("etiqueta") == "en_cola":
                reg.update(etiqueta="sin_respuesta", hora=ahora)
                self._redibujar(clave, reg)
                cambio = True
                log.warning("Impresión no ha avisado nada de la etiqueta del envío %s.", clave)
            elif reg.get("etiqueta") == "bajando":      # el add-on se detuvo a la mitad: que se pueda volver a apretar
                reg.update(etiqueta="interrumpido", hora=ahora)
                self._redibujar(clave, reg)
                cambio = True
        p = self.meta.get("prueba")
        if isinstance(p, dict) and p.get("estado") == "en_cola" and ahora - float(p.get("hora") or ahora) > \
                SEG_SIN_RESPUESTA:
            p.update(estado="sin_respuesta", hora=ahora)
            self._redibujar_prueba()
            cambio = True
        if cambio:
            self.estado.guardar()

    # ------------------------------------------------------------------ Telegram: botones y comandos
    def telegram(self, u, viejo=False):
        """Una actualización de Telegram (un botón o un mensaje)."""
        if isinstance(u.get("callback_query"), dict):
            self._boton(u["callback_query"], viejo)
        elif isinstance(u.get("message"), dict):
            self._mensaje(u["message"])
        if isinstance(u.get("update_id"), int):
            self.meta["tg_desde"] = u["update_id"] + 1
            self.estado.guardar()

    def _es_mio(self, chat):
        try:
            return self.tg.chat is not None and int(chat) == int(self.tg.chat)
        except (TypeError, ValueError):
            return False

    def _boton(self, cb, viejo):
        cbid = cb.get("id")
        chat = ((cb.get("message") or {}).get("chat") or {}).get("id")
        if not self._es_mio(chat):
            log.warning("Ignoré un botón de un chat que no es el configurado.")
            self.tg.contestar(cbid, "")
            return
        if viejo:
            # puede ser de cuando el add-on estaba apagado: mejor no imprimir algo que pediste hace rato
            self.tg.contestar(cbid, "Me acabo de reiniciar: si todavía la quieres, apriétalo otra vez.")
            return
        dato = str(cb.get("data") or "")
        if dato == "prueba":
            self._imprimir_prueba(cbid)
        elif dato.startswith("imp:"):
            self._imprimir(dato[4:], cbid)
        else:
            self.tg.contestar(cbid, "")

    def _mensaje(self, m):
        chat = (m.get("chat") or {}).get("id")
        texto = str(m.get("text") or "").strip()
        comando = texto.split()[0].split("@")[0].lower() if texto.startswith("/") else ""
        if not self._es_mio(chat):
            if self.tg.chat is None and comando == "/start" and chat is not None:
                self.tg.contestar_a(chat, f"Tu número de chat es {chat}. Ponlo en «Chat de Telegram» "
                                          "(telegram_chat) en la configuración del add-on y reinícialo.",
                                    tema=m.get("message_thread_id"))
            else:
                log.warning("Ignoré un mensaje de un chat que no es el configurado.")
            return
        if comando in ("/start", "/ayuda", "/help"):
            self.tg.enviar(AYUDA, siempre=True)
        elif comando == "/ultimas":
            self.tg.enviar(self._ultimas(), siempre=True)
        elif comando == "/despachos":
            self.tg.enviar(self._despachos_dicho(), siempre=True)
        elif comando == "/stock":
            self.tg.enviar(self._stock_dicho(), siempre=True)
        elif comando in ("/piezas", "/pieza", "/receta"):
            pedido = texto.split(None, 1)[1] if len(texto.split(None, 1)) > 1 else ""
            self.tg.enviar(self._receta_dicho(pedido) if comando == "/receta" else self._piezas_dicho(pedido),
                           siempre=True)
        elif comando == "/autorizar":
            self.pedir_autorizacion(forzar=True, renovar=True)
        elif texto:
            self.tg.enviar("No entiendo mensajes, solo los botones y los comandos.\n\n" + AYUDA, siempre=True)

    def _ultimas(self):
        if not self.ml.autorizado:
            return "Todavía falta autorizarme en Mercado Libre: busca la liga que te mandé."
        try:
            ventas = sorted(agrupar(self.ml.ventas(self._vendedor(), limite=20)).values(), key=lambda x: x.fecha,
                            reverse=True)[:5]
        except ErrorMl as e:
            return f"No pude ver tus ventas: {e}"
        if not ventas:
            return "No veo ventas recientes."
        lineas = ["Tus últimas ventas:"]
        for v in ventas:
            reg = self.envios.get(v.clave) or self.estado.d["envios"].get(v.clave)
            if v.cancelada:
                como = "cancelada"
            elif reg is None or reg.get("base"):
                como = "de antes del add-on"
            else:
                como = CORTO.get(reg.get("etiqueta"), "?")
                if reg.get("limite") and reg.get("etiqueta") not in ("no", "full", "sin_envio"):
                    como += f" · despacha a más tardar {reg['limite']}"
            titulo = textos.limpiar(v.productos[0][0], 40) if v.productos else "?"
            piezas = sum(c for _, c, _ in v.productos) or 1
            lineas.append(f"• {textos.cuando(v.fecha, self.cfg.zona)} · {titulo} × {piezas} · {como}")
        return "\n".join(lineas)

    # ------------------------------------------------------------------ probar y la hoja de prueba
    def probar(self):
        """Revisa Mercado Libre, Nextcloud y Telegram, y manda el resultado a tu chat (aun en simulación). Con
        Nextcloud, además ofrece imprimir una hoja de prueba con el mismo camino que las etiquetas."""
        lineas = ["🧪 Ventas Mercado Libre: prueba"]
        if not self.ml.autorizado:
            lineas.append("Mercado Libre: falta autorizarlo (te mando la liga en otro mensaje).")
        else:
            try:
                yo = self.ml.yo()
                lineas.append(f"Mercado Libre: conectado como {textos.limpiar(yo.get('nickname'), 40) or '¿?'}.")
                ventas = sorted(agrupar(self.ml.ventas(yo["id"], limite=10)).values(), key=lambda x: x.fecha,
                                reverse=True)
                lineas.append(f"Últimas ventas ({min(len(ventas), 5)} de {len(ventas)}):")
                for v in ventas[:5]:
                    envio = self._envio(v.envio) if v.envio else None
                    lineas.append("• " + textos.resumen_prueba(v, envio, self.cfg.zona))
            except SinAutorizacion:
                lineas.append("Mercado Libre: ❌ ya no acepta la autorización (te mando la liga para renovarla).")
            except ErrorMl as e:
                lineas.append(f"Mercado Libre: ❌ {e}")
        ve = False
        if self.nc is None:
            lineas.append("Nextcloud: sin configurar; las etiquetas no se mandan a imprimir.")
        else:
            try:
                ve = self.nc.existe(self.cfg.nc_carpeta)
                lineas.append(f"Nextcloud: {'veo' if ve else '❌ no veo'} la carpeta «{self.cfg.nc_carpeta}».")
            except Exception as e:  # noqa: BLE001
                lineas.append(f"Nextcloud: ❌ {e}")
        lineas.append("Telegram: si lees esto, funciona.")
        self.tg.enviar("\n".join(lineas), siempre=True)
        if ve:
            self.meta["prueba"] = {"estado": "ofrecida"}
            texto, botones = self._tarjeta_prueba()
            self.meta["prueba"]["msg"] = self.tg.enviar(texto, botones=botones, siempre=True)
            self.estado.guardar()
        if not self.ml.autorizado:
            self.pedir_autorizacion(forzar=True)

    def _tarjeta_prueba(self):
        p = self.meta.get("prueba") or {}
        cabeza = "🧪 Hoja de prueba"
        if p.get("estado") == "ofrecida":
            texto = (f"{cabeza}\nAprieta el botón y mando a Impresión una hoja de dos páginas por el mismo camino que "
                     f"las etiquetas ({textos.opciones_etiqueta(self.cfg.etiqueta_opciones)}). Aquí te digo cómo "
                     "sale. No toca nada en Mercado Libre.")
            return texto, [("🖨️ Imprimir hoja de prueba", "prueba")]
        texto = f"{cabeza}\n\n{self._linea(p, prueba=True)}".strip()
        en_curso = p.get("estado") in EN_CURSO or p.get("estado") == "sin_respuesta"
        return texto, (None if en_curso else [("🔁 Otra vez", "prueba")])

    def _redibujar_prueba(self):
        p = self.meta.get("prueba") or {}
        texto, botones = self._tarjeta_prueba()
        if p.get("msg") and self.tg.editar(p["msg"], texto, botones):
            return
        p["msg"] = self.tg.enviar(texto, botones=botones, siempre=True)

    def _imprimir_prueba(self, cb):
        p = self.meta.get("prueba")
        if not isinstance(p, dict) or self.nc is None:
            self.tg.contestar(cb, "Esa prueba ya no está; pon el modo probar otra vez.")
            return
        if p.get("estado") in EN_CURSO and self.reloj() - float(p.get("hora") or 0) < SEG_SIN_RESPUESTA:
            self.tg.contestar(cb, "Ya la mandé; aquí te digo cómo sale.")
            return
        self.tg.contestar(cb, "Mandando la hoja de prueba…")
        ahora = datetime.fromtimestamp(self.reloj(), self.cfg.zona)
        nombre = f"Prueba Ventas ML {ahora:%Y-%m-%d %H.%M.%S} [{textos.corchetes(self.cfg.etiqueta_opciones)}].pdf"
        problema = self._subir(nombre, hoja_prueba(textos.dia_hora(ahora),
                                                   textos.opciones_etiqueta(self.cfg.etiqueta_opciones)))
        if problema:
            p.update(estado="no_sube", detalle=problema, hora=self.reloj())
        else:
            p.update(estado="en_cola", detalle="", hora=self.reloj(), id=textos.id_aviso(nombre))
            log.info("Hoja de prueba a «%s».", self.cfg.nc_carpeta)
        self._redibujar_prueba()
        self.estado.guardar()
