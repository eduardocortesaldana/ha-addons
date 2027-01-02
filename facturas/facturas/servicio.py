"""El servicio. Cada vuelta, si en Nextcloud está la carpeta de cada dueño (nunca se crea sola):
1. revisa los buzones (solo lo nuevo, o todo desde una fecha con el historial);
2. importa lo que dejes en «Por importar»;
3. vuelve a consultar en el SAT las facturas que todavía no aparecían;
4. revisa «Por revisar» (si moviste una factura a mano) y manda un recordatorio a los 3 días;
5. una vez al mes, vuelve a consultar en el SAT las facturas del año (por si alguna se canceló);
6. rehace las tablas que cambiaron.
Los botones ✅/🚫 de Telegram llegan aparte (procesar_boton).
"""
import logging
import os
import re
import secrets
from collections import Counter
from datetime import date, datetime, timedelta
from email.utils import parseaddr
from types import SimpleNamespace

from . import adjuntos, cfdi, correo, nombres, pdf, tabla
from .nextcloud import AccesoNegado, FaltaCarpeta

log = logging.getLogger("facturas")

SUBCARPETA = {"recibida": "Recibidas", "emitida": "Emitidas"}
POR_REVISAR = "Por revisar"
NO_RECONOCIDAS = "Por revisar/No reconocidas"
POR_IMPORTAR = "Por importar"
EDAD_MIN_IMPORTAR = 120          # segundos: no tocar un archivo que se está subiendo
DIAS_RECORDATORIO = 3
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
RE_BOTON = re.compile(r"/fact_(si|no|prueba) ([0-9a-f]{8})")
GUARDADAS = ("guardada", "por_revisar", "rechazada")   # una factura en estos estados no se vuelve a procesar
EVENTO_GUARDADA = "facturas_guardada"   # evento de Home Assistant por cada factura que queda guardada
CAMPOS_EVENTO = ("uuid", "duenio", "lado", "tipo", "serie", "folio", "fecha", "emisor_rfc", "emisor_nombre",
                 "receptor_rfc", "receptor_nombre", "moneda", "metodo", "forma", "archivo", "carpeta")
RFC_GENERICOS = {"XAXX010101000": "público en general", "XEXX010101000": "extranjero"}
HORAS_PROBLEMA = 12      # un buzón o Nextcloud que falla tanto tiempo seguido ya no es un tropiezo: se avisa


def fecha_corta(d):
    return f"{d.day} {MESES[d.month - 1]} {d.year}"


class Servicio:
    def __init__(self, cfg, estado, nc, avisos, sat=None, simular=False, ahora=None, lector=None, avisos_botones=None):
        self.cfg = cfg
        self.estado = estado
        self.nc = nc
        self.avisos = avisos
        self.avisos_botones = avisos_botones or avisos   # contestar botones funciona aun en simulación
        self.sat = sat
        self.simular = simular
        self._ahora = ahora
        self.Lector = lector or correo.Lector
        self.sucias = set()          # (dueño, lado, año) de las tablas por rehacer
        self.callado = False         # historial: sin un aviso por factura, un resumen al final
        self.resumen = Counter()
        self.zip_cerrados = Counter()  # historial: (usuario, buzón, carpeta) -> correos con un ZIP que no abrió
        self._listados = {}
        self._sat_vuelta = {}
        self._pendientes_mem = {}    # en simulación, los XML que esperan al SAT no se escriben a disco
        self._raices_vistas = set()  # dueños cuya carpeta ya se confirmó en el registro

    # ------------------------------------------------------------------ tiempo
    def ahora(self):
        return self._ahora or datetime.now(self.cfg.zona)

    def hoy(self):
        return self.ahora().date()

    def en_horario(self):
        desde, hasta = self.cfg.horas_avisos
        return desde <= self.ahora().hour < hasta

    # ------------------------------------------------------------------ vuelta
    def ciclo(self, historial=False):
        """Una vuelta. Devuelve False si no se pudo trabajar (Nextcloud no responde o falta la carpeta de un
        dueño): entonces no se leyó ningún correo y todo se queda para la siguiente vuelta."""
        self._listados = {}
        self._sat_vuelta = {}
        self.avisos.reintentar()
        if not self.revisar_raices():
            self._podar()
            self._guardar_estado()
            return False
        for nombre, paso in (("el correo", lambda: self.revisar_correo(historial)),
                             ("«Por importar»", self.revisar_por_importar),
                             ("las facturas que esperan al SAT", self.revisar_sin_confirmar),
                             ("«Por revisar»", self.revisar_por_revisar),
                             ("la revisión mensual en el SAT", self.revision_mensual)):
            try:
                paso()
            except Exception as e:  # noqa: BLE001
                log.error("Al revisar %s: %s", nombre, e)
        try:
            self.rehacer_tablas()
        except Exception as e:  # noqa: BLE001
            log.error("Al rehacer las tablas: %s", e)
        self._podar()
        self._guardar_estado()
        return True

    def _guardar_estado(self):
        if not self.simular:
            self.estado.guardar()

    def _podar(self):
        limite = (self.hoy() - timedelta(days=120)).isoformat()
        sosp = self.estado.d["sospechosos"]
        for k in [k for k, v in sosp.items() if str(v) < limite]:
            del sosp[k]
        probs = self.estado.d["meta"].get("problemas") or {}
        semana = (self.hoy() - timedelta(days=7)).isoformat()
        for k in [k for k, v in probs.items() if not isinstance(v, dict) or str(v.get("visto", ""))[:10] < semana]:
            del probs[k]   # p. ej. una carpeta del correo que ya no existe

    # ------------------------------------------------------------------ problemas que no se arreglan solos
    def _problema(self, clave, texto, inmediato=False):
        """Avisa de algo que no se arregla solo: de inmediato, o cuando ya lleva HORAS_PROBLEMA horas (y en
        horario). A lo más un aviso al día por problema."""
        probs = self.estado.d["meta"].setdefault("problemas", {})
        ahora = self.ahora()
        p = probs.get(clave)
        if not isinstance(p, dict):
            p = probs[clave] = {"desde": ahora.isoformat(timespec="seconds"), "avisado": ""}
        p["visto"] = ahora.isoformat(timespec="seconds")
        if p.get("avisado") == self.hoy().isoformat():
            return
        try:
            desde = datetime.fromisoformat(p["desde"])
            if desde.tzinfo is None:
                desde = desde.replace(tzinfo=self.cfg.zona)
        except (KeyError, TypeError, ValueError):
            desde = ahora
            p["desde"] = ahora.isoformat(timespec="seconds")
        if not inmediato and (ahora - desde < timedelta(hours=HORAS_PROBLEMA) or not self.en_horario()):
            return
        p["avisado"] = self.hoy().isoformat()
        self._avisar(texto)

    def _resuelto(self, clave, texto=None):
        """El problema ya no está; si se había avisado, se dice que ya se arregló."""
        p = (self.estado.d["meta"].get("problemas") or {}).pop(clave, None)
        if isinstance(p, dict) and p.get("avisado"):
            log.info("%s", texto or f"Ya se arregló: {clave}")
            if texto:
                self._avisar(texto)

    @staticmethod
    def _carpeta_visible(nombre, largo=60):
        """El nombre de una carpeta de tu correo para un aviso (como en los demás avisos, con sus diagonales)."""
        return "".join(c for c in str(nombre) if c.isprintable())[:largo]

    @staticmethod
    def _error(e, largo=160):
        """Un error para un aviso: sin ligas que se puedan abrir."""
        return nombres.desarmar(str(e) or type(e).__name__, largo)

    # ------------------------------------------------------------------ Nextcloud
    def _listar(self, carpeta, base=None):
        """Lo que hay en la carpeta (se recuerda durante la vuelta). Con `base` (la carpeta del dueño), si no
        existe la crea, solo por debajo de esa."""
        if carpeta not in self._listados:
            hay = self.nc.listar(carpeta)
            if hay is None:
                if base and not self.simular:
                    self.nc.asegurar_carpeta(carpeta, base)
                hay = {}
            self._listados[carpeta] = hay
        return self._listados[carpeta]

    def _olvidar(self, *carpetas):
        for c in carpetas:
            self._listados.pop(c, None)

    def _nombre_libre(self, carpeta, nombre):
        hay = self._listar(carpeta)
        if nombre not in hay:
            return nombre
        base, punto, ext = nombre.rpartition(".")
        base, ext = (base, "." + ext) if punto else (nombre, "")
        n = 2
        while f"{base} ({n}){ext}" in hay:
            n += 1
        return f"{base} ({n}){ext}"

    def _mover(self, raiz, desde, hacia, nombre):
        if self.simular:
            log.info("[simulación] movería «%s» de «%s» a «%s».", nombre, desde, hacia)
            return
        self.nc.asegurar_carpeta(f"{raiz}/{hacia}", raiz)
        try:
            self.nc.mover(f"{raiz}/{desde}", nombre, f"{raiz}/{hacia}", nombre)
        except RuntimeError as e:
            log.warning("No pude mover «%s» de «%s» a «%s»: %s", nombre, desde, hacia, e)
        self._olvidar(f"{raiz}/{desde}", f"{raiz}/{hacia}")

    def revisar_raices(self):
        """Antes de escribir nada, que en Nextcloud esté la carpeta de cada dueño. Nunca se crea sola: si una
        carpeta compartida se dejó de compartir o cambió de nombre, crearla la volvería una carpeta privada del
        usuario del add-on, donde nadie ve las facturas. Devuelve True si se puede trabajar; en simulación
        siempre (solo lo dice en el registro)."""
        usuario = (self.cfg.nextcloud or {}).get("usuario") or "del add-on"
        faltan = []
        try:
            for d in self.cfg.duenios.values():
                if self.nc.existe(d.carpeta):
                    if d.clave not in self._raices_vistas:
                        self._raices_vistas.add(d.clave)
                        log.info("Nextcloud: encuentro «%s» (%s).", d.carpeta, d.nombre)
                else:
                    faltan.append(d)
        except Exception as e:  # noqa: BLE001
            if isinstance(e, AccesoNegado):
                log.error("%s No guardo nada hasta que se arregle.", e)
                texto = (f"⚠️ Facturas: Nextcloud rechazó la contraseña del usuario {usuario}. No guardo nada hasta "
                         "que la arregles: genera otra contraseña de aplicación y ponla en nc_clave.")
            else:
                log.error("No pude revisar Nextcloud (lo intento en la próxima vuelta): %s", e)
                texto = (f"⚠️ Facturas: Nextcloud no responde desde hace más de {HORAS_PROBLEMA} horas "
                         f"({self._error(e)}). Las facturas esperan en el correo; no se pierde nada.")
            self._problema("nextcloud", texto, inmediato=isinstance(e, AccesoNegado))
            return self.simular
        self._resuelto("nextcloud", "✅ Facturas: Nextcloud ya responde; sigo normal.")
        if not faltan:
            self._resuelto("carpetas", "✅ Facturas: ya encuentro las carpetas en Nextcloud; sigo normal.")
            return True
        for d in faltan:
            self._raices_vistas.discard(d.clave)
        cuales = ", ".join(f"«{d.carpeta}» ({d.nombre})" for d in faltan)
        try:
            veo = [nombres.desarmar(n, 40) for n in self.nc.subcarpetas("")][:8]
        except Exception:  # noqa: BLE001
            veo = []
        lista = ", ".join(f"«{n}»" for n in veo) or "ninguna carpeta"
        log.error("No encuentro en Nextcloud %s y no la creo: ¿se dejó de compartir con el usuario %s o cambió de "
                  "nombre? El usuario %s ve: %s.", cuales, usuario, usuario, lista)
        if self.simular:
            log.warning("[simulación] En modo normal no guardaría nada hasta que esté esa carpeta.")
            return True
        self._problema("carpetas", f"⚠️ Facturas: no encuentro en Nextcloud {cuales}. No guardo nada hasta que esté; "
                                   f"las facturas esperan en el correo. ¿Se dejó de compartir con el usuario {usuario} "
                                   f"o cambió de nombre? Ese usuario ve: {lista}.", inmediato=True)
        return False

    # ------------------------------------------------------------------ avisos
    def _avisar(self, texto, botones=None):
        self.avisos.enviar(texto, botones)

    # ------------------------------------------------------------------ correo
    def revisar_correo(self, historial=False):
        if historial:
            self.callado = True
            self.resumen = Counter()
            self.zip_cerrados = Counter()
            log.info("Historial: reviso todos los correos desde el %s (sin avisos por factura).",
                     self.cfg.historial_desde.isoformat())
        fallas = []
        for b in self.cfg.buzones:
            try:
                with self.Lector(b) as lec:
                    for crudo, nombre in lec.carpetas():
                        clave = f"carpeta|{b.usuario}|{nombre}"
                        visible = self._carpeta_visible(nombre)
                        try:
                            self._revisar_carpeta(lec, b, crudo, nombre, historial)
                        except Exception as e:  # noqa: BLE001
                            log.error("Buzón %s, carpeta «%s»: %s", b.corto, nombre, e)
                            fallas.append(f"{b.corto} «{nombre}»")
                            self._problema(clave, f"⚠️ Facturas: la carpeta «{visible}» de {b.corto} falla desde hace "
                                                  f"más de {HORAS_PROBLEMA} horas ({self._error(e)}). Sus correos nuevos "
                                                  "esperan; revisa el registro del add-on.")
                        else:
                            self._resuelto(clave, f"✅ Facturas: la carpeta «{visible}» de {b.corto} ya funciona.")
            except Exception as e:  # noqa: BLE001
                log.error("Al revisar el buzón %s: %s", b.corto, e)
                fallas.append(b.corto)
                self._problema(f"buzon|{b.usuario}",
                               f"⚠️ Facturas: no he podido revisar el buzón {b.corto} desde hace más de "
                               f"{HORAS_PROBLEMA} horas ({self._error(e)}). Si es la contraseña, genera otra de "
                               "aplicación en Titan y ponla en las opciones del add-on.")
            else:
                self._resuelto(f"buzon|{b.usuario}", f"✅ Facturas: el buzón {b.corto} ya funciona.")
        if historial:
            self.callado = False
            self._resumen_historial(fallas)

    def _revisar_carpeta(self, lec, b, crudo, nombre, historial):
        uv, un = lec.abrir(crudo)
        clave = f"{b.usuario}|{nombre}"
        mem = self.estado.d["buzones"].get(clave)
        if historial:
            uids = lec.buscar(desde_fecha=self.cfg.historial_desde)
            ultimo = un - 1
        elif not mem or mem.get("uidvalidity") != uv:
            self.estado.d["buzones"][clave] = {"uidvalidity": uv, "ultimo_uid": un - 1}
            log.info("Buzón %s, carpeta «%s»: lista; reviso lo que llegue desde ahora (lo anterior, con el historial).",
                     b.corto, nombre)
            return
        else:
            uids = lec.buscar(desde_uid=mem["ultimo_uid"] + 1)
            ultimo = mem["ultimo_uid"]
        hecho = ultimo
        for uid in uids:
            msg = lec.traer(uid)
            if msg is not None:
                try:
                    self._procesar_correo(msg, b, nombre, uid, historial)
                except Exception:
                    # Se queda en el último correo completo: en la próxima vuelta se reintenta desde este
                    if not historial:
                        self.estado.d["buzones"][clave] = {"uidvalidity": uv, "ultimo_uid": hecho}
                    raise
            if not historial:
                hecho = max(hecho, uid)
        self.estado.d["buzones"][clave] = {"uidvalidity": uv, "ultimo_uid": max([ultimo] + uids)}

    def _claves_zip(self):
        """Contraseñas que se prueban en un ZIP con contraseña: tus RFC completos (así manda Telcel sus facturas) y
        sin homoclave (así manda BBVA el XML de su estado de cuenta), en mayúsculas y en minúsculas. No son
        secretas: el RFC va en cada factura."""
        claves = []
        for d in self.cfg.duenios.values():
            for c in (d.rfc, d.rfc[:-3]):
                for v in (c, c.lower()):
                    if v and v not in claves:
                        claves.append(v)
        return claves

    def _procesar_correo(self, msg, b, carpeta, uid, historial):
        rev = adjuntos.revisar_correo(msg, self._claves_zip())
        origen = f"{b.corto} «{carpeta}»"
        for nota in rev.notas:
            log.info("%s, correo %s: %s", origen, uid, nota)
        if rev.peligrosos and self.cfg.adjuntos_peligrosos and not historial:
            self._aviso_peligroso(msg, b, carpeta, uid, rev.peligrosos)
        if rev.cerrados:
            if historial:
                self.zip_cerrados[(b.usuario, b.corto, carpeta)] += 1
            else:
                self._aviso_zip_cerrado(b, carpeta)
        for _, datos in rev.xmls:
            self.procesar_xml(datos, origen=origen, confiable=False, historial=historial)

    def _aviso_zip_cerrado(self, b, carpeta):
        """Una factura en un ZIP con contraseña que no abrió con tus RFC: se avisa una sola vez por carpeta."""
        avisados = self.estado.d["meta"].setdefault("zip_cerrado", {})
        clave = f"{b.usuario}|{carpeta}"
        if clave in avisados:
            return
        avisados[clave] = self.hoy().isoformat()
        self._avisar(f"🔒 Facturas: a {b.corto} «{self._carpeta_visible(carpeta)}» llegó una factura en un ZIP con "
                     "contraseña que no abrió con tus RFC, así que no la guardé. Bájala del portal de quien la "
                     "emitió y déjala en «Por importar». De esa carpeta no te vuelvo a avisar.")

    def _aviso_peligroso(self, msg, b, carpeta, uid, peligrosos):
        clave = f"{b.usuario}|{carpeta}|{uid}"
        if clave in self.estado.d["sospechosos"]:
            return
        self.estado.d["sospechosos"][clave] = self.hoy().isoformat()
        de = nombres.desarmar(parseaddr(correo.remitente(msg))[1] or "remitente desconocido", 60)
        log.warning("%s «%s», correo %s: adjunto peligroso: %s", b.corto, carpeta, uid, "; ".join(peligrosos))
        self._avisar(f"⚠️ Correo sospechoso en {b.corto} («{carpeta}»), de {de}: trae "
                     f"{'; '.join(peligrosos[:3])}. No lo abras; si no lo esperabas, bórralo desde el correo.")

    # ------------------------------------------------------------------ una factura
    def procesar_xml(self, datos, origen, confiable=False, historial=False):
        """Devuelve qué pasó: guardada, por_revisar, esperando_sat, ya, ajena, no_es, invalido o peligroso."""
        try:
            f = cfdi.leer(datos)
        except cfdi.NoEsCfdi:
            return "no_es"
        except cfdi.XmlPeligroso as e:
            log.warning("%s: XML peligroso: %s", origen, e)
            if not historial:
                self._avisar(f"⚠️ Llegó por {origen} un XML con contenido peligroso ({e}). No lo abrí; "
                             "si no esperabas esa factura, bórrala desde el correo.")
            return "peligroso"
        except cfdi.CfdiInvalido as e:
            log.warning("%s: un XML parece factura, pero %s.", origen, e)
            if not historial:
                self._avisar(f"⚠️ Llegó por {origen} un XML de factura que no pude leer: {e}. Revísalo en el correo.")
            return "invalido"
        lados = self._lados(f)
        if not lados:
            log.info("%s: factura %s de %s para %s: no es de ninguno de tus RFC; la ignoro.",
                     origen, f.uuid[:8], f.emisor_rfc, f.receptor_rfc)
            if self.callado:
                self.resumen["ajenas"] += 1
                if f.receptor_rfc in RFC_GENERICOS:
                    self.resumen[f"generico|{f.receptor_rfc}"] += 1
            return "ajena"
        resultado = "ya"
        for duenio, lado in lados:
            r = self._procesar(f, datos, duenio, lado, origen, confiable, historial)
            if r != "ya":
                resultado = r
        if resultado == "ya" and self.callado:
            self.resumen["ya"] += 1
        return resultado

    def _lados(self, f):
        lados = []
        for d in self.cfg.duenios.values():
            if f.receptor_rfc == d.rfc:
                lados.append((d.clave, "recibida"))
            if f.emisor_rfc == d.rfc:
                lados.append((d.clave, "emitida"))
        return lados

    def _consultar(self, f):
        if not self.cfg.consultar_sat or self.sat is None:
            return None
        if f.uuid not in self._sat_vuelta:
            self._sat_vuelta[f.uuid] = self.sat.consultar(f)
        return self._sat_vuelta[f.uuid]

    def _procesar(self, f, datos, duenio, lado, origen, confiable, historial):
        clave = f"{f.uuid}|{duenio}|{lado}"
        reg = self.estado.d["facturas"].get(clave)
        if reg and reg.get("estado") in GUARDADAS:
            log.info("%s: %s ya está (%s).", origen, self._describir(f, lado), reg["estado"].replace("_", " "))
            return "ya"
        if clave in self.estado.d["sin_confirmar"]:
            return "ya"
        sat = self._consultar(f)
        if sat is not None and not sat.confirmado:
            self._esperar_sat(f, datos, duenio, lado, origen, confiable, historial, sat)
            return "esperando_sat"
        return self._decidir(f, datos, duenio, lado, origen, confiable, historial, sat)

    def _describir(self, f, lado):
        otro = (f.emisor_nombre, f.emisor_rfc) if lado == "recibida" else (f.receptor_nombre, f.receptor_rfc)
        return (f"{f.fecha:%Y-%m-%d} {nombres.nombre_corto(*otro)} ({otro[1]}) {nombres.importe(f.total)} "
                f"{f.moneda} [{f.uuid[:8]}]")

    def _motivo_revision(self, f, sat, confiable, historial):
        """None si la factura entra directo; si no, por qué se queda en «Por revisar»."""
        if sat is not None and sat.efos:
            return "efos"
        rfc = f.emisor_rfc
        if self.cfg.duenio_por_rfc(rfc):
            return None   # de uno de tus RFC al otro
        em = self.estado.d["emisores"].get(rfc) or {}
        if rfc in self.cfg.no_reconocidos or em.get("estado") == "no_reconocido":
            return "bloqueado"
        if confiable or historial or em.get("estado") in ("conocido", "historial"):
            return None
        return "nuevo"

    def _decidir(self, f, datos, duenio, lado, origen, confiable, historial, sat):
        d = self.cfg.duenios[duenio]
        if lado == "emitida":
            self._guardar(f, datos, duenio, lado, f"{SUBCARPETA[lado]}/{f.fecha.year}", origen, sat, "guardada")
            self._aviso_cancelada_al_llegar(f, lado, sat, historial)
            return "guardada"
        motivo = self._motivo_revision(f, sat, confiable, historial)
        if motivo is None:
            if (confiable or historial) and not self.cfg.duenio_por_rfc(f.emisor_rfc):
                self._conocer_emisor(f, "historial" if historial else "conocido")
            self._guardar(f, datos, duenio, lado, f"{SUBCARPETA[lado]}/{f.fecha.year}", origen, sat, "guardada")
            self._aviso_cancelada_al_llegar(f, lado, sat, historial)
            return "guardada"
        self._guardar(f, datos, duenio, lado, POR_REVISAR, origen, sat, "por_revisar")
        self._pedir_revision(f, f"{f.uuid}|{duenio}|{lado}", d, motivo, origen, sat)
        return "por_revisar"

    def _aviso_cancelada_al_llegar(self, f, lado, sat, historial):
        if sat is None or sat.resultado != "cancelado":
            return
        if historial:
            self.resumen["canceladas"] += 1
            return
        quien = nombres.nombre_corto(f.emisor_nombre if lado == "recibida" else f.receptor_nombre,
                                     f.emisor_rfc if lado == "recibida" else f.receptor_rfc)
        de = f"de {quien}" if lado == "recibida" else f"que emitiste a {quien}"
        self._avisar(f"⚠️ Llegó ya cancelada en el SAT una factura {de} del {fecha_corta(f.fecha)} por "
                     f"${nombres.importe(f.total)} {f.moneda}. La guardé marcada como cancelada.")

    def _conocer_emisor(self, f, estado):
        em = self.estado.d["emisores"].get(f.emisor_rfc) or {}
        if em.get("estado") in ("conocido", "no_reconocido"):
            return
        self.estado.d["emisores"][f.emisor_rfc] = {"nombre": f.emisor_nombre[:120], "estado": estado,
                                                   "desde": self.hoy().isoformat()}

    def _registro(self, f, duenio, lado, origen, sat, base, sub, estado):
        return {
            "uuid": f.uuid, "duenio": duenio, "lado": lado, "estado": estado, "version": f.version,
            "fecha": f.fecha.isoformat(), "anio": f.fecha.year, "tipo": f.tipo, "serie": f.serie, "folio": f.folio,
            "emisor_rfc": f.emisor_rfc, "emisor_nombre": f.emisor_nombre, "receptor_rfc": f.receptor_rfc,
            "receptor_nombre": f.receptor_nombre, "subtotal": str(f.subtotal), "descuento": str(f.descuento),
            "iva": str(f.iva), "ieps": str(f.ieps), "ret_isr": str(f.ret_isr), "ret_iva": str(f.ret_iva),
            "total": str(f.total), "monto_pagos": str(f.monto_pagos) if f.tipo == "P" else "",
            "moneda": f.moneda, "metodo": f.metodo, "forma": f.forma, "uso": f.receptor_uso, "sello8": f.sello8,
            "sat_estado": (sat.estado or sat.texto()) if sat else "sin consultar",
            "sat_resultado": sat.resultado if sat else "", "efos": bool(sat and sat.efos),
            "sat_fecha": self.hoy().isoformat() if sat else "",
            "archivo": base, "carpeta": sub, "origen": origen, "guardada": self.ahora().isoformat(timespec="seconds"),
        }

    def _guardar(self, f, datos, duenio, lado, sub, origen, sat, estado):
        d = self.cfg.duenios[duenio]
        base = nombres.base_archivo(f, lado)
        carpeta = f"{d.carpeta}/{sub}"
        if self.simular:
            log.info("[simulación] guardaría %s en «%s».", base, carpeta)
        else:
            self.nc.asegurar_carpeta(carpeta, d.carpeta)
            hay = self._listar(carpeta)
            if base + ".xml" not in hay:
                self.nc.subir(carpeta, base + ".xml", bytes(datos), "application/xml")
            if base + ".pdf" not in hay:
                self.nc.subir(carpeta, base + ".pdf", pdf.generar(f, sat, self.ahora()), "application/pdf")
            self._olvidar(carpeta)
        self.estado.d["facturas"][f"{f.uuid}|{duenio}|{lado}"] = self._registro(f, duenio, lado, origen, sat, base,
                                                                              sub, estado)
        if estado == "guardada":
            self.sucias.add((duenio, lado, f.fecha.year))
            if self.callado:
                self.resumen[f"{duenio}|{lado}"] += 1
            self._evento_guardada(self.estado.d["facturas"][f"{f.uuid}|{duenio}|{lado}"], f)
        log.info("%s: %s → «%s»%s.", origen, self._describir(f, lado), sub,
                 f" (SAT: {sat.texto()})" if sat else "")

    def _evento_guardada(self, reg, f=None):
        """Le avisa a Home Assistant (evento `facturas_guardada`) de cada factura que queda guardada, para que una
        automatización haga algo con ella (por ejemplo, cruzar la del agua con su pago). Los textos vienen del XML:
        son datos, no órdenes. Los conceptos solo van cuando se tiene el XML a la mano (al guardarla)."""
        if self.simular or not self.cfg.eventos_ha:
            return
        datos = {k: str(reg.get(k) or "") for k in CAMPOS_EVENTO}
        for k in ("subtotal", "iva", "total"):
            try:
                datos[k] = round(float(reg.get(k) or 0), 2)
            except (TypeError, ValueError):
                datos[k] = 0.0
        datos["sat"] = str(reg.get("sat_resultado") or "")
        datos["historial"] = bool(self.callado)
        datos["conceptos"] = [] if f is None else [
            {"descripcion": str(c.descripcion or "")[:120], "cantidad": float(c.cantidad), "unidad": str(c.unidad or "")[:40],
             "importe": round(float(c.importe), 2)} for c in f.conceptos[:20]]
        self.avisos.evento(EVENTO_GUARDADA, datos)

    # ------------------------------------------------------------------ «Por revisar»
    def _texto_revision(self, f, d, motivo, origen, sat):
        quien = nombres.nombre_corto(f.emisor_nombre, f.emisor_rfc)
        cabeza = {"nuevo": f"🧾 Factura de un emisor nuevo para {d.nombre}",
                  "bloqueado": f"🧾 Factura de un emisor que marcaste como no reconocido ({d.nombre})",
                  "efos": f"⚠️ Factura para {d.nombre} de un emisor que está en la lista del SAT de "
                          "operaciones simuladas (69-B)",
                  "sin_sat": f"🧾 Factura para {d.nombre} que no pude confirmar con el SAT "
                             f"(su servicio no respondió en {self.cfg.dias_sat} días)"}[motivo]
        lineas = [cabeza,
                  f"Emisor: {quien} (RFC {f.emisor_rfc})",
                  f"Fecha: {fecha_corta(f.fecha)} · Total: ${nombres.importe(f.total)} {f.moneda}",
                  f"SAT: {sat.texto() if sat else 'sin consultar'}",
                  f"Llegó por {origen}. Mientras tanto está en «Por revisar».",
                  "¿La reconoces?"]
        if motivo == "efos":
            lineas.insert(-1, "Coméntalo con tu contador antes de usarla.")
        return "\n".join(lineas)

    def _pedir_revision(self, f, clave, d, motivo, origen, sat):
        sols = self.estado.d["solicitudes"]
        if motivo in ("nuevo", "bloqueado"):
            for s in sols.values():
                if s["rfc"] == f.emisor_rfc and s["motivo"] == motivo and s["duenio"] == d.clave:
                    s["claves"].append(clave)   # el mismo emisor ya espera tu respuesta: sin otro aviso
                    log.info("Otra factura de %s espera la misma respuesta.", f.emisor_rfc)
                    return
        token = secrets.token_hex(4)
        while token in sols:
            token = secrets.token_hex(4)
        texto = self._texto_revision(f, d, motivo, origen, sat)
        sols[token] = {"rfc": f.emisor_rfc, "nombre": f.emisor_nombre[:120], "duenio": d.clave, "motivo": motivo,
                       "claves": [clave], "fecha": self.hoy().isoformat(), "recordado": "", "texto": texto}
        if self.callado:
            self.resumen["por_revisar"] += 1
        self._avisar(texto, self._botones(token))

    def _botones(self, token):
        if not self.cfg.usuarios_permitidos:
            return None   # sin a quién permitirle los botones: se resuelve moviendo el archivo
        return [("✅ Es mía", f"/fact_si {token}"), ("🚫 No la reconozco", f"/fact_no {token}")]

    def _resolver(self, token, aprobada, como):
        """Mueve las facturas de una solicitud y anota al emisor. Devuelve el texto para el aviso."""
        sol = self.estado.d["solicitudes"][token]
        d = self.cfg.duenios.get(sol["duenio"])
        if d is not None and not self.nc.existe(d.carpeta):
            raise FaltaCarpeta(f"No encuentro la carpeta «{d.carpeta}» en Nextcloud.")
        destinos = set()
        for clave in sol["claves"]:
            reg = self.estado.d["facturas"].get(clave)
            if not reg or reg.get("estado") != "por_revisar" or d is None:
                continue
            hacia = f"{SUBCARPETA[reg['lado']]}/{reg['anio']}" if aprobada else NO_RECONOCIDAS
            for ext in (".xml", ".pdf"):
                self._mover(d.carpeta, reg["carpeta"], hacia, reg["archivo"] + ext)
            reg["estado"] = "guardada" if aprobada else "rechazada"
            reg["carpeta"] = hacia
            destinos.add(hacia)
            if aprobada:
                self.sucias.add((reg["duenio"], reg["lado"], reg["anio"]))
                self._evento_guardada(reg)
        del self.estado.d["solicitudes"][token]   # hasta aquí: si Nextcloud falla a la mitad, se puede volver a apretar
        quien = nombres.nombre_corto(sol.get("nombre", ""), sol["rfc"])
        if aprobada:
            if sol["motivo"] in ("nuevo", "bloqueado", "sin_sat"):
                self.estado.d["emisores"][sol["rfc"]] = {"nombre": sol.get("nombre", "")[:120], "estado": "conocido",
                                                         "desde": self.hoy().isoformat()}
            log.info("Facturas de %s aprobadas (%s).", sol["rfc"], como)
            extra = (f" y {quien} ya queda como conocido" if sol["motivo"] in ("nuevo", "bloqueado") else "")
            if sol["rfc"] in self.cfg.no_reconocidos:
                extra += " (ojo: sigue en emisores_no_reconocidos de las opciones)"
            return f"✅ Es tuya: la guardé en «{', '.join(sorted(destinos)) or 'su carpeta'}»{extra}."
        self.estado.d["emisores"][sol["rfc"]] = {"nombre": sol.get("nombre", "")[:120], "estado": "no_reconocido",
                                                 "desde": self.hoy().isoformat()}
        log.info("Facturas de %s rechazadas (%s).", sol["rfc"], como)
        return (f"🚫 No la reconociste: quedó aparte en «{NO_RECONOCIDAS}» y no entra a la tabla. Si llega otra de "
                f"{quien}, te vuelvo a preguntar. Coméntalo con tu contador: es una factura a tu RFC.")

    def procesar_boton(self, ev):
        """Un botón ✅/🚫 que apretaste en Telegram (evento telegram_callback de Home Assistant)."""
        m = RE_BOTON.fullmatch(str(ev.get("data") or ""))
        if not m:
            return
        accion, token = m.groups()
        cb = ev.get("id")
        mensaje = ev.get("message") or {}
        chat, mid, original = ev.get("chat_id"), mensaje.get("message_id"), str(mensaje.get("text") or "")
        usuario = str(ev.get("user_id") or "")
        av = self.avisos_botones
        if not self.cfg.usuarios_permitidos or usuario not in self.cfg.usuarios_permitidos:
            log.warning("Botón de facturas apretado por un usuario no permitido (%s); lo ignoro.", usuario or "?")
            av.responder_boton(cb, "Este botón no está habilitado para ti.")
            return
        if accion == "prueba":
            av.responder_boton(cb, "Los botones funcionan ✅")
            av.editar(chat, mid, (original + "\n\n✅ Botón probado.").strip())
            return
        if self.simular:
            av.responder_boton(cb, "El add-on está en simulación: contesta cuando esté en normal.")
            return
        if token not in self.estado.d["solicitudes"]:
            av.responder_boton(cb, "Ese aviso ya estaba resuelto.")
            return
        self._listados = {}
        try:
            texto = self._resolver(token, accion == "si", "botón")
        except Exception as e:  # noqa: BLE001
            log.error("Al resolver el botón: %s", e)
            av.responder_boton(cb, "No pude hacerlo ahora (Nextcloud no respondió o falta la carpeta). "
                                   "Vuelve a apretarlo en un rato.")
            self._guardar_estado()
            return
        av.responder_boton(cb, "Listo")
        av.editar(chat, mid, (original + "\n\n" + texto).strip())
        try:
            self.rehacer_tablas()
        finally:
            self._guardar_estado()

    def revisar_por_revisar(self):
        """Si moviste a mano una factura de «Por revisar» a su carpeta del año, cuenta como aprobada; si la
        borraste o la moviste a otro lado, como rechazada. Y un recordatorio a los 3 días sin respuesta."""
        if self.simular:
            return   # en simulación no se guardó nada en «Por revisar»
        for token, sol in list(self.estado.d["solicitudes"].items()):
            d = self.cfg.duenios.get(sol["duenio"])
            if d is None:
                continue
            en_revision = self.nc.listar(f"{d.carpeta}/{POR_REVISAR}")
            if en_revision is None:
                log.warning("No encuentro la carpeta «%s» de %s; no toco lo que espera respuesta.", POR_REVISAR, d.nombre)
                continue
            aprobadas, rechazadas = [], []
            for clave in list(sol["claves"]):
                reg = self.estado.d["facturas"].get(clave)
                if not reg or reg.get("estado") != "por_revisar" or reg["archivo"] + ".xml" in en_revision:
                    continue
                anio = f"{SUBCARPETA[reg['lado']]}/{reg['anio']}"
                if reg["archivo"] + ".xml" in self._listar(f"{d.carpeta}/{anio}"):
                    reg.update({"estado": "guardada", "carpeta": anio})
                    self.sucias.add((reg["duenio"], reg["lado"], reg["anio"]))
                    aprobadas.append(clave)
                    self._evento_guardada(reg)
                else:
                    reg["estado"] = "rechazada"
                    rechazadas.append(clave)
                sol["claves"].remove(clave)
            if aprobadas or rechazadas:
                log.info("«Por revisar»: %s de %s movidas a mano (%s aprobadas, %s rechazadas).",
                         len(aprobadas) + len(rechazadas), sol["rfc"], len(aprobadas), len(rechazadas))
            if not sol["claves"]:
                del self.estado.d["solicitudes"][token]
                if aprobadas or rechazadas:
                    self.estado.d["emisores"][sol["rfc"]] = {
                        "nombre": sol.get("nombre", "")[:120], "estado": "conocido" if aprobadas else "no_reconocido",
                        "desde": self.hoy().isoformat()}
                continue
            dias = (self.hoy() - date.fromisoformat(sol["fecha"])).days
            if not sol.get("recordado") and dias >= DIAS_RECORDATORIO and self.en_horario():
                sol["recordado"] = self.hoy().isoformat()
                self._avisar("🔁 Sigue esperando tu respuesta:\n" + sol["texto"], self._botones(token))

    # ------------------------------------------------------------------ SAT
    def _ruta_pendiente(self, uuid):
        return os.path.join(self.estado.carpeta, "pendientes", f"{uuid}.xml")

    def _esperar_sat(self, f, datos, duenio, lado, origen, confiable, historial, sat):
        clave = f"{f.uuid}|{duenio}|{lado}"
        if self.simular:
            self._pendientes_mem[f.uuid] = bytes(datos)
        else:
            os.makedirs(os.path.dirname(self._ruta_pendiente(f.uuid)), exist_ok=True)
            with open(self._ruta_pendiente(f.uuid), "wb") as fh:
                fh.write(bytes(datos))
        self.estado.d["sin_confirmar"][clave] = {
            "uuid": f.uuid, "duenio": duenio, "lado": lado, "origen": origen, "confiable": bool(confiable),
            "historial": bool(historial), "primero": self.hoy().isoformat(),
            "ultimo": self.ahora().isoformat(timespec="seconds"), "resultado": sat.resultado}
        if self.callado:
            self.resumen["esperando_sat"] += 1
        log.info("%s: %s: el SAT %s; la vuelvo a consultar más tarde (hasta %s días).",
                 origen, self._describir(f, lado), sat.texto(), self.cfg.dias_sat)

    def _leer_pendiente(self, uuid):
        if uuid in self._pendientes_mem:
            return self._pendientes_mem[uuid]
        try:
            with open(self._ruta_pendiente(uuid), "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    def _soltar_pendiente(self, clave, uuid):
        self.estado.d["sin_confirmar"].pop(clave, None)
        if any(p.get("uuid") == uuid for p in self.estado.d["sin_confirmar"].values()):
            return   # el mismo XML sigue esperando por el otro lado (emitida/recibida)
        self._pendientes_mem.pop(uuid, None)
        if not self.simular:
            try:
                os.remove(self._ruta_pendiente(uuid))
            except FileNotFoundError:
                pass

    def revisar_sin_confirmar(self):
        for clave, p in list(self.estado.d["sin_confirmar"].items()):
            try:
                ultimo = datetime.fromisoformat(p["ultimo"])
                if ultimo.tzinfo is None:
                    ultimo = ultimo.replace(tzinfo=self.cfg.zona)
                if self.ahora() - ultimo < timedelta(minutes=55):
                    continue   # una consulta por hora
            except (KeyError, ValueError):
                pass
            datos = self._leer_pendiente(p["uuid"])
            if datos is None:
                self.estado.d["sin_confirmar"].pop(clave, None)
                continue
            f = cfdi.leer(datos)
            sat = self._consultar(f)
            p["ultimo"] = self.ahora().isoformat(timespec="seconds")
            if sat is None or sat.confirmado:
                self._decidir(f, datos, p["duenio"], p["lado"], p["origen"], p["confiable"], False, sat)
                self._soltar_pendiente(clave, p["uuid"])   # ya guardada: si Nextcloud falló, se reintenta en una hora
                continue
            p["resultado"] = sat.resultado
            dias = (self.hoy() - date.fromisoformat(p["primero"])).days
            if dias < self.cfg.dias_sat:
                continue
            if sat.resultado == "no_encontrado":
                self._soltar_pendiente(clave, p["uuid"])
                quien = nombres.nombre_corto(f.emisor_nombre, f.emisor_rfc)
                log.warning("%s: %s sigue sin aparecer en el SAT; no la guardo.", p["origen"],
                            self._describir(f, p["lado"]))
                self._avisar(f"⚠️ Una factura que llegó por {p['origen']} no aparece en el SAT después de "
                             f"{dias} días: dice ser de {quien} (RFC {f.emisor_rfc}), del {fecha_corta(f.fecha)}, por "
                             f"${nombres.importe(f.total)} {f.moneda}. Puede ser falsa: no la guardé. Si es de un "
                             "proveedor real, pídele que la revise.")
            else:   # el SAT no respondió en todos estos días: que decida Lalo
                d = self.cfg.duenios[p["duenio"]]
                self._guardar(f, datos, p["duenio"], p["lado"], POR_REVISAR, p["origen"], sat, "por_revisar")
                self._soltar_pendiente(clave, p["uuid"])
                self._pedir_revision(f, clave, d, "sin_sat", p["origen"], sat)

    def revision_mensual(self):
        """Una vez al mes (en horario), vuelve a consultar las facturas del año y las del año anterior hasta abril."""
        if self.sat is None or not self.cfg.consultar_sat or self.callado:
            return
        mes = self.hoy().strftime("%Y-%m")
        if self.estado.d["meta"].get("revision_sat") == mes or not self.en_horario():
            return
        hoy = self.hoy()
        consultadas = 0
        for reg in self.estado.d["facturas"].values():
            if reg.get("estado") != "guardada" or reg.get("sat_resultado") == "cancelado":
                continue
            if hoy > date(int(reg["anio"]) + 1, 4, 30) or reg.get("sat_fecha", "")[:7] == mes:
                continue
            f = SimpleNamespace(uuid=reg["uuid"], emisor_rfc=reg["emisor_rfc"], receptor_rfc=reg["receptor_rfc"],
                                total=reg["total"], sello8=reg.get("sello8", ""))
            sat = self.sat.consultar(f)
            consultadas += 1
            if not sat.confirmado:
                continue
            antes = reg.get("sat_resultado")
            reg.update({"sat_estado": sat.estado or sat.texto(), "sat_resultado": sat.resultado,
                        "sat_fecha": hoy.isoformat()})
            self.sucias.add((reg["duenio"], reg["lado"], reg["anio"]))
            d = self.cfg.duenios.get(reg["duenio"])
            lado_txt = "de " + nombres.nombre_corto(reg["emisor_nombre"], reg["emisor_rfc"]) if reg["lado"] == "recibida" \
                else "que emitiste a " + nombres.nombre_corto(reg["receptor_nombre"], reg["receptor_rfc"])
            if sat.resultado == "cancelado" and antes != "cancelado":
                self._regenerar_pdf(reg, sat)
                self._avisar(f"⚠️ Se canceló en el SAT una factura {lado_txt} del "
                             f"{fecha_corta(datetime.fromisoformat(reg['fecha']))} por ${nombres.importe(float(reg['total']))} "
                             f"{reg['moneda']} ({d.nombre if d else reg['duenio']}, «{reg['carpeta']}»). La marqué en la tabla.")
            if sat.efos and not reg.get("efos"):
                reg["efos"] = True
                self._avisar(f"⚠️ El emisor {nombres.nombre_corto(reg['emisor_nombre'], reg['emisor_rfc'])} "
                             f"(RFC {reg['emisor_rfc']}) ahora aparece en la lista del SAT de operaciones simuladas "
                             "(69-B). Coméntalo con tu contador.")
        self.estado.d["meta"]["revision_sat"] = mes
        log.info("Revisión mensual en el SAT: %s facturas consultadas.", consultadas)

    def _regenerar_pdf(self, reg, sat):
        d = self.cfg.duenios.get(reg["duenio"])
        if d is None or self.simular:
            return
        carpeta = f"{d.carpeta}/{reg['carpeta']}"
        try:
            f = cfdi.leer(self.nc.descargar(carpeta, reg["archivo"] + ".xml"))
            self.nc.subir(carpeta, reg["archivo"] + ".pdf", pdf.generar(f, sat, self.ahora()), "application/pdf",
                          sobrescribir=True)
        except Exception as e:  # noqa: BLE001
            log.warning("No pude rehacer el PDF de %s: %s", reg["archivo"], e)

    # ------------------------------------------------------------------ «Por importar»
    def revisar_por_importar(self):
        for d in self.cfg.duenios.values():
            carpeta = f"{d.carpeta}/{POR_IMPORTAR}"
            for nombre, info in sorted(self._listar(carpeta, base=d.carpeta).items()):
                if self.ahora().timestamp() - float(info.get("modificado") or 0) < EDAD_MIN_IMPORTAR:
                    continue
                ext = adjuntos.extension(nombre)
                resultados = []
                if ext in ("xml", "zip") and int(info.get("tamano") or 0) <= adjuntos.MAX_PARTE:
                    datos = self.nc.descargar(carpeta, nombre)
                    xmls = [(nombre, datos)] if ext == "xml" else adjuntos.revisar_zip(datos, nombre,
                                                                                         self._claves_zip()).xmls
                    resultados = [self.procesar_xml(x, origen="«Por importar»", confiable=True) for _, x in xmls]
                buenas = [r for r in resultados if r in ("guardada", "por_revisar", "ya", "esperando_sat")]
                destino = f"{POR_IMPORTAR}/Importados/{self.hoy():%Y-%m}" if buenas else f"{POR_IMPORTAR}/No reconocidos"
                cuenta = Counter(resultados)
                log.info("«Por importar» de %s: «%s»: %s → «%s».", d.nombre, nombre,
                         ", ".join(f"{k} {v}" for k, v in sorted(cuenta.items())) or "sin facturas", destino)
                if self.simular:
                    continue
                self.nc.asegurar_carpeta(f"{d.carpeta}/{destino}", d.carpeta)
                final = self._nombre_libre(f"{d.carpeta}/{destino}", nombre)
                self.nc.mover(carpeta, nombre, f"{d.carpeta}/{destino}", final)
                self._olvidar(carpeta, f"{d.carpeta}/{destino}")

    # ------------------------------------------------------------------ tablas
    def rehacer_tablas(self):
        for duenio, lado, anio in sorted(self.sucias):
            d = self.cfg.duenios.get(duenio)
            if d is None:
                continue
            regs = [r for r in self.estado.d["facturas"].values()
                    if r.get("duenio") == duenio and r.get("lado") == lado and r.get("anio") == anio
                    and r.get("estado") == "guardada"]
            carpeta = f"{d.carpeta}/{SUBCARPETA[lado]}/{anio}"
            nombre = f"Facturas {'recibidas' if lado == 'recibida' else 'emitidas'} {anio}.xlsx"
            if self.simular:
                log.info("[simulación] rehacería «%s» (%s facturas).", nombre, len(regs))
                continue
            datos = tabla.libro(regs, lado, self.estado.d["emisores"], anio, self.ahora())
            self.nc.asegurar_carpeta(carpeta, d.carpeta)
            self.nc.subir(carpeta, nombre, datos, XLSX, sobrescribir=True)
            self._olvidar(carpeta)
            log.info("Tabla «%s» al día (%s facturas).", nombre, len(regs))
        self.sucias.clear()

    # ------------------------------------------------------------------ historial
    def _resumen_historial(self, fallas=()):
        c = self.resumen
        partes = []
        for d in self.cfg.duenios.values():
            r, e = c[f"{d.clave}|recibida"], c[f"{d.clave}|emitida"]
            if r or e:
                partes.append(f"{d.nombre}: {r} recibidas y {e} emitidas")
        n_hist = sum(1 for em in self.estado.d["emisores"].values() if em.get("estado") == "historial")
        if partes:
            nuevas = "; ".join(partes) + "."
        elif c["ya"]:
            nuevas = "Nada nuevo: lo de ese periodo ya estaba guardado."
        else:
            nuevas = "No encontré facturas en ese periodo."
        lineas = [f"📚 Historial de facturas listo (desde el {fecha_corta(self.cfg.historial_desde)}).", nuevas,
                  f"Emisores del historial: {n_hist}. Revisa la hoja «Emisores» de la tabla de cada año; si no "
                  "reconoces alguno, ponlo en emisores_no_reconocidos."]
        if c["esperando_sat"]:
            lineas.append(f"{c['esperando_sat']} no aparecen todavía en el SAT: las vuelvo a consultar unos días.")
        if c["canceladas"]:
            lineas.append(f"{c['canceladas']} ya estaban canceladas en el SAT (marcadas en la tabla).")
        if c["por_revisar"]:
            lineas.append(f"{c['por_revisar']} quedaron en «Por revisar» (te pregunté por cada una).")
        if c["ajenas"]:
            genericas = [f"{c[f'generico|{rfc}']} a {texto} ({rfc})" for rfc, texto in RFC_GENERICOS.items()
                         if c[f"generico|{rfc}"]]
            lineas.append(f"{c['ajenas']} no venían a nombre de tus RFC"
                          + (f", entre ellas {' y '.join(genericas)}" if genericas else "") + ": no las guardé.")
        if self.zip_cerrados:
            avisados = self.estado.d["meta"].setdefault("zip_cerrado", {})
            for usuario, _, carpeta in self.zip_cerrados:
                avisados.setdefault(f"{usuario}|{carpeta}", self.hoy().isoformat())
            lineas.append("🔒 Facturas en ZIP con contraseña que no abrieron con tus RFC: " + ", ".join(
                f"{corto} «{self._carpeta_visible(carpeta)}» ({n})"
                for (_, corto, carpeta), n in sorted(self.zip_cerrados.items())) + ". No las guardé.")
        if fallas:
            lineas.append(f"⚠️ No pude leer: {', '.join(fallas)}. Revisa el registro y vuelve a prender «historial» "
                          "cuando se arregle (lo que ya se guardó no se repite).")
        self.estado.d["meta"]["historial"] = self.hoy().isoformat()
        self._avisar("\n".join(lineas))

    # ------------------------------------------------------------------ prueba
    def probar_facturas(self, dias=60):
        """Lista lo que haría con las facturas de los correos de `dias` días, sin guardar ni avisar nada."""
        desde = self.hoy() - timedelta(days=dias)
        vistos = 0
        self.revisar_raices()
        for b in self.cfg.buzones:
            try:
                with self.Lector(b) as lec:
                    carpetas = lec.carpetas()
                    log.info("Buzón %s: reviso %s carpetas: %s.", b.corto, len(carpetas),
                             ", ".join(n for _, n in carpetas))
                    for crudo, nombre in carpetas:
                        lec.abrir(crudo)
                        for uid in lec.buscar(desde_fecha=desde):
                            msg = lec.traer(uid)
                            if msg is None:
                                continue
                            rev = adjuntos.revisar_correo(msg, self._claves_zip())
                            origen = f"{b.corto} «{nombre}»"
                            if rev.peligrosos:
                                log.info("  ⚠️ %s, correo %s: adjunto peligroso: %s", origen, uid,
                                         "; ".join(rev.peligrosos))
                            for _, datos in rev.xmls:
                                vistos += 1
                                log.info("  %s: %s", origen, self._que_haria(datos))
            except Exception as e:  # noqa: BLE001
                log.error("Buzón %s: %s", b.corto, e)
        log.info("probar-facturas: %s XML revisados en %s días. No guardé nada ni avisé.", vistos, dias)
        return vistos

    def _que_haria(self, datos):
        try:
            f = cfdi.leer(datos)
        except cfdi.NoEsCfdi:
            return "un XML que no es factura (se ignora)"
        except cfdi.CfdiInvalido as e:
            return f"un XML de factura que no se puede leer: {e} (avisaría)"
        lados = self._lados(f)
        if not lados:
            return f"factura {f.uuid[:8]} de {f.emisor_rfc} para {f.receptor_rfc}: no es de tus RFC (se ignora)"
        sat = self._consultar(f)
        partes = []
        for duenio, lado in lados:
            d = self.cfg.duenios[duenio]
            clave = f"{f.uuid}|{duenio}|{lado}"
            reg = self.estado.d["facturas"].get(clave)
            if reg and reg.get("estado") in GUARDADAS:
                accion = f"ya está ({reg['estado'].replace('_', ' ')})"
            elif sat is not None and not sat.confirmado:
                accion = f"esperaría al SAT ({sat.texto()})"
            elif lado == "emitida":
                accion = f"guardaría en «{SUBCARPETA[lado]}/{f.fecha.year}»"
            else:
                motivo = self._motivo_revision(f, sat, False, False)
                accion = (f"guardaría en «{SUBCARPETA[lado]}/{f.fecha.year}»" if motivo is None else
                          {"nuevo": "la dejaría en «Por revisar» y te preguntaría (emisor nuevo)",
                           "bloqueado": "la dejaría en «Por revisar» (emisor no reconocido)",
                           "efos": "la dejaría en «Por revisar» (emisor en la lista 69-B)"}[motivo])
            partes.append(f"{d.nombre}, {lado}: {accion}")
        return (f"{self._describir(f, lados[0][1])} · SAT: {sat.texto() if sat else 'sin consultar'} · "
                + "; ".join(partes))
