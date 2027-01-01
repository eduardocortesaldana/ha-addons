"""Arranque como add-on de Home Assistant: lee las opciones (/data/options.json), arma la configuración y
corre el servicio según `modo`. Las opciones de un solo uso (probar-facturas, probar-avisos, historial) se
regresan solas por la API del Supervisor, para que un reinicio no las repita."""
import json
import logging
import os
import queue
import re
import signal
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from .avisos import Avisos
from .botones import EscuchaBotones
from .config import Buzon, Config, Duenio, ErrorConfig, es_rfc
from .estado import Estado
from .nextcloud import Nextcloud
from .sat import ConsultaSat
from .servicio import Servicio

log = logging.getLogger("facturas")

OPCIONES = Path(os.environ.get("ADDON_OPTIONS", "/data/options.json"))
ESTADO = os.environ.get("ESTADO", "/data/estado.json")
SUPERVISOR = os.environ.get("SUPERVISOR_URL", "http://supervisor").rstrip("/")
WEBSOCKET = os.environ.get("HA_WEBSOCKET", "ws://supervisor/core/websocket")


def _texto(o, clave, por_omision=""):
    v = o.get(clave)
    return str(v).strip() if v is not None and str(v).strip() else por_omision


def armar(o):
    """Config a partir de las opciones del add-on; ErrorConfig si falta algo o algo no tiene formato."""
    buzones = []
    for i, b in enumerate(o.get("buzones") or [], 1):
        usuario, clave = _texto(b, "usuario"), str(b.get("clave") or "")
        if not usuario and not clave:
            continue
        if not usuario or not clave:
            raise ErrorConfig(f"el buzón {i} necesita usuario y clave")
        carpetas = _texto(b, "carpetas", "*")
        lista = [] if carpetas == "*" else [c.strip() for c in carpetas.split(",") if c.strip()]
        buzones.append(Buzon(_texto(o, "imap_servidor"), int(o.get("imap_puerto") or 993), usuario, clave, lista))
    if not buzones:
        raise ErrorConfig("falta al menos un buzón con usuario y clave")
    if not _texto(o, "imap_servidor"):
        raise ErrorConfig("falta imap_servidor")

    duenios = {}
    for clave, nombre in (("empresa", "Empresa"), ("personal", "Personal")):
        rfc = _texto(o, f"{clave}_rfc").upper()
        if not rfc:
            continue
        if not es_rfc(rfc):
            raise ErrorConfig(f"{clave}_rfc no tiene formato de RFC")
        carpeta = _texto(o, f"{clave}_nc_carpeta").strip("/")
        if not carpeta:
            raise ErrorConfig(f"falta {clave}_nc_carpeta")
        duenios[clave] = Duenio(clave, _texto(o, f"{clave}_nombre", nombre), rfc, carpeta)
    if not duenios:
        raise ErrorConfig("falta empresa_rfc (y, si quieres, personal_rfc)")

    for k in ("nc_url", "nc_usuario", "nc_clave"):
        if not _texto(o, k):
            raise ErrorConfig(f"falta {k}")
    datos = {}
    if _texto(o, "avisos_entidad"):
        datos["entity_id"] = _texto(o, "avisos_entidad")
    try:
        tema = int(o.get("avisos_tema") or 0)
    except (TypeError, ValueError):
        tema = 0
    if tema > 0:
        datos["message_thread_id"] = tema
    usuarios = {x for x in re.split(r"[,\s]+", _texto(o, "avisos_usuarios")) if x.isdigit()}
    no_rec = set()
    for x in re.split(r"[,\s]+", _texto(o, "emisores_no_reconocidos").upper()):
        if x:
            if not es_rfc(x):
                raise ErrorConfig(f"«{x}» en emisores_no_reconocidos no tiene formato de RFC")
            no_rec.add(x)
    try:
        desde = date.fromisoformat(_texto(o, "historial_desde", "2023-09-01"))
    except ValueError as e:
        raise ErrorConfig("historial_desde debe ser una fecha AAAA-MM-DD") from e
    try:
        zona = ZoneInfo(_texto(o, "zona_horaria", "America/Mexico_City"))
    except Exception as e:  # noqa: BLE001
        raise ErrorConfig("zona_horaria no es válida") from e
    return Config(
        buzones=buzones, duenios=duenios,
        nextcloud={"url": _texto(o, "nc_url").rstrip("/"), "usuario": _texto(o, "nc_usuario"),
                   "clave": str(o.get("nc_clave") or ""), "huella": _texto(o, "nc_huella_sha256")},
        avisos={"servicio": _texto(o, "avisos_servicio", "telegram_bot.send_message"), "datos": datos},
        usuarios_permitidos=usuarios, consultar_sat=bool(o.get("consultar_sat", True)),
        dias_sat=int(o.get("sat_dias_no_encontrada") or 3), adjuntos_peligrosos=bool(o.get("adjuntos_peligrosos", True)),
        no_reconocidos=no_rec, revisar_cada_min=int(o.get("revisar_cada_min") or 10), zona=zona, historial_desde=desde,
        eventos_ha=bool(o.get("eventos_ha", True)))


def leer_opciones():
    try:
        return json.loads(OPCIONES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit(f"No encontré las opciones del add-on en {OPCIONES}.")


def guardar_opciones(o):
    """Regresa a su valor normal las opciones de un solo uso, por la API del Supervisor."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log.warning("Sin SUPERVISOR_TOKEN: cambia a mano las opciones de un solo uso (modo, historial).")
        return False
    req = urllib.request.Request(f"{SUPERVISOR}/addons/self/options", method="POST",
                                 data=json.dumps({"options": o}).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("No pude regresar las opciones de un solo uso (%s). Cámbialas a mano: modo = simular o "
                    "normal, historial = false.", e)
        return False


def salida_limpia():
    """Al detener el add-on (SIGTERM) termina con código 0: si no, Home Assistant lo marca como «error»."""
    def detener(*_):
        log.info("Add-on detenido.")
        sys.exit(0)
    signal.signal(signal.SIGTERM, detener)


def describir(cfg):
    for b in cfg.buzones:
        log.info("Buzón %s en %s: %s.", b.usuario, b.servidor,
                 "todas las carpetas (menos enviados, papelera, spam y borradores)" if not b.carpetas
                 else "carpetas " + ", ".join(f"«{c}»" for c in b.carpetas))
    for d in cfg.duenios.values():
        log.info("%s (RFC %s…): Nextcloud «%s».", d.nombre, d.rfc[:4], d.carpeta)
    log.info("SAT: %s. Adjuntos peligrosos: %s. Botones: %s. Eventos para Home Assistant: %s.",
             "consulta cada factura" if cfg.consultar_sat else "sin consultar",
             "avisa" if cfg.adjuntos_peligrosos else "no avisa",
             f"{len(cfg.usuarios_permitidos)} usuario(s) de Telegram" if cfg.usuarios_permitidos
             else "apagados (falta avisos_usuarios): se aprueba moviendo el archivo",
             "facturas_guardada" if cfg.eventos_ha else "apagados")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    for ruidoso in ("fontTools", "fpdf"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)   # si no, cada PDF deja ~45 renglones en el registro
    salida_limpia()
    o = leer_opciones()
    modo = _texto(o, "modo", "simular")
    try:
        cfg = armar(o)
        nc = Nextcloud(**cfg.nextcloud)
    except ErrorConfig as e:
        sys.exit(f"Error de configuración: {e}. Corrígelo en la pestaña Configuración y vuelve a iniciar el add-on.")
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    est = Estado(ESTADO)
    simular = modo != "normal"
    av = Avisos(f"{SUPERVISOR}/core", token, cfg.avisos["servicio"], cfg.avisos["datos"], est, simular=simular)
    av_real = Avisos(f"{SUPERVISOR}/core", token, cfg.avisos["servicio"], cfg.avisos["datos"], None, simular=False,
                     avisar_sin_token=False)
    srv = Servicio(cfg, est, nc, av, sat=ConsultaSat(), simular=simular, avisos_botones=av_real)
    log.info("Add-on Facturas. Modo: %s.", modo)
    describir(cfg)

    cambios = {}
    historial = bool(o.get("historial"))
    if historial:
        cambios["historial"] = False
    if modo == "probar-avisos":
        try:
            av_real.probar("🔔 Facturas: los avisos funcionan. Aprieta el botón para probarlo.",
                           [("Probar botón", "/fact_prueba 00000000")] if cfg.usuarios_permitidos else None)
            log.info("Aviso de prueba enviado.")
        except Exception as e:  # noqa: BLE001
            log.error("No se pudo mandar el aviso de prueba: %s", e)
        cambios["modo"] = modo = "simular"
    elif modo == "probar-facturas":
        try:
            srv.probar_facturas(60)
        except Exception as e:  # noqa: BLE001
            log.error("Falló probar-facturas: %s", e)
        cambios["modo"] = modo = "simular"
    if cambios:
        guardar_opciones({**o, **cambios})
    if modo not in ("normal", "simular"):
        sys.exit(f"Modo desconocido: {modo}")
    if modo == "simular":
        log.info("Simulación: muestra qué haría, sin guardar nada ni avisar. Para que trabaje de verdad, pon "
                 "modo = normal y reinicia el add-on.")

    cola = queue.Queue()
    if token:
        EscuchaBotones(WEBSOCKET, token, cola).start()
    while True:
        if srv.ciclo(historial=historial):
            historial = False   # el historial corre una sola vez, en la primera vuelta que sí trabaja
        fin = time.monotonic() + cfg.revisar_cada_min * 60
        while True:
            falta = fin - time.monotonic()
            if falta <= 0:
                break
            try:
                ev = cola.get(timeout=falta)
            except queue.Empty:
                break
            try:
                srv.procesar_boton(ev)
            except Exception as e:  # noqa: BLE001
                log.error("Al procesar un botón: %s", e)


if __name__ == "__main__":
    main()
