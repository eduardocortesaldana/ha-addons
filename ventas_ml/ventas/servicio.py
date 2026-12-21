"""Lo que hace el add-on en cada vuelta: ver tus ventas recientes en Mercado Libre, avisar por Telegram las nuevas,
dejar la etiqueta de cada envío en la carpeta «Imprimir» de Nextcloud (el add-on Impresión la recoge y te manda su
tarjeta para imprimirla con un toque) y avisar si una venta ya avisada se cancela.

La primera vuelta solo toma nota de las ventas que ya había: avisa de las que lleguen después. En el registro van
números (de orden y de envío), nunca nombres."""
import logging
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime

from . import textos
from .mercadolibre import ErrorMl, EtiquetaNoLista, SinAutorizacion, leer_codigo, liga_autorizacion, pkce
from .nextcloud import AccesoNegado, FaltaCarpeta, YaExiste

log = logging.getLogger("ventas")

DIAS_VENTANA = 30              # una orden más vieja que esto ya no es «nueva», aunque ya no tenga registro
DIAS_GUARDAR = 45              # lo que se recuerda de cada envío se borra después de esto
MIN_AVISAR_FALLA = 30          # minutos fallando seguido antes de avisar (una vez al día)
VUELTAS_AVISAR_ETIQUETA = 30   # vueltas sin poder bajar una etiqueta que ya debería salir antes de avisar
HORAS_LIGA = 24                # la liga para autorizar se cambia por una nueva después de esto
FINALES = {"shipped", "delivered", "not_delivered", "cancelled"}
# El envío ya pasó por la impresión: si la etiqueta no la bajé yo, la imprimiste desde Mercado Libre
YA_IMPRESA = {"printed", "ready_for_pickup", "picked_up", "dropped_off", "in_hub", "in_packing_list",
              "ready_for_dispatch", "authorized_by_carrier", "in_warehouse"}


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

    def pedir_autorizacion(self, vencida=False, forzar=False):
        """Manda la liga para autorizar (una vez al día, salvo con forzar) y la deja en el registro."""
        if not forzar and self.meta.get("aviso_autorizar") == self._hoy():
            return
        url = self.liga()
        log.warning("Falta autorizar la app en Mercado Libre. La liga va a tu chat de Telegram y está aquí: %s", url)
        inicio = ("⚠️ Ventas Mercado Libre: Mercado Libre ya no acepta la autorización del add-on (se venció o se "
                  "revocó). Mientras no la renueves, no veo tus ventas." if vencida else
                  "🔑 Ventas Mercado Libre: falta autorizarlo con tu cuenta de Mercado Libre.")
        texto = (f"{inicio}\n\n"
                 f"1. Abre esta liga y entra con la cuenta de la tienda:\n{url}\n\n"
                 "2. Al aceptar, Mercado Libre te manda a otra dirección (no importa si esa página no abre): "
                 "cópiala completa.\n\n"
                 "3. Pégala en la opción «ml_autorizacion» del add-on, guarda y reinícialo. Hazlo enseguida: el "
                 "código caduca en unos minutos.")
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
            # etiquetas que siguen pendientes de ventas que ya no salen entre las recientes
            for clave, reg in list(self.envios.items()):
                if (clave not in ventas and reg.get("etiqueta") == "pendiente" and not reg.get("cancelada")
                        and reg.get("envio")):
                    self._uno(self._etiqueta, clave, clave, reg)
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
            reg = self.envios[v.clave] = {
                "ordenes": list(v.ordenes), "fecha": v.fecha or self.reloj(), "envio": v.envio,
                "etiqueta": "pendiente" if v.envio else "sin_envio",
                "archivo": textos.nombre_etiqueta(v, self.cfg.etiqueta_opciones)}
        elif reg.get("base"):
            return
        else:
            reg["ordenes"] = sorted(set(reg.get("ordenes") or []) | set(v.ordenes))
        envio = None
        if not reg.get("avisada"):
            envio = self._envio(v.envio) if v.envio else None
            self._avisar_venta(v, reg, envio)
        if v.cancelada:
            if reg.get("avisada") and not reg.get("cancelada"):
                self._avisar_cancelada(v, reg)
            reg["cancelada"] = True
            return
        if reg.get("etiqueta") == "pendiente":
            self._etiqueta(v.clave, reg, envio)

    def _envio(self, envio_id):
        """El envío, o None si Mercado Libre no lo da ahora (se vuelve a pedir en la próxima vuelta)."""
        try:
            return self.ml.envio(envio_id)
        except SinAutorizacion:
            raise
        except ErrorMl as e:
            log.warning("No pude ver el envío %s: %s", envio_id, e)
            return None

    def _avisar_venta(self, v, reg, envio):
        if not v.envio:
            nota = "🤝 No lleva envío de Mercado Libre: acuerda la entrega con el comprador."
        elif textos.logistica(envio) == "fulfillment":
            nota = "📦 Va desde Full: la manda Mercado Libre."
        elif self.nc is None:
            nota = "🏷️ Imprime su etiqueta desde Mercado Libre."
        else:
            nota = "🏷️ Su etiqueta te llega aquí, con su tarjeta para imprimirla, en cuanto Mercado Libre la libere."
        texto = textos.aviso_venta(v, textos.limite_despacho(envio, self.cfg.zona), nota)
        self.tg.enviar(texto, sonido=self.cfg.sonido)
        reg["avisada"] = True
        log.info("Venta nueva: orden(es) %s, envío %s.", ", ".join(map(str, v.ordenes)), v.envio or "-")

    def _avisar_cancelada(self, v, reg):
        if reg.get("etiqueta") == "subida":
            nota = "No la mandes. Ya te había mandado su etiqueta: no la imprimas y, si ya salió, tírala."
        else:
            nota = "No la mandes."
        self.tg.enviar(textos.aviso_cancelada(v, nota), sonido=self.cfg.sonido)
        log.info("Venta cancelada: envío %s.", v.clave)

    def _etiqueta(self, clave, reg, envio=None):
        """Baja la etiqueta en cuanto Mercado Libre la libera y la deja en «Imprimir» (una sola vez por envío)."""
        if self.nc is None:
            reg["etiqueta"] = "sin_nextcloud"
            return
        if envio is None:
            envio = self._envio(reg["envio"])
            if envio is None:
                return
        estado, sub = str(envio.get("status") or ""), str(envio.get("substatus") or "")
        if textos.logistica(envio) == "fulfillment":
            reg["etiqueta"] = "full"
            return
        if estado in FINALES:
            reg["etiqueta"] = "no"      # ya salió (o se canceló el envío) sin que yo bajara su etiqueta
            log.info("El envío %s ya está «%s»: no subo su etiqueta.", clave, estado)
            return
        if estado != "ready_to_ship":
            return                      # Mercado Libre todavía no la libera (pending, buffered…)
        if sub in YA_IMPRESA and not reg.get("bajada"):
            reg["etiqueta"] = "por_fuera"
            log.info("La etiqueta del envío %s ya se imprimió desde Mercado Libre: no la subo.", clave)
            return
        if self.simular:
            # En simulación no se baja: Mercado Libre la marcaría como impresa en tu cuenta
            reg["etiqueta"] = "subida"
            log.info("[simulación] Bajaría la etiqueta del envío %s y la dejaría en «%s».", clave, self.cfg.nc_carpeta)
            return
        try:
            pdf = self.ml.etiqueta(reg["envio"])
        except EtiquetaNoLista as e:
            reg["fallas_etiqueta"] = int(reg.get("fallas_etiqueta") or 0) + 1
            log.warning("La etiqueta del envío %s todavía no sale (%s).", clave, e)
            if reg["fallas_etiqueta"] == VUELTAS_AVISAR_ETIQUETA:
                self.tg.enviar(f"⚠️ Ventas Mercado Libre: desde hace un rato no puedo bajar la etiqueta de la venta "
                               f"#{reg['ordenes'][0]}. Si urge, imprímela desde Mercado Libre; yo lo sigo intentando.")
            return
        reg["bajada"] = True            # a partir de aquí Mercado Libre la ve impresa: la repito si no alcanzo a subirla
        nombre = reg.get("archivo") or f"ML {clave} [{textos.opciones_impresion(self.cfg.etiqueta_opciones)}].pdf"
        try:
            self.nc.subir(self.cfg.nc_carpeta, nombre, pdf)
        except YaExiste:
            log.info("La etiqueta del envío %s ya estaba en «%s».", clave, self.cfg.nc_carpeta)
        except FaltaCarpeta:
            self._aviso_diario("nc_falta", f"⚠️ Ventas Mercado Libre: no encuentro la carpeta «{self.cfg.nc_carpeta}» "
                                           "en Nextcloud (¿se dejó de compartir con el usuario del add-on?). No la "
                                           "creo; las etiquetas esperan y se mandan en cuanto vuelva.")
            return
        except AccesoNegado:
            self._aviso_diario("nc_clave", "⚠️ Ventas Mercado Libre: Nextcloud rechazó el usuario o la contraseña del "
                                           "add-on; revisa nc_usuario y nc_clave. Las etiquetas esperan.")
            return
        except Exception as e:  # noqa: BLE001
            log.error("No pude dejar la etiqueta del envío %s en Nextcloud (la reintento): %s", clave, e)
            self._falla("nc", f"⚠️ Ventas Mercado Libre: no he podido dejar etiquetas en Nextcloud ({e})")
            return
        self._sin_falla("nc", "✅ Ventas Mercado Libre: Nextcloud ya responde; las etiquetas siguen llegando.")
        reg["etiqueta"] = "subida"
        log.info("Etiqueta del envío %s en «%s» (%d KB).", clave, self.cfg.nc_carpeta, len(pdf) // 1024)

    def _podar(self):
        limite = self.reloj() - DIAS_GUARDAR * 86400
        for clave in [c for c, r in self.envios.items() if float(r.get("fecha") or 0) < limite]:
            del self.envios[clave]

    # ------------------------------------------------------------------ probar
    def probar(self):
        """Revisa Mercado Libre, Nextcloud y Telegram, y manda el resultado a tu chat (aun en simulación)."""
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
        if not self.ml.autorizado:
            self.pedir_autorizacion(forzar=True)
