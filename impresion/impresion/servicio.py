"""Lo que hace el add-on con cada archivo, venga de Telegram o de la carpeta «Imprimir» de Nextcloud: revisarlo,
mandar una tarjeta con botones para escoger cómo imprimirlo, mandarlo a la impresora cuando se aprieta
«Imprimir» y avisar cómo terminó. En los registros nunca van nombres de archivo ni textos: solo números.

Un archivo de Nextcloud con «directo» entre los corchetes no lleva tarjeta (quien lo dejó ya preguntó): se imprime
enseguida y cómo va sale como evento `impresion_aviso` de Home Assistant, con un número que lo identifica y sin su
nombre, en vez de mensajes de Telegram."""
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, replace
from datetime import datetime

from . import archivos
from .archivos import TIPOS, Rechazo
from .cups import ErrorCups, motivo_final, problemas
from .ha import ErrorHa
from .ipp import ErrorIpp
from .nextcloud import AccesoNegado, FaltaCarpeta, YaExiste
from .opciones import (MAX_COPIAS, MEDIDAS, PAPELES, ErrorOpciones, Opciones, con_orientacion, hojas, interpretar,
                       paginas_elegidas, rango_escrito, resumen)

log = logging.getLogger("impresion")

CARPETA_TRABAJO = "/media/impresion/entrada"
IMPRESOS, NO_IMPRESOS, EN_ESPERA = "Impresos", "No impresos", "En espera"
HORAS_TARJETA = 24            # una tarjeta sin «Imprimir» caduca
SEG_ESCRIBIR = 600            # tiempo para escribir las páginas después de apretar «Páginas»
SEG_DIRECTO = 15              # cada cuánto se le pregunta a la impresora misma mientras un trabajo no sale
SEG_PROBLEMA = 20             # un problema de la impresora tiene que durar esto para avisarlo
SEG_SUBIENDO = 15             # en Nextcloud, un archivo más reciente que esto puede estar subiéndose
MAX_FALLAS_CUPS = 100         # preguntas seguidas sin respuesta de CUPS (unos 5 min) antes de dar un trabajo por perdido
NO_TIPO = ("solo imprimo PDF, JPG y PNG (un Word o un Excel, guárdalo como PDF; una foto de iPhone, "
           "mándala como foto)")
CAMPOS_ORIGEN = ("origen", "chat", "tema", "msg", "aviso")   # aviso: el número de un archivo «directo»
EVENTO = "impresion_aviso"    # cómo va un archivo «directo»: {"id", "estado", "detalle"?, "simulacion"?}
ETIQUETA_ORIENTACION = {"auto": "🔄 Orientación: automática", "vertical": "↕️ Orientación: vertical",
                        "horizontal": "↔️ Orientación: horizontal"}
ORIENTACION_DICHA = {"auto": "automática", "vertical": "vertical", "horizontal": "horizontal"}
SIGUIENTE_ORIENTACION = {"auto": "vertical", "vertical": "horizontal", "horizontal": "auto"}


@dataclass
class Preparado:
    ruta: str
    tipo: str             # pdf, jpg o png (por su contenido)
    paginas_doc: int
    opciones: Opciones
    por_copia: int        # páginas que salen de una copia

    @property
    def es_imagen(self):
        return self.tipo != "pdf"

    @property
    def total(self):
        return self.por_copia * self.opciones.copias

    def resumen(self, base):
        return resumen(self.opciones, self.por_copia, self.paginas_doc, self.es_imagen, base)


def _origen(p):
    return {k: p.get(k) for k in CAMPOS_ORIGEN}


class Servicio:
    def __init__(self, cfg, estado, ha, cups, nc=None, simular=False, reloj=time.time,
                 carpeta=CARPETA_TRABAJO, correr=None):
        self.cfg = cfg
        self.estado = estado
        self.ha = ha
        self.cups = cups
        self.nc = nc
        self.simular = simular
        self.reloj = reloj
        self.carpeta = carpeta
        self.correr = correr
        self._directo = (float("-inf"), [])   # (cuándo, problemas) de la última pregunta a la impresora

    # ------------------------------------------------------------------ mensajes (todos sin sonido)
    def _enviar(self, origen, texto, botones=None, contestar=True):
        chat = origen.get("chat")
        if chat is None:
            log.info("[sin chat de avisos] %s", texto.split(" ", 1)[0])
            return None
        try:
            return self.ha.enviar(chat, texto, tema=origen.get("tema") or None,
                                  responder_a=origen.get("msg") if contestar else None, botones=botones)
        except ErrorHa as e:
            log.error("No pude mandar un mensaje por Telegram: %s", e)
            return None

    def _editar(self, origen, numero, texto, botones=None):
        """Edita el mensaje `numero`; si no se puede (o no hay), manda uno nuevo. Devuelve el número que quedó."""
        if numero and origen.get("chat") is not None:
            try:
                self.ha.editar(origen["chat"], numero, texto, botones)
                return numero
            except ErrorHa as e:
                log.warning("No pude editar un mensaje de Telegram (%s); mando uno nuevo.", e)
        return self._enviar(origen, texto, botones)

    def _reemplazar(self, origen, numero, texto, botones=None):
        """Borra el mensaje `numero` y manda `texto` como uno nuevo, para que quede al final del chat."""
        if numero and origen.get("chat") is not None:
            try:
                self.ha.borrar(origen["chat"], numero)
            except ErrorHa as e:
                log.warning("No pude borrar un mensaje de Telegram: %s", e)
        return self._enviar(origen, texto, botones)

    def _contestar_boton(self, cb, texto):
        if not cb:
            return
        try:
            self.ha.contestar_boton(cb, texto)
        except ErrorHa as e:
            log.warning("No pude contestar el botón: %s", e)

    def _origen_nc(self):
        lugar = self.cfg.avisos
        return {"origen": "nextcloud", "chat": lugar.chat if lugar else None, "tema": lugar.tema if lugar else 0,
                "msg": None}

    def _avisar_directo(self, origen, estado, detalle=""):
        """Cómo va un archivo «directo» (sin tarjeta ni mensajes): como evento de Home Assistant, para el add-on que
        lo dejó. Estados: imprimiendo, esperando, impreso, cancelado, fallo, rechazado, perdido y simulado."""
        if origen.get("origen") != "directo" or not origen.get("aviso"):
            return
        datos = {"id": origen["aviso"], "estado": estado}
        if detalle:
            datos["detalle"] = str(detalle)[:300]
        if self.simular:
            datos["simulacion"] = True
        try:
            self.ha.evento(EVENTO, datos)
            log.info("Aviso «%s» de un archivo directo.", estado)
        except ErrorHa as e:
            log.warning("No pude avisar cómo va un archivo directo: %s", e)

    def _aviso_diario(self, clave, texto):
        hoy = datetime.fromtimestamp(self.reloj(), self.cfg.zona).date().isoformat()
        meta = self.estado.d["meta"]
        if meta.get(f"aviso_{clave}") == hoy:
            return
        meta[f"aviso_{clave}"] = hoy
        self._enviar(self._origen_nc(), texto, contestar=False)
        self.estado.guardar()

    # ------------------------------------------------------------------ revisar y mandar
    def _revisar(self, ruta, declarado):
        return archivos.revisar(ruta, declarado, **({"correr": self.correr} if self.correr else {}))

    def _opciones_iniciales(self, texto, tipo, paginas):
        """Las de siempre más lo que diga el comentario (o los corchetes del nombre). Si algo no se puede, se
        deja como siempre y se explica en la tarjeta."""
        nota = ""
        try:
            o = interpretar(texto, self.cfg.base)
        except ErrorOpciones as e:
            o, nota = self.cfg.base, f"No usé lo que escribiste: {e}."
        if tipo != "pdf":
            o = replace(o, paginas="", caras="una")     # una foto: una hoja
        elif o.paginas:
            try:
                paginas_elegidas(o.paginas, paginas)
            except ErrorOpciones as e:
                o, nota = replace(o, paginas=""), f"{str(e)[:1].upper()}{str(e)[1:]}; dejé todas."
        return o, nota

    def _preparar(self, ruta, declarado, o):
        tipo, paginas = self._revisar(ruta, declarado)
        if tipo != "pdf":
            o = replace(o, paginas="", caras="una")
        try:
            por_copia = paginas_elegidas(o.paginas, paginas) if tipo == "pdf" else 1
        except ErrorOpciones as e:
            raise Rechazo(str(e)) from e
        return Preparado(ruta, tipo, paginas, o, por_copia)

    def _mandar(self, origen, prep, etiqueta, numero_msg=None, extra=None):
        """Manda a la impresora (o lo simula) y deja el mensaje «Imprimiendo…» con su botón Cancelar."""
        res = prep.resumen(self.cfg.base)
        if self.simular:
            self._editar(origen, numero_msg, f"🧪 Simulación: imprimiría {etiqueta} — {res}. "
                                             "No mandé nada a la impresora.")
            self._avisar_directo(origen, "simulado", res)
            return None
        ruta = prep.ruta
        try:
            if not self.cups.asegurar_cola():
                raise Rechazo("la impresora no responde y todavía no la conozco; préndela y vuelve a mandarlo")
            ruta, opciones = self._convertir(prep)
            titulo = re.sub(r"[«»]", "", etiqueta).replace(" (de Nextcloud)", "")
            numero = self.cups.enviar(ruta, titulo, opciones, prep.opciones.copias)
        except ErrorCups as e:
            log.error("CUPS no aceptó el trabajo: %s", e)
            raise Rechazo("la cola de impresión no lo aceptó") from e
        finally:
            if ruta != prep.ruta:
                archivos.borrar(ruta)
        clave = origen["origen"][0] + secrets.token_hex(4)
        texto = f"🖨️ Imprimiendo {etiqueta} — {res}"
        botones = [("❌ Cancelar", f"/impr_cancelar {clave}")]
        if numero_msg:
            numero_msg = self._editar(origen, numero_msg, texto, botones)
        else:
            numero_msg = self._enviar(origen, texto, botones)
        self.estado.d["trabajos"][clave] = {
            **_origen(origen), "cups": numero, "etiqueta": etiqueta, "resumen": res, "paginas": prep.total,
            "msg_estado": numero_msg, "inicio": self.reloj(), **(extra or {})}
        self.estado.guardar()
        log.info("Trabajo %s en la impresora (%s, %s página(s) en total).", numero, prep.tipo.upper(), prep.total)
        self._avisar_directo(origen, "imprimiendo", res)
        return clave

    def _convertir(self, prep):
        """(archivo, opciones de lp) listos para CUPS. Las fotos pasan a una hoja PDF; en blanco y negro, el PDF se
        pasa a gris aquí (con solo las páginas pedidas), para que a la impresora le llegue gris de verdad. Con
        orientación vertical u horizontal, cada página se acomoda aquí en la hoja (CUPS ya no la gira)."""
        o = prep.opciones
        opciones = o.para_cups(prep.es_imagen)
        orientar = o.orientacion != "auto"
        if not prep.es_imagen and o.color != "bn" and not orientar:
            return prep.ruta, opciones
        kw = {"correr": self.correr} if self.correr else {}
        hecho = []                                      # los intermedios, para borrarlos si algo falla
        try:
            destino = self._temporal(hecho)
            if prep.es_imagen:
                archivos.imagen_a_pdf(prep.ruta, destino, gris=o.color == "bn")
            elif orientar:
                archivos.pdf_con_ghostscript(prep.ruta, destino, o.paginas, gris=o.color == "bn", aplanar=True, **kw)
                opciones.pop("page-ranges", None)       # ya solo trae esas páginas
            else:
                archivos.pdf_a_gris(prep.ruta, destino, o.paginas, **kw)
                opciones.pop("page-ranges", None)
            if orientar:
                origen, destino = destino, self._temporal(hecho)
                archivos.orientar(origen, destino, o.orientacion, MEDIDAS[o.papel])
                archivos.borrar(origen)
        except Rechazo:
            for ruta in hecho:
                archivos.borrar(ruta)
            raise
        return destino, opciones

    def _temporal(self, hecho):
        ruta = os.path.join(self.carpeta, f"cv_{secrets.token_hex(6)}.pdf")
        hecho.append(ruta)
        return ruta

    # ------------------------------------------------------------------ la tarjeta
    def _op_de(self, p):
        if isinstance(p.get("op"), dict):
            return Opciones.de_dict(p["op"], self.cfg.base)
        try:      # preguntas de la versión 0.1.0: solo guardaban el texto
            return interpretar(p.get("texto") or "", self.cfg.base)
        except ErrorOpciones:
            return self.cfg.base

    def _texto_tarjeta(self, p):
        o, tipo, paginas_doc = self._op_de(p), p.get("tipo", "pdf"), int(p.get("paginas_doc") or 1)
        es_imagen = tipo != "pdf"
        try:
            por_copia = 1 if es_imagen else paginas_elegidas(o.paginas, paginas_doc)
        except ErrorOpciones:
            por_copia = paginas_doc
        total, cuantas_hojas = por_copia * o.copias, hojas(o, por_copia, es_imagen)
        if es_imagen:
            cabeza = f"🖼️ {p['etiqueta']} · {TIPOS.get(tipo, tipo.upper())}"
        else:
            cabeza = f"📄 {p['etiqueta']} · PDF de {paginas_doc} página" + ("s" if paginas_doc != 1 else "")
        lineas = [("🧪 Simulación · " if self.simular else "") + cabeza,
                  f"Va a salir: {resumen(o, por_copia, paginas_doc, es_imagen)}"]
        if total != por_copia or cuantas_hojas != total:
            lineas.append(f"En total: {total} página{'s' if total != 1 else ''} en {cuantas_hojas} "
                          f"hoja{'s' if cuantas_hojas != 1 else ''}")
        if total > self.cfg.max_paginas:
            lineas.append(f"⚠️ Son {total} páginas: revisa antes de imprimir.")
        if o.papel != self.cfg.base.papel:
            lineas.append(f"📏 Pon papel {PAPELES[o.papel][0]} en la bandeja.")
        if p.get("nota"):
            lineas.append(f"⚠️ {p['nota']}")
        if p.get("escribiendo"):
            lineas.append("✍️ Escríbeme las páginas que quieres, por ejemplo 1-3,5 (o «todas»).")
        return "\n".join(lineas)

    def _botones_tarjeta(self, token, p):
        o, es_imagen = self._op_de(p), p.get("tipo", "pdf") != "pdf"

        def boton(texto, accion, marcado=False):
            return (f"{texto} ✓" if marcado else texto, f"/impr_t {token} {accion}")
        renglones = [[boton("🎨 Color", "color", o.color == "color"), boton("⚫ Blanco y negro", "bn", o.color == "bn")]]
        if not es_imagen:
            doble = "📑 Doble cara (lado corto)" if o.caras == "corta" else "📑 Doble cara"
            renglones.append([boton("📄 Una cara", "una", o.caras == "una"), boton(doble, "doble", o.caras != "una")])
        renglones.append([boton("➖", "menos"), boton(f"{o.copias} copia{'s' if o.copias != 1 else ''}", "copias"),
                          boton("➕", "mas")])
        renglones.append([boton("Carta", "carta", o.papel == "carta"), boton("Oficio", "oficio", o.papel == "oficio"),
                          boton("A4", "a4", o.papel == "a4")])
        renglones.append([boton(ETIQUETA_ORIENTACION[o.orientacion], "orientacion")])
        extra = []
        if not es_imagen and int(p.get("paginas_doc") or 1) > 1:
            extra.append(boton(f"🔢 Páginas: {o.paginas.replace(',', ', ') or 'todas'}", "paginas"))
        extra.append(boton("✨ Calidad alta", "calidad", o.calidad_alta))
        renglones.append(extra)
        renglones.append([boton("🖨️ Imprimir", "ok"), boton("✖️ Cancelar", "no")])
        return renglones

    def _tarjeta_nueva(self, origen, etiqueta, tipo, paginas_doc, o, nota, extra):
        token = secrets.token_hex(4)
        p = {**_origen(origen), "etiqueta": etiqueta, "tipo": tipo, "paginas_doc": paginas_doc, "op": o.a_dict(),
             "nota": nota, "creado": self.reloj(), **extra}
        p["msg_tarjeta"] = self._enviar(origen, self._texto_tarjeta(p), self._botones_tarjeta(token, p))
        self.estado.d["espera"][token] = p
        self.estado.guardar()
        log.info("Tarjeta para un %s de %s página(s).", tipo.upper(), paginas_doc)
        return token

    def _redibujar(self, token, p):
        """Cambia la tarjeta en su lugar (sin mandar otra si falla: el botón sigue ahí)."""
        numero = p.get("msg_tarjeta") or p.get("msg_pregunta")
        if not numero or p.get("chat") is None:
            return
        try:
            self.ha.editar(p["chat"], numero, self._texto_tarjeta(p), self._botones_tarjeta(token, p))
        except ErrorHa as e:
            if "not modified" in str(e).lower():    # Telegram no acepta dibujarla igual que ya está
                return
            log.warning("No pude cambiar la tarjeta: %s", e)

    def _boton_tarjeta(self, arg, cb):
        token, _, accion = arg.partition(" ")
        p = self.estado.d["espera"].get(token)
        if p is None:
            self._contestar_boton(cb, "Eso ya no está pendiente.")
            return
        if accion == "ok":
            self._contestar_boton(cb, "Va.")
            self._imprimir_tarjeta(token)
            return
        if accion == "no":
            self._contestar_boton(cb, "No se imprime.")
            self._descartar_tarjeta(token, f"🚫 No imprimí {p['etiqueta']}.")
            return
        o, es_imagen = self._op_de(p), p.get("tipo", "pdf") != "pdf"
        if accion == "paginas":
            p["escribiendo"] = self.reloj()
            self.estado.guardar()
            self._redibujar(token, p)
            self._contestar_boton(cb, "Escríbeme las páginas, por ejemplo 1-3,5")
            return
        if accion == "orientacion":
            nuevo = con_orientacion(o, SIGUIENTE_ORIENTACION[o.orientacion])
            p["op"] = nuevo.a_dict()
            self.estado.guardar()
            self._redibujar(token, p)
            aviso = f"Orientación {ORIENTACION_DICHA[nuevo.orientacion]}"
            if nuevo.caras != o.caras and nuevo.caras == "corta":
                aviso += "; a doble cara, vuelta por el lado corto"
            self._contestar_boton(cb, aviso)
            return
        doble = "corta" if o.orientacion == "horizontal" else "larga"
        cambios = {"color": {"color": "color"}, "bn": {"color": "bn"}, "una": {"caras": "una"},
                   "doble": {"caras": doble if o.caras == "una" else o.caras},
                   "menos": {"copias": max(1, o.copias - 1)}, "mas": {"copias": min(MAX_COPIAS, o.copias + 1)},
                   "carta": {"papel": "carta"}, "oficio": {"papel": "oficio"}, "a4": {"papel": "a4"},
                   "calidad": {"calidad_alta": not o.calidad_alta}, "copias": {}}
        if accion not in cambios or (es_imagen and accion in ("una", "doble")):
            self._contestar_boton(cb, "No conozco ese botón.")
            return
        nuevo = replace(o, **cambios[accion])
        avisos = {"color": "A color", "bn": "Blanco y negro", "una": "Una cara",
                  "doble": "Doble cara (vuelta por el lado corto)" if nuevo.caras == "corta" else "Doble cara",
                  "carta": "Papel carta", "oficio": "Papel oficio: ponlo en la bandeja",
                  "a4": "Papel A4: ponlo en la bandeja",
                  "calidad": "Calidad alta" if nuevo.calidad_alta else "Calidad normal"}
        aviso = avisos.get(accion) or f"{nuevo.copias} copia{'s' if nuevo.copias != 1 else ''}"
        if nuevo != o:
            p["op"] = nuevo.a_dict()
            self.estado.guardar()
            self._redibujar(token, p)
        self._contestar_boton(cb, aviso)

    def procesar_texto(self, d):
        """Las páginas escritas después de apretar «Páginas» en una tarjeta."""
        try:
            usuario = int(d.get("user_id"))
        except (TypeError, ValueError):
            return
        lugar = self.cfg.lugar_de(d.get("chat_id"), d.get("message_thread_id"))
        if lugar is None or usuario not in self.cfg.usuarios:
            return
        ahora = self.reloj()
        esperando = [(p["escribiendo"], token, p) for token, p in self.estado.d["espera"].items()
                     if p.get("escribiendo") and p.get("chat") == lugar.chat and int(p.get("tema") or 0) == lugar.tema]
        if not esperando:
            return
        cuando, token, p = max(esperando, key=lambda x: x[0])
        if ahora - cuando > SEG_ESCRIBIR:
            p.pop("escribiendo", None)
            self.estado.guardar()
            self._redibujar(token, p)
            return
        texto = str(d.get("text") or "").strip()
        o = self._op_de(p)
        try:
            if re.fullmatch(r"(?i)\s*(todas|todo|all)\s*", texto):
                rango = ""
            else:
                rango = rango_escrito(texto)
                paginas_elegidas(rango, int(p.get("paginas_doc") or 1))
        except ErrorOpciones as e:
            self._enviar({**_origen(p), "msg": d.get("id")}, f"{str(e)[:1].upper()}{str(e)[1:]}. Escríbelas como "
                                                             "1-3,5, o «todas».")
            return
        p["op"] = replace(o, paginas=rango).a_dict()
        p.pop("escribiendo", None)
        self.estado.guardar()
        self._redibujar(token, p)
        if d.get("id"):
            try:
                self.ha.borrar(p["chat"], d["id"])      # el chat queda solo con la tarjeta
            except ErrorHa:
                pass

    def _descartar_tarjeta(self, token, texto):
        p = self.estado.d["espera"].pop(token, None)
        if p is None:
            return
        if p.get("origen") == "nextcloud" and not self.simular and p.get("nc_nombre"):
            if self._nc_mover_a(EN_ESPERA, p["nc_nombre"], NO_IMPRESOS):
                texto += f" Lo dejé en «{self.cfg.nc_carpeta}/{NO_IMPRESOS}»."
        self._editar(_origen(p), p.get("msg_tarjeta") or p.get("msg_pregunta"), texto)
        self.estado.guardar()

    def _imprimir_tarjeta(self, token):
        p = self.estado.d["espera"].pop(token, None)
        if p is None:
            return
        self.estado.guardar()
        origen, numero, o = _origen(p), p.get("msg_tarjeta") or p.get("msg_pregunta"), self._op_de(p)
        if p.get("origen") == "telegram":
            self._de_telegram_imprimir(origen, p["file_id"], p["tipo"], p["etiqueta"], o, numero)
        else:
            self._nc_imprimir_tarjeta(origen, p, o, numero)
        self.estado.guardar()

    def _caducar_tarjetas(self):
        ahora = self.reloj()
        for token, p in list(self.estado.d["espera"].items()):
            if ahora - p.get("creado", ahora) >= HORAS_TARJETA * 3600:
                self._descartar_tarjeta(token, f"⌛ Ya no esperé más: no imprimí {p['etiqueta']}. Si lo quieres, "
                                               "vuelve a mandarlo.")

    # ------------------------------------------------------------------ Telegram
    def procesar(self, tipo, datos):
        if tipo == "archivo":
            self.procesar_archivo(datos)
        elif tipo == "boton":
            self.procesar_boton(datos)
        elif tipo == "texto":
            self.procesar_texto(datos)

    def procesar_archivo(self, d):
        chat, tema, msg = d.get("chat_id"), d.get("message_thread_id"), d.get("id")
        try:
            usuario = int(d.get("user_id"))
        except (TypeError, ValueError):
            usuario = None
        lugar = self.cfg.lugar_de(chat, tema)
        if lugar is None:
            if usuario in self.cfg.usuarios:
                log.info("Llegó un archivo al chat %s%s, que no está en telegram_chats: no lo toco.", chat,
                         f", tema {tema}" if tema else "")
            return
        if usuario not in self.cfg.usuarios:
            log.info("Llegó un archivo de un usuario que no está en telegram_usuarios (%s): no lo imprimo.", usuario)
            return
        if not d.get("file_id") or msg is None:
            return                                   # un contacto, una ubicación…: nada que imprimir
        if self.estado.visto(f"t{lugar.chat}_{msg}"):
            return
        texto = str(d.get("text") or "").strip()      # el comentario vale solo para su archivo
        origen = {"origen": "telegram", "chat": lugar.chat, "tema": lugar.tema, "msg": int(msg)}
        nombre, mime = d.get("file_name") or "", d.get("file_mime_type") or ""
        etiqueta = f"«{archivos.nombre_visible(nombre)}»" if nombre else (
            "la foto" if mime.startswith("image/") else "el archivo")
        declarado = archivos.tipo_declarado(nombre, mime)
        if declarado is None:
            self._enviar(origen, f"❌ No imprimí {etiqueta}: {NO_TIPO}.")
            self.estado.guardar()
            return
        tamano = int(d.get("file_size") or 0)
        if tamano > self.cfg.max_mb * 1024 * 1024:
            self._enviar(origen, f"❌ No imprimí {etiqueta}: pesa {tamano / 1048576:.1f} MB y el máximo es "
                                 f"{self.cfg.max_mb} MB.")
            self.estado.guardar()
            return
        ruta = self._bajar_de_telegram(origen, d["file_id"], declarado, etiqueta)
        if ruta is None:
            return
        try:
            tipo, paginas = self._revisar(ruta, declarado)
            o, nota = self._opciones_iniciales(texto, tipo, paginas)
            self._tarjeta_nueva(origen, etiqueta, tipo, paginas, o, nota, {"file_id": d["file_id"]})
        except Rechazo as e:
            log.info("Archivo de Telegram rechazado: %s", e)
            self._enviar(origen, f"❌ No imprimí {etiqueta}: {e}.")
        finally:
            archivos.borrar(ruta)
        self.estado.guardar()

    def _bajar_de_telegram(self, origen, file_id, declarado, etiqueta, numero_msg=None):
        nombre_local = f"tg_{secrets.token_hex(6)}.{declarado}"
        ruta = os.path.join(self.carpeta, nombre_local)    # donde se le pidió a Home Assistant que lo deje
        try:
            self.ha.descargar(file_id, self.carpeta, nombre_local)
            if not os.path.isfile(ruta):
                raise ErrorHa("Home Assistant no dejó el archivo donde se le pidió")
        except ErrorHa as e:
            log.error("No pude bajar el archivo de Telegram: %s", e)
            self._editar(origen, numero_msg, f"❌ No pude bajar {etiqueta} de Telegram; vuelve a mandarlo en un rato.")
            archivos.borrar(ruta)
            return None
        return ruta

    def _de_telegram_imprimir(self, origen, file_id, declarado, etiqueta, o, numero_msg):
        ruta = self._bajar_de_telegram(origen, file_id, declarado, etiqueta, numero_msg)
        if ruta is None:
            return
        try:
            self._mandar(origen, self._preparar(ruta, declarado, o), etiqueta, numero_msg)
        except Rechazo as e:
            log.info("Archivo de Telegram rechazado: %s", e)
            self._editar(origen, numero_msg, f"❌ No imprimí {etiqueta}: {e}.")
        finally:
            archivos.borrar(ruta)

    # ------------------------------------------------------------------ botones
    def procesar_boton(self, d):
        cb = d.get("id")
        try:
            usuario = int(d.get("user_id"))
        except (TypeError, ValueError):
            usuario = None
        orden, _, arg = str(d.get("data") or "").partition(" ")
        arg = arg.strip()
        if usuario not in self.cfg.usuarios:
            log.info("Botón apretado por un usuario que no está en telegram_usuarios (%s).", usuario)
            self._contestar_boton(cb, "Este botón no es para ti.")
            return
        if orden == "/impr_t":
            self._boton_tarjeta(arg, cb)
        elif orden in ("/impr_si", "/impr_no"):      # preguntas de la versión 0.1.0
            self._boton_tarjeta(f"{arg} {'ok' if orden == '/impr_si' else 'no'}", cb)
        elif orden == "/impr_cancelar":
            self._cancelar(arg, cb)
        else:
            self._contestar_boton(cb, "No conozco ese botón.")

    def _cancelar(self, clave, cb):
        t = self.estado.d["trabajos"].get(clave)
        if t is None:
            self._contestar_boton(cb, "Ese trabajo ya terminó.")
            return
        try:
            self.cups.cancelar(t["cups"])
        except ErrorCups as e:
            log.warning("No pude cancelar el trabajo %s: %s", t["cups"], e)
            self._contestar_boton(cb, "No pude cancelarlo; apágalo desde la impresora.")
            return
        t["cancelado_por"] = "tu"
        self.estado.guardar()
        self._contestar_boton(cb, "Cancelando…")

    # ------------------------------------------------------------------ seguir los trabajos
    def hay_trabajos(self):
        return bool(self.estado.d["trabajos"])

    def seguir(self):
        """Pregunta a CUPS por cada trabajo pendiente y avisa cuando termina o se atora."""
        self._caducar_tarjetas()
        trabajos = self.estado.d["trabajos"]
        if not trabajos:
            return
        ahora, cola, cambio = self.reloj(), None, False
        for clave, t in list(trabajos.items()):
            try:
                e = self.cups.estado_trabajo(t["cups"])
                t.pop("fallas_cups", None)
            except ErrorIpp as err:
                t["fallas_cups"] = t.get("fallas_cups", 0) + 1
                if t["fallas_cups"] == 1:
                    log.warning("No pude preguntarle a CUPS por el trabajo %s: %s", t["cups"], err)
                if t["fallas_cups"] < MAX_FALLAS_CUPS:
                    continue
                e = None                               # CUPS lleva minutos sin contestar: se da por perdido
            if e is None:
                self._terminar(clave, t, "perdido")
                cambio = True
                continue
            if e["estado"] == 9:
                duda = self._duda_al_terminar(t, e, ahora)
                if duda:
                    self._terminar(clave, t, "dudoso", {"motivo": duda})
                else:
                    self._terminar(clave, t, "impreso")
            elif e["estado"] == 7:
                self._terminar(clave, t, "cancelado")
            elif e["estado"] == 8:
                self._terminar(clave, t, "fallo", e)
            else:
                if cola is None:
                    try:
                        cola = self.cups.estado_cola()
                    except ErrorIpp:
                        cola = {"razones": []}
                cambio |= self._en_curso(t, e, cola, ahora)
                continue
            cambio = True
        if cambio:
            self.estado.guardar()

    def _duda_al_terminar(self, t, e, ahora):
        """CUPS dio el trabajo por terminado, pero ¿salió? No, si el trabajo trae razones de error, ni si la impresora
        tuvo un problema mientras se mandaba y lo sigue teniendo (el 29 dic de 2026 la Brother estaba trabada con
        «other-error», CUPS se rindió a los 10 min y el trabajo quedó «terminado»). Devuelve el motivo, o ""."""
        errores = [r for r in e.get("razones") or []
                   if str(r).endswith("-error") or r == "job-completed-with-errors"]
        if errores:
            return motivo_final(errores) or "la impresora avisó de un error"
        if t.get("problema_desde") is not None:
            self._directo = (float("-inf"), [])  # preguntarle otra vez, no lo de hace unos segundos
            probs = self._problemas_impresora(ahora)
            if probs:
                return "la impresora " + ", ".join(probs)
        return ""

    def _problemas_impresora(self, ahora):
        """Le pregunta a la impresora misma (cada SEG_DIRECTO s como mucho): CUPS no siempre dice que está
        apagada; solo repite que «puede no existir»."""
        cuando, probs = self._directo
        if ahora - cuando < SEG_DIRECTO:
            return probs
        try:
            probs = problemas(self.cups.preguntar_impresora()["razones"])
        except ErrorIpp:
            probs = problemas(["offline-report"])
        self._directo = (ahora, probs)
        return probs

    def _en_curso(self, t, e, cola, ahora):
        probs = problemas(list(cola.get("razones") or []) + list(e.get("razones") or []))
        if ahora - t["inicio"] >= SEG_PROBLEMA:
            probs += [p for p in self._problemas_impresora(ahora) if p not in probs]
        cambio = False
        if probs:
            if "problema_desde" not in t:
                t["problema_desde"] = ahora
                cambio = True
        elif t.pop("problema_desde", None) is not None:
            cambio = True
        limite = self.cfg.espera_max_min * 60
        if probs and not t.get("avisado") and ahora - t["problema_desde"] >= SEG_PROBLEMA:
            texto = (f"⏳ {t['etiqueta']} está esperando: la impresora {', '.join(probs)}. Si en "
                     f"{self.cfg.espera_max_min} min no sale, lo cancelo.")
            t["msg_estado"] = self._reemplazar(t, t.get("msg_estado"), texto,
                                               [("❌ Cancelar", f"/impr_cancelar {self._clave_de(t)}")])
            t["avisado"] = True
            cambio = True
            log.info("Trabajo %s detenido: %s.", t["cups"], ", ".join(probs))
            self._avisar_directo(t, "esperando", ", ".join(probs))
        transcurrido = ahora - t["inicio"]
        atorado = probs or e["estado"] != 5
        if not t.get("cancelado_por") and ((atorado and transcurrido > limite) or transcurrido > 3 * limite):
            try:
                self.cups.cancelar(t["cups"])
                t["cancelado_por"] = "tiempo"
                cambio = True
                log.info("Trabajo %s cancelado: pasaron %s min sin que saliera.", t["cups"], int(transcurrido // 60))
            except ErrorCups as err:
                log.warning("No pude cancelar el trabajo %s: %s", t["cups"], err)
        return cambio

    def _clave_de(self, t):
        for clave, otro in self.estado.d["trabajos"].items():
            if otro is t:
                return clave
        return ""

    def _terminar(self, clave, t, como, e=None):
        etiqueta, res, numero = t["etiqueta"], t["resumen"], t.get("msg_estado")
        nc = t.get("nc")
        if como == "impreso":
            texto = f"✅ Impreso {etiqueta} — {res}"
            if t.get("avisado"):
                self._reemplazar(t, numero, texto)
            else:
                self._editar(t, numero, texto)
            log.info("Trabajo %s impreso.", t["cups"])
            self._avisar_directo(t, "impreso", res)
        elif como == "perdido":
            texto = (f"⚠️ No sé si se imprimió completo {etiqueta}: perdí la cuenta del trabajo (se reinició el "
                     "add-on o su CUPS dejó de contestar). Revisa la impresora; si falta, vuelve a mandarlo.")
            self._reemplazar(t, numero, texto)
            log.info("Trabajo %s: se perdió su seguimiento (reinicio).", t.get("cups"))
            self._avisar_directo(t, "perdido")
        elif como == "dudoso":
            motivo = (e or {}).get("motivo") or "la impresora no lo confirmó"
            texto = (f"⚠️ No sé si salió {etiqueta}: cuando terminó el envío, {motivo}. Revisa la impresora; "
                     "si no salió, vuelve a mandarlo.")
            if nc and not self.simular:
                carpeta, _, nombre = nc.partition("/")
                if self._nc_mover_a(carpeta, nombre, NO_IMPRESOS):
                    texto += f" Lo dejé en «{self.cfg.nc_carpeta}/{NO_IMPRESOS}»."
            self._reemplazar(t, numero, texto)
            log.info("Trabajo %s terminado, pero sin confirmar que salió (%s).", t["cups"], motivo)
            self._avisar_directo(t, "fallo", f"no sé si salió: {motivo}")
        else:
            if como == "cancelado" and t.get("cancelado_por") == "tu":
                texto, nuevo = f"🚫 Cancelado {etiqueta}.", False
                directo = ("cancelado", "lo cancelaste")
            elif como == "cancelado" and t.get("cancelado_por") == "tiempo":
                texto, nuevo = (f"❌ No se imprimió {etiqueta}: la impresora no lo sacó en "
                                f"{self.cfg.espera_max_min} min y lo cancelé."), True
                directo = ("fallo", f"no salió en {self.cfg.espera_max_min} min y se canceló")
            elif como == "cancelado":
                texto, nuevo = f"🚫 Se canceló {etiqueta} (desde la impresora).", True
                directo = ("cancelado", "desde la impresora")
            else:
                motivo = motivo_final((e or {}).get("razones")) or "la impresora o la conversión fallaron"
                texto, nuevo = f"❌ No se imprimió {etiqueta}: {motivo}.", True
                directo = ("fallo", motivo)
            if nc and not self.simular:
                carpeta, _, nombre = nc.partition("/")
                if self._nc_mover_a(carpeta, nombre, NO_IMPRESOS):
                    texto += f" Lo dejé en «{self.cfg.nc_carpeta}/{NO_IMPRESOS}»."
            if nuevo:
                self._reemplazar(t, numero, texto)
            else:
                self._editar(t, numero, texto)
            log.info("Trabajo %s terminó sin imprimirse (%s).", t["cups"], t.get("cancelado_por") or como)
            self._avisar_directo(t, *directo)
        self.estado.d["trabajos"].pop(clave, None)

    # ------------------------------------------------------------------ arranque y prueba
    def arrancar(self):
        os.makedirs(self.carpeta, exist_ok=True)
        for nombre in os.listdir(self.carpeta):      # restos de un arranque anterior
            if nombre.startswith(("tg_", "nc_", "cv_")):
                archivos.borrar(os.path.join(self.carpeta, nombre))
        for clave, t in list(self.estado.d["trabajos"].items()):
            self._terminar(clave, t, "perdido")      # CUPS empieza de cero: esos números ya no son suyos
        self.estado.guardar()
        if self.cups.asegurar_cola():
            log.info("La cola de impresión está lista.")

    def probar(self):
        """Revisa impresora, CUPS, Nextcloud y Telegram sin imprimir nada; manda el resultado al chat de avisos."""
        lineas = ["🔔 Impresión: prueba (no imprime nada)."]
        try:
            imp = self.cups.preguntar_impresora()
            probs = problemas(imp["razones"])
            lineas.append(f"Impresora: {imp['modelo'] or 'responde'}, "
                          + (", ".join(probs) if probs else "lista") + ".")
        except ErrorIpp as e:
            log.warning("La impresora no contestó: %s", e)
            lineas.append("Impresora: no responde (¿está apagada o sin red?).")
        lineas.append("Cola de impresión: lista." if self.cups.asegurar_cola()
                      else "Cola de impresión: no la pude armar (la impresora tiene que estar prendida la primera vez).")
        if self.nc:
            try:
                ok = self.nc.existe(self.cfg.nc_carpeta)
                lineas.append(f"Nextcloud: veo la carpeta «{self.cfg.nc_carpeta}»." if ok else
                              f"Nextcloud: no encuentro la carpeta «{self.cfg.nc_carpeta}» (¿ya se la compartiste?).")
            except AccesoNegado:
                lineas.append("Nextcloud: rechazó el usuario o la contraseña.")
            except Exception as e:  # noqa: BLE001
                log.warning("Nextcloud no contestó: %s", e)
                lineas.append("Nextcloud: no responde.")
        else:
            lineas.append("Nextcloud: sin configurar.")
        if self.cfg.lugares:
            lineas.append("Para imprimir, manda aquí un PDF, JPG o PNG.")
        texto = "\n".join(lineas)
        log.info("Prueba: %s", " · ".join(lineas[1:]))
        self._enviar(self._origen_nc(), texto, contestar=False)
        return texto

    # ------------------------------------------------------------------ Nextcloud
    def _nc_ruta(self, sub=""):
        return f"{self.cfg.nc_carpeta}/{sub}".rstrip("/")

    def _nc_mover(self, origen_sub, nombre, destino_sub, nombre_destino=None):
        """Mueve dentro de «Imprimir» (crea la subcarpeta si falta). Si ya hay uno con ese nombre, le pone
        « (2)», « (3)»… Devuelve el nombre con el que quedó."""
        destino = self._nc_ruta(destino_sub)
        self.nc.asegurar_carpeta(destino, self.cfg.nc_carpeta)
        base, ext = os.path.splitext(nombre_destino or nombre)
        for i in range(1, 50):
            candidato = f"{base}{f' ({i})' if i > 1 else ''}{ext}"
            try:
                self.nc.mover(self._nc_ruta(origen_sub), nombre, destino, candidato)
                return candidato
            except YaExiste:
                continue
        raise RuntimeError("demasiados archivos con el mismo nombre en el destino")

    def _nc_mover_a(self, origen_sub, nombre, destino_sub):
        try:
            self._nc_mover(origen_sub, nombre, destino_sub)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("No pude mover un archivo dentro de la carpeta de Nextcloud: %s", e)
            return False

    def revisar_nextcloud(self):
        if not self.nc:
            return
        base = self.cfg.nc_carpeta
        try:
            lista = self.nc.listar(base)
        except AccesoNegado as e:
            log.error("%s", e)
            self._aviso_diario("nc_clave", "⚠️ Impresión: Nextcloud rechazó el usuario o la contraseña del "
                                           "add-on; revisa nc_usuario y nc_clave.")
            return
        except Exception as e:  # noqa: BLE001
            log.warning("Nextcloud no contestó: %s", e)
            return
        if lista is None:
            log.warning("No encuentro la carpeta de Nextcloud (no la creo).")
            self._aviso_diario("nc_falta", f"⚠️ Impresión: no encuentro la carpeta «{base}» en Nextcloud (¿se dejó "
                                           "de compartir con el usuario del add-on?). No la creo; cuando vuelva, "
                                           "sigo.")
            return
        ahora = self.reloj()
        for nombre, info in sorted(lista.items(), key=lambda x: x[1].get("modificado") or 0):
            if nombre.startswith(".") or nombre.lower().endswith((".part", ".tmp", "~")):
                continue
            if ahora - (info.get("modificado") or 0) < SEG_SUBIENDO:
                continue
            if self.simular:
                if self.estado.d["simulados"].get(nombre) == info.get("etag"):
                    continue
                self.estado.d["simulados"][nombre] = info.get("etag")
            try:
                self._de_nextcloud(nombre, info)
            except FaltaCarpeta as e:
                log.warning("%s", e)
            except Exception as e:  # noqa: BLE001
                log.error("Falló un archivo de Nextcloud (lo reintento): %s", e)
            self.estado.guardar()

    def _de_nextcloud(self, nombre, info):
        """Lo revisa y manda su tarjeta; mientras, el archivo espera en «En espera» (así no se vuelve a anunciar).
        Sin chat de Telegram, o con «directo» entre los corchetes, no hay tarjeta: se imprime enseguida, con lo de
        siempre y lo de los corchetes. Lo «directo» no manda mensajes: cómo va sale en eventos (_avisar_directo)."""
        texto = archivos.opciones_del_nombre(nombre)
        directo = archivos.pide_directo(texto)
        if directo:
            origen = {"origen": "directo", "chat": None, "tema": 0, "msg": None, "aviso": archivos.id_aviso(nombre)}
        else:
            origen = self._origen_nc()
        etiqueta = f"«{archivos.nombre_visible(nombre)}» (de Nextcloud)"
        declarado = archivos.tipo_declarado(nombre)
        problema = None
        if declarado is None:
            problema = NO_TIPO
        elif (info.get("tamano") or 0) > self.cfg.max_mb * 1024 * 1024:
            problema = f"pesa {info['tamano'] / 1048576:.1f} MB y el máximo es {self.cfg.max_mb} MB"
        if problema:
            self._nc_rechazar("", nombre, origen, etiqueta, problema)
            return
        ruta = self._nc_bajar("", nombre, declarado)
        try:
            try:
                tipo, paginas = self._revisar(ruta, declarado)
            except Rechazo as e:
                self._nc_rechazar("", nombre, origen, etiqueta, str(e))
                return
            o, nota = self._opciones_iniciales(texto, tipo, paginas)
            if origen.get("chat") is None:
                try:
                    prep = self._preparar(ruta, declarado, o)
                    if directo and prep.total > self.cfg.max_paginas:
                        raise Rechazo(f"son {prep.total} páginas y sin tarjeta imprimo hasta {self.cfg.max_paginas}")
                except Rechazo as e:
                    self._nc_rechazar("", nombre, origen, etiqueta, str(e))
                    return
                if self.simular:
                    self._mandar(origen, prep, etiqueta)
                else:
                    self._nc_imprimir("", nombre, origen, prep, etiqueta)
                return
            en_espera = nombre if self.simular else self._nc_mover("", nombre, EN_ESPERA)
            self._tarjeta_nueva(origen, etiqueta, tipo, paginas, o, nota, {"nc_nombre": en_espera})
        finally:
            archivos.borrar(ruta)

    def _nc_bajar(self, sub, nombre, tipo):
        datos = self.nc.descargar(self._nc_ruta(sub), nombre)
        if len(datos) > self.cfg.max_mb * 1024 * 1024:
            raise RuntimeError("el archivo creció mientras lo bajaba")
        ruta = os.path.join(self.carpeta, f"nc_{secrets.token_hex(6)}.{tipo}")
        with open(ruta, "wb") as f:
            f.write(datos)
        return ruta

    def _nc_rechazar(self, sub, nombre, origen, etiqueta, motivo, numero_msg=None):
        log.info("Archivo de Nextcloud rechazado: %s", motivo)
        texto = f"❌ No imprimí {etiqueta}: {motivo}."
        if not self.simular and self._nc_mover_a(sub, nombre, NO_IMPRESOS):
            texto += f" Lo dejé en «{self.cfg.nc_carpeta}/{NO_IMPRESOS}»."
        self._editar(origen, numero_msg, texto)
        self._avisar_directo(origen, "rechazado", motivo)

    def _nc_imprimir(self, sub, nombre, origen, prep, etiqueta, numero_msg=None):
        """Primero lo mueve a «Impresos» (así nunca se imprime dos veces) y luego lo manda; si la impresora no lo
        acepta, lo pasa a «No impresos»."""
        fecha = datetime.fromtimestamp(self.reloj(), self.cfg.zona).strftime("%Y-%m-%d %H.%M")
        quedo = self._nc_mover(sub, nombre, IMPRESOS, f"{fecha} {nombre}")
        try:
            self._mandar(origen, prep, etiqueta, numero_msg, extra={"nc": f"{IMPRESOS}/{quedo}"})
        except Rechazo as e:
            self._nc_rechazar(IMPRESOS, quedo, origen, etiqueta, str(e), numero_msg)

    def _nc_imprimir_tarjeta(self, origen, p, o, numero):
        nombre, etiqueta = p["nc_nombre"], p["etiqueta"]
        sub = "" if self.simular else EN_ESPERA
        try:
            ruta = self._nc_bajar(sub, nombre, p["tipo"])
        except Exception as e:  # noqa: BLE001
            log.error("No pude bajar de Nextcloud un archivo confirmado: %s", e)
            self._editar(origen, numero, f"❌ No pude bajar {etiqueta} de Nextcloud; sigue en "
                                         f"«{self.cfg.nc_carpeta}/{EN_ESPERA}». Muévelo a «{self.cfg.nc_carpeta}» "
                                         "para intentarlo de nuevo.")
            return
        try:
            try:
                prep = self._preparar(ruta, p["tipo"], o)
            except Rechazo as e:
                self._nc_rechazar(sub, nombre, origen, etiqueta, str(e), numero)
                return
            if self.simular:
                self._mandar(origen, prep, etiqueta, numero)
                return
            self._nc_imprimir(sub, nombre, origen, prep, etiqueta, numero)
        finally:
            archivos.borrar(ruta)
