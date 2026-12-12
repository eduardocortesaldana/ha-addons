"""Lo que hace el add-on con cada archivo, venga de Telegram o de la carpeta «Imprimir» de Nextcloud:
revisarlo, entender las opciones, preguntar si son muchas páginas, mandarlo a la impresora y avisar cómo
terminó. En los registros nunca van nombres de archivo ni el texto de los mensajes: solo números."""
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, replace
from datetime import datetime

from . import archivos
from .archivos import Rechazo
from .cups import ErrorCups, motivo_final, problemas
from .ha import ErrorHa
from .ipp import ErrorIpp
from .nextcloud import AccesoNegado, FaltaCarpeta, YaExiste
from .opciones import ErrorOpciones, interpretar, paginas_elegidas, resumen

log = logging.getLogger("impresion")

CARPETA_TRABAJO = "/media/impresion/entrada"
IMPRESOS, NO_IMPRESOS, EN_ESPERA = "Impresos", "No impresos", "En espera"
HORAS_PREGUNTA = 24           # una pregunta («¿lo imprimo?») sin contestar caduca
SEG_DIRECTO = 15              # cada cuánto se le pregunta a la impresora misma mientras un trabajo no sale
SEG_PROBLEMA = 20             # un problema de la impresora tiene que durar esto para avisarlo
SEG_SUBIENDO = 15             # en Nextcloud, un archivo más reciente que esto puede estar subiéndose
MAX_FALLAS_CUPS = 100         # preguntas seguidas sin respuesta de CUPS (unos 5 min) antes de dar un trabajo por perdido
NO_TIPO = ("solo imprimo PDF, JPG y PNG (un Word o un Excel, guárdalo como PDF; una foto de iPhone, "
           "mándala como foto)")


@dataclass
class Preparado:
    ruta: str
    tipo: str             # pdf, jpg o png (por su contenido)
    paginas_doc: int
    opciones: object      # Opciones
    por_copia: int        # páginas que salen de una copia

    @property
    def es_imagen(self):
        return self.tipo != "pdf"

    @property
    def total(self):
        return self.por_copia * self.opciones.copias

    def resumen(self, base):
        return resumen(self.opciones, self.por_copia, self.paginas_doc, self.es_imagen, base)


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

    # ------------------------------------------------------------------ mensajes
    def _enviar(self, origen, texto, botones=None, sonido=False, contestar=True):
        chat = origen.get("chat")
        if chat is None:
            log.info("[sin chat de avisos] %s", texto.split(" ", 1)[0])
            return None
        try:
            return self.ha.enviar(chat, texto, tema=origen.get("tema") or None,
                                  responder_a=origen.get("msg") if contestar else None,
                                  botones=botones, sonido=sonido)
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
        """Borra el mensaje `numero` y manda `texto` como uno nuevo, con sonido (para lo que hay que ver)."""
        if numero and origen.get("chat") is not None:
            try:
                self.ha.borrar(origen["chat"], numero)
            except ErrorHa as e:
                log.warning("No pude borrar un mensaje de Telegram: %s", e)
        return self._enviar(origen, texto, botones, sonido=True)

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

    def _aviso_diario(self, clave, texto):
        hoy = datetime.fromtimestamp(self.reloj(), self.cfg.zona).date().isoformat()
        meta = self.estado.d["meta"]
        if meta.get(f"aviso_{clave}") == hoy:
            return
        meta[f"aviso_{clave}"] = hoy
        self._enviar(self._origen_nc(), texto, sonido=True, contestar=False)
        self.estado.guardar()

    # ------------------------------------------------------------------ revisar y mandar
    def _preparar(self, ruta, declarado, texto):
        tipo, paginas = archivos.revisar(ruta, declarado, **({"correr": self.correr} if self.correr else {}))
        try:
            o = interpretar(texto, self.cfg.base)
            if tipo != "pdf" and o.paginas:
                o = replace(o, paginas="")      # una foto no tiene páginas que escoger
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
            **{k: origen.get(k) for k in ("origen", "chat", "tema", "msg")},
            "cups": numero, "etiqueta": etiqueta, "resumen": res, "paginas": prep.total,
            "msg_estado": numero_msg, "inicio": self.reloj(), **(extra or {})}
        self.estado.guardar()
        log.info("Trabajo %s en la impresora (%s, %s página(s) en total).", numero, prep.tipo.upper(), prep.total)
        return clave

    def _convertir(self, prep):
        """(archivo, opciones de lp) listos para CUPS. Las fotos pasan a una hoja PDF; en blanco y negro, el PDF se
        pasa a gris aquí (con solo las páginas pedidas), para que a la impresora le llegue gris de verdad."""
        o = prep.opciones
        opciones = o.para_cups(prep.es_imagen)
        if not prep.es_imagen and o.color != "bn":
            return prep.ruta, opciones
        destino = os.path.join(self.carpeta, f"cv_{secrets.token_hex(6)}.pdf")
        try:
            if prep.es_imagen:
                archivos.imagen_a_pdf(prep.ruta, destino, gris=o.color == "bn")
            else:
                archivos.pdf_a_gris(prep.ruta, destino, o.paginas, **({"correr": self.correr} if self.correr else {}))
                opciones.pop("page-ranges", None)       # ya solo trae esas páginas
        except Rechazo:
            archivos.borrar(destino)
            raise
        return destino, opciones

    def _preguntar(self, origen, prep, etiqueta, extra, numero_msg=None):
        token = secrets.token_hex(4)
        res = prep.resumen(self.cfg.base)
        o = prep.opciones
        cuantas = (f"{prep.por_copia} páginas × {o.copias} copias = {prep.total} páginas" if o.copias > 1
                   else f"{prep.total} páginas")
        texto = (("🧪 Simulación: " if self.simular else "") +
                 f"📄 {etiqueta} son {cuantas}. ¿Lo imprimo? — {res}")
        botones = [(f"🖨️ Sí, {prep.total} págs", f"/impr_si {token}"), ("No", f"/impr_no {token}")]
        numero = self._editar(origen, numero_msg, texto, botones) if numero_msg else self._enviar(origen, texto,
                                                                                                    botones)
        self.estado.d["espera"][token] = {**{k: origen.get(k) for k in ("origen", "chat", "tema", "msg")},
                                          "etiqueta": etiqueta, "msg_pregunta": numero, "creado": self.reloj(),
                                          **extra}
        self.estado.guardar()
        log.info("Pregunta antes de imprimir: %s páginas en total (el límite es %s).", prep.total,
                 self.cfg.max_paginas)

    # ------------------------------------------------------------------ Telegram
    def procesar(self, tipo, datos):
        if tipo == "archivo":
            self.procesar_archivo(datos)
        elif tipo == "boton":
            self.procesar_boton(datos)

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
        self._de_telegram(origen, d["file_id"], declarado, etiqueta, texto)
        self.estado.guardar()

    def _de_telegram(self, origen, file_id, declarado, etiqueta, texto, confirmado=False, numero_msg=None):
        nombre_local = f"tg_{secrets.token_hex(6)}.{declarado}"
        ruta = os.path.join(self.carpeta, nombre_local)    # donde se le pidió a Home Assistant que lo deje
        try:
            self.ha.descargar(file_id, self.carpeta, nombre_local)
            if not os.path.isfile(ruta):
                raise ErrorHa("Home Assistant no dejó el archivo donde se le pidió")
        except ErrorHa as e:
            log.error("No pude bajar el archivo de Telegram: %s", e)
            self._editar(origen, numero_msg, f"❌ No pude bajar {etiqueta} de Telegram; vuelve a mandarlo en un rato.")
            return
        try:
            prep = self._preparar(ruta, declarado, texto)
            if not confirmado and prep.total > self.cfg.max_paginas:
                self._preguntar(origen, prep, etiqueta, {"file_id": file_id, "tipo": declarado, "texto": texto},
                                numero_msg)
                return
            self._mandar(origen, prep, etiqueta, numero_msg)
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
        if orden == "/impr_si":
            self._si(arg, cb)
        elif orden == "/impr_no":
            self._no(arg, cb)
        elif orden == "/impr_cancelar":
            self._cancelar(arg, cb)
        else:
            self._contestar_boton(cb, "No conozco ese botón.")

    def _si(self, token, cb):
        p = self.estado.d["espera"].pop(token, None)
        if p is None:
            self._contestar_boton(cb, "Eso ya no está pendiente.")
            return
        self.estado.guardar()
        self._contestar_boton(cb, "Va.")
        origen = {k: p.get(k) for k in ("origen", "chat", "tema", "msg")}
        if p.get("origen") == "telegram":
            self._de_telegram(origen, p["file_id"], p["tipo"], p["etiqueta"], p.get("texto") or "",
                              confirmado=True, numero_msg=p.get("msg_pregunta"))
        else:
            self._nc_confirmado(origen, p)
        self.estado.guardar()

    def _no(self, token, cb):
        p = self.estado.d["espera"].pop(token, None)
        if p is None:
            self._contestar_boton(cb, "Eso ya no está pendiente.")
            return
        self._contestar_boton(cb, "No se imprime.")
        origen = {k: p.get(k) for k in ("origen", "chat", "tema", "msg")}
        texto = f"🚫 No imprimí {p['etiqueta']}."
        if p.get("origen") == "nextcloud" and not self.simular:
            if self._nc_mover_a(EN_ESPERA, p["nc_nombre"], NO_IMPRESOS):
                texto += f" Lo dejé en «{self.cfg.nc_carpeta}/{NO_IMPRESOS}»."
        self._editar(origen, p.get("msg_pregunta"), texto)
        self.estado.guardar()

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
        self._caducar_preguntas()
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
        elif como == "perdido":
            texto = (f"⚠️ No sé si se imprimió completo {etiqueta}: perdí la cuenta del trabajo (se reinició el "
                     "add-on o su CUPS dejó de contestar). Revisa la impresora; si falta, vuelve a mandarlo.")
            self._reemplazar(t, numero, texto)
            log.info("Trabajo %s: se perdió su seguimiento (reinicio).", t.get("cups"))
        else:
            if como == "cancelado" and t.get("cancelado_por") == "tu":
                texto, sonido = f"🚫 Cancelado {etiqueta}.", False
            elif como == "cancelado" and t.get("cancelado_por") == "tiempo":
                texto, sonido = (f"❌ No se imprimió {etiqueta}: la impresora no lo sacó en "
                                 f"{self.cfg.espera_max_min} min y lo cancelé."), True
            elif como == "cancelado":
                texto, sonido = f"🚫 Se canceló {etiqueta} (desde la impresora).", True
            else:
                motivo = motivo_final((e or {}).get("razones")) or "la impresora o la conversión fallaron"
                texto, sonido = f"❌ No se imprimió {etiqueta}: {motivo}.", True
            if nc and not self.simular:
                carpeta, _, nombre = nc.partition("/")
                if self._nc_mover_a(carpeta, nombre, NO_IMPRESOS):
                    texto += f" Lo dejé en «{self.cfg.nc_carpeta}/{NO_IMPRESOS}»."
            if sonido:
                self._reemplazar(t, numero, texto)
            else:
                self._editar(t, numero, texto)
            log.info("Trabajo %s terminó sin imprimirse (%s).", t["cups"], t.get("cancelado_por") or como)
        self.estado.d["trabajos"].pop(clave, None)

    def _caducar_preguntas(self):
        ahora = self.reloj()
        for token, p in list(self.estado.d["espera"].items()):
            if ahora - p.get("creado", ahora) < HORAS_PREGUNTA * 3600:
                continue
            self.estado.d["espera"].pop(token)
            texto = f"⌛ Ya no esperé más: no imprimí {p['etiqueta']}. Si lo quieres, vuelve a mandarlo."
            if p.get("origen") == "nextcloud" and not self.simular:
                if self._nc_mover_a(EN_ESPERA, p["nc_nombre"], NO_IMPRESOS):
                    texto = (f"⌛ Ya no esperé más: no imprimí {p['etiqueta']}; está en "
                             f"«{self.cfg.nc_carpeta}/{NO_IMPRESOS}».")
            self._editar({k: p.get(k) for k in ("origen", "chat", "tema", "msg")}, p.get("msg_pregunta"), texto)
            self.estado.guardar()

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
        texto = archivos.opciones_del_nombre(nombre)
        ruta = self._nc_bajar("", nombre, declarado)
        try:
            try:
                prep = self._preparar(ruta, declarado, texto)
            except Rechazo as e:
                self._nc_rechazar("", nombre, origen, etiqueta, str(e))
                return
            if prep.total > self.cfg.max_paginas:
                en_espera = nombre if self.simular else self._nc_mover("", nombre, EN_ESPERA)
                self._preguntar(origen, prep, etiqueta, {"nc_nombre": en_espera, "tipo": declarado, "texto": texto})
                return
            if self.simular:
                self._mandar(origen, prep, etiqueta)
                return
            self._nc_imprimir("", nombre, origen, prep, etiqueta)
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

    def _nc_imprimir(self, sub, nombre, origen, prep, etiqueta, numero_msg=None):
        """Primero lo mueve a «Impresos» (así nunca se imprime dos veces) y luego lo manda; si la impresora no lo
        acepta, lo pasa a «No impresos»."""
        fecha = datetime.fromtimestamp(self.reloj(), self.cfg.zona).strftime("%Y-%m-%d %H.%M")
        quedo = self._nc_mover(sub, nombre, IMPRESOS, f"{fecha} {nombre}")
        try:
            self._mandar(origen, prep, etiqueta, numero_msg, extra={"nc": f"{IMPRESOS}/{quedo}"})
        except Rechazo as e:
            self._nc_rechazar(IMPRESOS, quedo, origen, etiqueta, str(e), numero_msg)

    def _nc_confirmado(self, origen, p):
        nombre, etiqueta, numero = p["nc_nombre"], p["etiqueta"], p.get("msg_pregunta")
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
                prep = self._preparar(ruta, p["tipo"], p.get("texto") or "")
            except Rechazo as e:
                self._nc_rechazar(sub, nombre, origen, etiqueta, str(e), numero)
                return
            if self.simular:
                self._mandar(origen, prep, etiqueta, numero)
                return
            self._nc_imprimir(sub, nombre, origen, prep, etiqueta, numero)
        finally:
            archivos.borrar(ruta)
