"""Una vuelta del servicio: correo -> portal (reintentos) -> carpetas -> recordatorios."""
import hashlib
import logging
import os
import re
import time
from datetime import date, datetime, timedelta

from . import correo, pdf, portal_hey
from .config import etiqueta_mes, mes_anterior

log = logging.getLogger("estados-cuenta")

TIPOS_ARCHIVO = {"PDF": (".pdf", "application/pdf"), "XML": (".xml", "application/xml"),
                 "ZIP": (".zip", "application/zip")}


class Servicio:
    def __init__(self, cfg, estado, nc, avisos, simular=False, ahora=None, edad_min_seg=120, releer=False,
                 bajar_portal=None, diagnosticos=None, fotos=False):
        self.cfg = cfg
        self.estado = estado
        self.nc = nc
        self.avisos = avisos
        self.simular = simular
        self._ahora_fijo = ahora          # solo para pruebas
        self.edad_min_seg = edad_min_seg  # no tocar archivos que se acaban de subir
        self.releer = releer              # una vez: procesar todos los correos de la carpeta, no solo los nuevos
        self.bajar_portal = bajar_portal or portal_hey.bajar   # intercambiable en las pruebas
        self.diagnosticos = diagnosticos or os.environ.get("DIAGNOSTICOS") or None  # carpeta de los diagnósticos
        self.fotos = fotos                # diagnóstico con captura (campos vacíos) además del texto
        self._dichos = set()              # avisos ya mandados en esta vuelta

    def ahora(self):
        return self._ahora_fijo or datetime.now(self.cfg.zona)

    def hoy(self):
        return self.ahora().date()

    # ------------------------------------------------------------------ vuelta completa
    def ciclo(self):
        self._dichos = set()
        self.avisos.reintentar()
        for nombre, paso in (("correo", self.revisar_correo), ("portal", self.revisar_portal_pendientes),
                             ("carpetas", self.revisar_carpetas), ("recordatorios", self.revisar_recordatorios)):
            try:
                paso()
            except Exception as e:  # noqa: BLE001 - un paso que falla no debe frenar a los demás
                log.error("Al revisar %s: %s", nombre, e)
        h = self.hoy()
        self.estado.podar(h.year, h.month)
        if not self.simular:
            self.estado.guardar()

    # ------------------------------------------------------------------ utilidades
    def _por_buzon(self):
        grupos = {}
        for b in self.cfg.bancos:
            if b.correo:
                grupos.setdefault(b.correo.buzon, []).append(b)
        return grupos

    def _presente(self, b, anio, mes):
        for nombre in self.nc.listar(b.carpeta) or {}:
            m = b.patron_listo.match(nombre)
            if m and int(m.group("anio")) == anio and int(m.group("mes")) == mes:
                return True
        return False

    def _avisar_una_vez(self, texto):
        """Manda el aviso, salvo que en esta vuelta ya haya salido uno idéntico: a veces el banco manda
        el mismo correo dos veces (Hey, julio 2022: dos copias con 26 s de diferencia)."""
        if texto in self._dichos:
            log.info("Ese aviso ya salió en esta vuelta (correo repetido); no lo mando otra vez: %s", texto[:90])
            return
        self._dichos.add(texto)
        self.avisos.enviar(texto)

    # ------------------------------------------------------------------ correo
    def revisar_correo(self):
        for buzon_id, bancos in self._por_buzon().items():
            buzon = self.cfg.buzones[buzon_id]
            with correo.Lector(buzon) as lec:
                st = self.estado.d["buzones"].get(buzon_id)
                # Se guarda también la carpeta: Titan pone el mismo UIDVALIDITY en todas sus carpetas,
                # así que un cambio de carpeta no se notaría solo por el número.
                nuevo = (not st or st.get("uidvalidity") != lec.uidvalidity
                         or st.get("carpeta", "INBOX") != buzon.carpeta)
                if self.releer:
                    st = {"uidvalidity": lec.uidvalidity, "ultimo_uid": 0, "carpeta": buzon.carpeta}
                    self.estado.d["buzones"][buzon_id] = st
                    log.info('Buzón "%s" (%s): releyendo todos los correos de la carpeta "%s" (lo que ya '
                             'está en Nextcloud no se repite).', buzon_id, buzon.usuario, buzon.carpeta)
                elif nuevo:
                    # Primera vez, cambio de carpeta o el servidor renumeró: no avisar de correos viejos
                    self.estado.d["buzones"][buzon_id] = {"uidvalidity": lec.uidvalidity,
                                                          "ultimo_uid": lec.ultimo_uid(),
                                                          "carpeta": buzon.carpeta}
                    log.info('Buzón "%s" (%s, carpeta "%s") listo: aviso de los correos que lleguen desde ahora.',
                             buzon_id, buzon.usuario, buzon.carpeta)
                    continue
                tope = lec.ultimo_uid()
                uids = sorted({u for b in bancos for u in lec.buscar(correo.termino_busqueda(b.correo.remitente),
                                                                     desde_uid=st["ultimo_uid"] + 1)})
                for uid in uids:
                    msg = lec.traer(uid)
                    if msg is not None:
                        for b in bancos:
                            self._procesar_correo(b, msg, buzon_id, uid)
                    st["ultimo_uid"] = max(st["ultimo_uid"], uid)  # avanzar correo por correo
                st["ultimo_uid"] = max(st["ultimo_uid"], tope)
        self.releer = False

    def _decidir(self, b, msg):
        """Qué hacer con un correo, sin efectos. Devuelve (tipo, periodo, pdf_a_guardar, nota):
        tipo 'guardar' (trae el estado y se guarda), 'descargar' (trae una liga al portal del banco),
        'avisar' (salió el estado; descárgalo), 'raro' (trae un PDF que parece estado pero no lo
        reconocí) o None (no es de esto)."""
        if not correo.remitente_coincide(b.correo.remitente, msg):
            return None, None, None, ""
        adjuntos = correo.pdfs(msg)
        # 1) Por el contenido del PDF: no depende del asunto ni del texto del correo
        if adjuntos and b.pdf_periodo:
            for _, crudo in adjuntos:
                abierto = pdf.abrir(crudo, b.pdf_clave)
                per = pdf.periodo(b, pdf.a_texto(abierto)) if abierto else None
                if per:
                    if b.correo.guardar_adjunto:
                        return "guardar", per, abierto, ""
                    return "avisar", per, None, ""
        # 2) Por asunto y texto del correo (por si el PDF no se pudo abrir o no viene)
        per = correo.coincide(b, msg, self.cfg.zona)
        if per:
            if b.portal:
                return "descargar", per, None, ""     # el estado se baja del portal con la liga del correo
            if adjuntos and b.correo.guardar_adjunto and not b.pdf_periodo:
                return "guardar", per, adjuntos[0][1], ""  # banco sin regla de PDF: se guarda tal cual
            nota = ""
            if adjuntos and b.pdf_periodo:
                nota = (" No pude abrir el PDF del correo con la contraseña de .env." if b.pdf_clave else
                        f" El PDF del correo trae contraseña; si la pones en .env ({b.pdf_clave_env or 'clave_env'}), "
                        "lo guardo solo.")
            return "avisar", per, None, nota
        # 3) Trae PDF y habla de estado de cuenta, pero nada coincidió: quizá el banco cambió el formato
        if adjuntos and "estado de cuenta" in f"{correo.asunto(msg)} {correo.texto(msg)}".lower():
            return "raro", None, None, ""
        return None, None, None, ""

    def _procesar_correo(self, b, msg, buzon_id=None, uid=None):
        tipo, per, datos, nota = self._decidir(b, msg)
        if tipo in ("guardar", "avisar"):
            self._estado_recibido(b, *per, datos=datos, nota=nota)
        elif tipo == "descargar":
            self._bajar_del_portal(b, per, msg, buzon_id, uid)
        elif tipo == "raro":
            self._avisar_una_vez(f"⚠️ {b.nombre}: llegó un correo con un PDF que no reconocí "
                                 f"(«{correo.asunto(msg)[:60]}»). Si es tu estado de cuenta, súbelo a Nextcloud; "
                                 "puede que el banco haya cambiado el formato o la contraseña.")

    # ------------------------------------------------------------------ portal (Hey)
    @staticmethod
    def _es_de_esta_cuenta(b, msg):
        """False si el correo es de otra cuenta del mismo banco (no trae el titular de esta ficha)."""
        return not b.correo.titular or correo.titular_en(msg, b.correo.titular)

    def _revisar_correo_portal(self, b, msg):
        """(liga, motivo): la liga al portal si el correo pasa los filtros de seguridad; si no, por qué no."""
        r = b.correo
        if r.autenticado and not correo.verificado_por(msg, r.autenticado):
            return None, f"Gmail no lo verificó como del banco ({correo.verificacion_vista(msg)})"
        liga, otros = correo.liga_al_portal(msg, b.portal.host)
        if not liga:
            return None, f"no trae liga a {b.portal.host}" + (f" (trae a: {', '.join(otros[:4])})" if otros else "")
        return liga, None

    @staticmethod
    def _breve(error):
        """La causa de un fallo del portal, corta y sin datos, para el aviso."""
        e = str(error)
        if re.search(r"\b50[0-9]\b", e):
            return "el servidor del banco no respondió a tiempo (error 504)"
        if "no apareció el formulario" in e:
            return "la página no mostró el formulario"
        if "no encontré el botón" in e:
            return "no encontré el botón de descarga"
        if "no es el PDF" in e:
            return "el banco devolvió algo que no es el PDF"
        return portal_hey.discreto(e, 140)

    def _bajar_del_portal(self, b, per, msg, buzon_id=None, uid=None, forzar=False, carpeta=None):
        """Baja del portal el estado que anuncia el correo y lo guarda en Nextcloud. True si quedó guardado."""
        anio, mes = per
        clave = f"{b.id}|{anio:04d}-{mes:02d}"
        etiqueta = etiqueta_mes(anio, mes)
        carpeta = carpeta or b.carpeta
        if not self._es_de_esta_cuenta(b, msg):
            log.info("%s: el correo del estado de %s es de otra cuenta (no trae el titular); lo ignoro.",
                     b.nombre, etiqueta)
            return False
        if not forzar and self._presente(b, anio, mes):
            log.info("%s: llegó el correo del estado de %s, pero ya está en Nextcloud.", b.nombre, etiqueta)
            self.estado.d["portal_pendientes"].pop(clave, None)
            return True
        liga, motivo = self._revisar_correo_portal(b, msg)
        if motivo:
            self._avisar_una_vez(f"⚠️ {b.nombre}: llegó un correo del estado de {etiqueta}, pero {motivo}; no lo "
                                 f"abro. Si es de verdad, bájalo de la app y súbelo a Nextcloud, en {b.carpeta}.")
            self.estado.d["avisos"][clave] = self.hoy().isoformat()
            self.estado.d["portal_pendientes"].pop(clave, None)
            return False
        if self.simular:
            log.info("[simulación] %s: bajaría del portal el estado de %s (%s).", b.nombre, etiqueta,
                     correo.verificacion_vista(msg))
            return True
        pend = self.estado.d["portal_pendientes"].get(clave)
        if not forzar and pend and pend.get("ultimo") == self.hoy().isoformat():
            # Otra copia del correo el mismo día en que el portal ya falló: un intento por día basta.
            if buzon_id is not None and uid is not None:
                pend["buzon"], pend["uid"] = buzon_id, int(uid)   # el reintento usará la copia más nueva
            log.info("%s: hoy ya intenté bajar del portal el estado de %s; lo vuelvo a intentar mañana.",
                     b.nombre, etiqueta)
            return False
        try:
            archivos, intentos = self.bajar_portal(liga, b.portal.cuenta, b.portal.dato2, xml=b.portal.xml,
                                                   diag_carpeta=self.diagnosticos,
                                                   diag_nombre=f"{b.id} {anio:04d}-{mes:02d}", foto=self.fotos)
        except portal_hey.LigaCaducada:
            self._avisar_una_vez(f"📬 {b.nombre}: ya salió tu estado de {etiqueta}, pero la liga del correo ya no "
                                 f"sirve. Bájalo de la app y súbelo a Nextcloud, en {b.carpeta}.")
            self.estado.d["avisos"][clave] = self.hoy().isoformat()
            self.estado.d["portal_pendientes"].pop(clave, None)
            return False
        except Exception as e:  # noqa: BLE001 - el portal falló: se anota y se reintenta otro día
            self._portal_fallo(b, per, buzon_id, uid, e)
            return False

        destino = b.nombre_para(anio, mes)
        base = destino[:-4]
        self.nc.asegurar_carpeta(carpeta)
        guardados, usados, con_xml = [], set(), False
        for _, datos, tipo in archivos:
            if tipo not in TIPOS_ARCHIVO:
                log.warning("%s: el portal devolvió un archivo que no reconozco (%s); no lo guardo.", b.nombre, tipo)
                continue
            ext, mime = TIPOS_ARCHIVO[tipo]
            nombre, k = f"{base}{ext}", 2
            while nombre in usados:   # dos archivos del mismo tipo: el segundo lleva (2)
                nombre, k = f"{base} ({k}){ext}", k + 1
            usados.add(nombre)
            try:
                self.nc.subir(carpeta, nombre, datos, tipo=mime)
            except RuntimeError as e:
                if "Ya existe" not in str(e):
                    raise
                log.info("%s: «%s» ya estaba en Nextcloud; no lo sobrescribo.", b.nombre, nombre)
            guardados.append(ext)
            con_xml = con_xml or tipo == "XML"
        if ".pdf" not in guardados and ".zip" not in guardados:
            self._portal_fallo(b, per, buzon_id, uid, "el banco no devolvió ningún PDF")
            return False
        extra = (" (con su XML)" if con_xml else "") + (f" (al intento {intentos})" if intentos > 1 else "")
        if carpeta != b.carpeta:
            extra += f", en «{carpeta}» (prueba)"
        if ".zip" in guardados and ".pdf" not in guardados:
            extra += " Vino como ZIP: revísalo."
        self.avisos.enviar(f"✅ {b.nombre}: llegó tu estado de {etiqueta} y lo guardé en Nextcloud como "
                           f"«{destino if '.pdf' in guardados else base + '.zip'}»{extra}.")
        self.estado.d["avisos"][clave] = self.hoy().isoformat()
        self.estado.d["portal_pendientes"].pop(clave, None)
        return True

    def _portal_fallo(self, b, per, buzon_id, uid, error):
        anio, mes = per
        clave = f"{b.id}|{anio:04d}-{mes:02d}"
        etiqueta = etiqueta_mes(anio, mes)
        error = portal_hey.tapar(str(error), (b.portal.cuenta, b.portal.dato2))
        causa = self._breve(error)
        log.error("%s: no pude bajar el estado de %s del portal: %s", b.nombre, etiqueta, portal_hey.discreto(error, 400))
        if buzon_id is None or uid is None:
            return   # sin correo que volver a leer (pruebas): no se encola
        hoy = self.hoy().isoformat()
        pend = self.estado.d["portal_pendientes"].get(clave) or {
            "banco": b.id, "buzon": buzon_id, "uid": int(uid), "anio": anio, "mes": mes, "intentos": 0, "primero": hoy}
        pend["intentos"] += 1
        pend["ultimo"] = hoy
        pend["causa"] = causa
        if pend["intentos"] > b.portal.dias_reintento:
            self.avisos.enviar(f"📬 {b.nombre}: llevo {pend['intentos']} intentos en días distintos sin poder bajar "
                               f"tu estado de {etiqueta} del portal ({causa}). Bájalo de la app y súbelo a "
                               f"Nextcloud, en {b.carpeta}.")
            self.estado.d["portal_pendientes"].pop(clave, None)
            self.estado.d["avisos"][clave] = hoy
            return
        self.estado.d["portal_pendientes"][clave] = pend
        self.estado.d["avisos"][clave] = hoy   # el banco sí avisó: el recordatorio no debe decir que no
        if pend["intentos"] == 1:
            self.avisos.enviar(f"📬 {b.nombre}: ya salió tu estado de {etiqueta}, pero no pude bajarlo del portal "
                               f"({causa}). Lo vuelvo a intentar una vez al día, hasta {b.portal.dias_reintento} "
                               "días más.")

    def revisar_portal_pendientes(self):
        """Las descargas que fallaron: un intento por día, en el horario de los recordatorios."""
        pendientes = self.estado.d["portal_pendientes"]
        if self.simular or not pendientes:
            return
        ahora = self.ahora()
        inicio, fin = self.cfg.horas_recordatorio
        if not inicio <= ahora.hour < fin:
            return
        hoy = ahora.date().isoformat()
        bancos = {b.id: b for b in self.cfg.bancos}
        for clave, pend in list(pendientes.items()):
            b = bancos.get(pend.get("banco"))
            buzon = self.cfg.buzones.get(pend.get("buzon"))
            if not b or not b.portal or not buzon:
                pendientes.pop(clave, None)   # ficha o buzón que ya no existe
                continue
            if pend.get("ultimo") == hoy:
                continue
            per = (int(pend["anio"]), int(pend["mes"]))
            if self._presente(b, *per):
                log.info("%s: el estado de %s ya está en Nextcloud; dejo de intentar bajarlo.",
                         b.nombre, etiqueta_mes(*per))
                pendientes.pop(clave, None)
                continue
            with correo.Lector(buzon) as lec:
                msg = lec.traer(int(pend["uid"]))
            if msg is None:
                self.avisos.enviar(f"📬 {b.nombre}: ya no encuentro el correo del estado de {etiqueta_mes(*per)} "
                                   f"para volver a intentar la descarga. Bájalo de la app y súbelo a Nextcloud, "
                                   f"en {b.carpeta}.")
                pendientes.pop(clave, None)
                continue
            self._bajar_del_portal(b, per, msg, pend["buzon"], int(pend["uid"]))

    def probar_hey(self, dias=60, subcarpeta="Prueba add-on"):
        """Baja de verdad el estado más reciente de cada ficha con portal, a una subcarpeta de prueba."""
        fichas = [b for b in self.cfg.bancos if b.portal]
        if not fichas:
            print("Ninguna ficha activa usa un portal.")
            return
        desde = self.hoy() - timedelta(days=dias)
        for b in fichas:
            buzon = self.cfg.buzones[b.correo.buzon]
            print(f'\n{b.nombre}: busco el correo más reciente en "{buzon.carpeta}" de {buzon.usuario}…')
            with correo.Lector(buzon) as lec:
                uids = lec.buscar(correo.termino_busqueda(b.correo.remitente), desde_fecha=desde)
                elegido = None
                for uid in uids:   # el más reciente por fecha del correo: los UID de una etiqueta no van en orden
                    msg = lec.traer(uid)
                    if msg is None:
                        continue
                    tipo, per, _, _ = self._decidir(b, msg)
                    if tipo != "descargar" or not self._es_de_esta_cuenta(b, msg):
                        continue
                    if elegido is None or (per, correo.fecha(msg, self.cfg.zona)) > (elegido[2], elegido[3]):
                        elegido = (uid, msg, per, correo.fecha(msg, self.cfg.zona))
            if not elegido:
                print(f"  No hay correos de estado de cuenta en los últimos {dias} días.")
                continue
            uid, msg, per, _ = elegido
            print(f"  {correo.fecha(msg, self.cfg.zona):%Y-%m-%d %H:%M}  «{correo.asunto(msg)[:60]}» -> "
                  f"estado de {etiqueta_mes(*per)}; {correo.verificacion_vista(msg)}.")
            destino = f"{b.carpeta}/{subcarpeta}"
            print(f'  Lo bajo del portal y lo guardo en "{destino}" (aunque ya esté el del mes)…')
            if self._bajar_del_portal(b, per, msg, None, None, forzar=True, carpeta=destino):
                print(f'  Listo. Revisa el PDF en "{destino}" y borra esa carpeta cuando termines.')
            else:
                print("  No se pudo; el detalle está arriba y en el diagnóstico.")

    def _estado_recibido(self, b, anio, mes, datos=None, nota=""):
        clave = f"{b.id}|{anio:04d}-{mes:02d}"
        etiqueta = etiqueta_mes(anio, mes)
        if self._presente(b, anio, mes):
            log.info("%s: llegó el correo del estado de %s, pero ya está en Nextcloud.", b.nombre, etiqueta)
            return
        if datos is not None:
            destino = b.nombre_para(anio, mes)
            if not self.simular:
                self.nc.asegurar_carpeta(b.carpeta)
                self.nc.subir(b.carpeta, destino, datos)
            self.avisos.enviar(f"✅ {b.nombre}: llegó por correo tu estado de {etiqueta} "
                               f"y lo guardé en Nextcloud como «{destino}».")
        else:
            self._avisar_una_vez(f"📬 {b.nombre}: ya salió tu estado de cuenta de {etiqueta}. "
                                 f"Descárgalo y súbelo a Nextcloud, en {b.carpeta}.{nota}")
        self.estado.d["avisos"][clave] = self.hoy().isoformat()

    def probar_correo(self, dias=60):
        desde = self.hoy() - timedelta(days=dias)
        if not self._por_buzon():
            print("Ningún banco activo tiene reglas de correo.")
        for buzon_id, bancos in self._por_buzon().items():
            buzon = self.cfg.buzones[buzon_id]
            print(f'\nBuzón "{buzon_id}" ({buzon.usuario}, carpeta {buzon.carpeta}):')
            with correo.Lector(buzon) as lec:
                for b in bancos:
                    uids = [u for u in lec.buscar(correo.termino_busqueda(b.correo.remitente), desde_fecha=desde)]
                    print(f"  {b.nombre}: {len(uids)} correo(s) de {b.correo.remitente} en los últimos {dias} días")
                    for uid in uids[-15:]:
                        msg = lec.traer(uid)
                        if msg is None:
                            continue
                        tipo, per, _, nota = self._decidir(b, msg)
                        if tipo == "guardar":
                            res = f"estado de {etiqueta_mes(*per)}: guardaría el PDF"
                        elif tipo == "descargar":
                            liga, motivo = self._revisar_correo_portal(b, msg)
                            if not self._es_de_esta_cuenta(b, msg):
                                res = f"estado de {etiqueta_mes(*per)}: es de otra cuenta (no trae el titular), lo ignoraría"
                            elif self._presente(b, *per):
                                res = f"estado de {etiqueta_mes(*per)}: ya está en Nextcloud, no haría nada"
                            elif motivo:
                                res = f"estado de {etiqueta_mes(*per)}: NO lo abriría, {motivo}"
                            else:
                                res = (f"estado de {etiqueta_mes(*per)}: lo bajaría del portal "
                                       f"({correo.verificacion_vista(msg)}; liga a {b.portal.host})")
                        elif tipo == "avisar":
                            res = f"estado de {etiqueta_mes(*per)}: solo avisaría.{nota}"
                        elif tipo == "raro":
                            res = "trae un PDF que no reconocí: avisaría para que lo revises"
                        elif not correo.remitente_coincide(b.correo.remitente, msg):
                            res = f"otro remitente ({correo.remitente(msg)[:50]}): no cuenta"
                        else:
                            res = "no es estado de cuenta"
                        print(f"    {correo.fecha(msg, self.cfg.zona):%Y-%m-%d %H:%M}  "
                              f"«{correo.asunto(msg)[:60]}» -> {res}")

    # ------------------------------------------------------------------ carpetas
    def revisar_carpetas(self):
        for b in self.cfg.bancos:
            archivos = self.nc.listar(b.carpeta)
            if archivos is None:
                if self.simular:
                    log.info('[simulación] Crearía la carpeta "%s" para %s.', b.carpeta, b.nombre)
                else:
                    self.nc.asegurar_carpeta(b.carpeta)
                    log.info('Creé la carpeta "%s" para %s.', b.carpeta, b.nombre)
                continue
            self._renombrar(b, archivos)

    def _renombrar(self, b, archivos):
        if not b.pdf_periodo:
            return   # sin regla para leer el periodo, los archivos se dejan como los suban
        ahora = time.time()
        for nombre in sorted(archivos):
            info = archivos.get(nombre)
            if info is None or not nombre.lower().endswith(".pdf") or b.patron_listo.match(nombre):
                continue
            clave = f"{b.carpeta}/{nombre}"
            if self.estado.d["ilegibles"].get(clave) == info["etag"]:
                continue  # ya avisamos que no se pudo leer y no ha cambiado
            if ahora - info["modificado"] < self.edad_min_seg:
                continue  # recién subido: lo tomamos en la siguiente vuelta

            datos = self.nc.descargar(b.carpeta, nombre)
            per = pdf.periodo(b, pdf.a_texto(pdf.abrir(datos, b.pdf_clave)))  # abre los que traen contraseña
            if not per:
                self.estado.d["ilegibles"][clave] = info["etag"]
                self.avisos.enviar(f"⚠️ {b.nombre}: no pude leer el periodo de «{nombre}» "
                                   f"en {b.carpeta}; lo dejé como está.")
                continue

            base = b.nombre_para(*per)[:-4]
            sha = hashlib.sha256(datos).digest()
            destino, n, duplicado_de = f"{base}.pdf", 2, None
            while destino in archivos:
                if hashlib.sha256(self.nc.descargar(b.carpeta, destino)).digest() == sha:
                    duplicado_de = destino
                    break
                destino, n = f"{base} ({n}).pdf", n + 1

            if duplicado_de:
                log.info('%s: "%s" es idéntico a "%s"; borro el duplicado.', b.nombre, nombre, duplicado_de)
                if not self.simular:
                    self.nc.borrar(b.carpeta, nombre)
                del archivos[nombre]
                continue
            log.info('%s: "%s" -> "%s"', b.nombre, nombre, destino)
            if not self.simular:
                self.nc.mover(b.carpeta, nombre, destino)
            archivos[destino] = archivos.pop(nombre)
            extra = " Ya había otro distinto de ese mes; revísalos." if destino != f"{base}.pdf" else ""
            self.avisos.enviar(f"✅ {b.nombre}: guardé «{destino}».{extra}")

    # ------------------------------------------------------------------ recordatorios
    def revisar_recordatorios(self):
        ahora = self.ahora()
        inicio, fin = self.cfg.horas_recordatorio
        if not inicio <= ahora.hour < fin:
            return
        hoy = ahora.date()
        anio, mes = mes_anterior(hoy.year, hoy.month)
        etiqueta = etiqueta_mes(anio, mes)
        for b in self.cfg.bancos:
            r = b.recordatorio
            if not r or hoy.day < r.desde_dia:
                continue
            clave = f"{b.id}|{anio:04d}-{mes:02d}"
            if self._presente(b, anio, mes):
                continue
            ultimo = self.estado.d["recordatorios"].get(clave)
            if ultimo and (hoy - date.fromisoformat(ultimo)).days < r.cada_dias:
                continue
            texto = f"⏰ {b.nombre}: todavía no está tu estado de {etiqueta} en Nextcloud ({b.carpeta})."
            if clave in self.estado.d["portal_pendientes"]:
                texto += " El banco ya avisó por correo; lo sigo intentando bajar del portal una vez al día."
            elif clave in self.estado.d["avisos"]:
                texto += " El banco ya avisó por correo que está listo."
            elif b.correo:
                texto += (" Tampoco he visto el correo del banco de este mes; si ya salió, "
                          "puede que haya cambiado el formato.")
            else:
                texto += " Bájalo de la app del banco y súbelo ahí."
            self.avisos.enviar(texto)
            self.estado.d["recordatorios"][clave] = hoy.isoformat()
