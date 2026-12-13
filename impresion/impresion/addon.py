"""Arranque como add-on de Home Assistant: lee las opciones (/data/options.json), arma la configuración y
corre el servicio. `probar` es de un solo uso: se regresa sola a `simular` por la API del Supervisor."""
import json
import logging
import os
import queue
import signal
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Config, ErrorConfig, leer_lugares, leer_usuarios
from .cups import Cups
from .escucha import Escucha
from .estado import Estado
from .ha import Ha
from .nextcloud import Nextcloud
from .opciones import PAPELES, Opciones
from .servicio import Servicio

log = logging.getLogger("impresion")

OPCIONES = Path(os.environ.get("ADDON_OPTIONS", "/data/options.json"))
ESTADO = os.environ.get("ESTADO", "/data/estado.json")
PPD = os.environ.get("PPD_GUARDADO", "/data/casa.ppd")
CARPETA = os.environ.get("CARPETA_TRABAJO", "/media/impresion/entrada")
SUPERVISOR = os.environ.get("SUPERVISOR_URL", "http://supervisor").rstrip("/")
WEBSOCKET = os.environ.get("HA_WEBSOCKET", "ws://supervisor/core/websocket")


def _texto(o, clave, por_omision=""):
    v = o.get(clave)
    return str(v).strip() if v is not None and str(v).strip() else por_omision


def _entero(o, clave, por_omision, minimo, maximo):
    try:
        v = int(o.get(clave, por_omision))
    except (TypeError, ValueError) as e:
        raise ErrorConfig(f"{clave} debe ser un número") from e
    if not minimo <= v <= maximo:
        raise ErrorConfig(f"{clave} debe estar entre {minimo} y {maximo}")
    return v


def armar(o):
    """Config a partir de las opciones del add-on; ErrorConfig si falta algo o algo no tiene formato."""
    impresora = _texto(o, "impresora", "ipp://192.168.0.68/ipp/print")
    if not impresora.startswith("ipp://"):
        raise ErrorConfig("impresora debe empezar con ipp:// (por ejemplo ipp://192.168.0.68/ipp/print)")
    lugares = leer_lugares(o.get("telegram_chats"))
    usuarios = leer_usuarios(o.get("telegram_usuarios"))
    nextcloud = None
    if _texto(o, "nc_url"):
        for k in ("nc_usuario", "nc_clave", "nc_carpeta"):
            if not _texto(o, k):
                raise ErrorConfig(f"falta {k} (o deja vacío nc_url para no usar Nextcloud)")
        nextcloud = {"url": _texto(o, "nc_url").rstrip("/"), "usuario": _texto(o, "nc_usuario"),
                     "clave": str(o.get("nc_clave") or ""), "huella": _texto(o, "nc_huella_sha256")}
    if not lugares and nextcloud is None:
        raise ErrorConfig("no tengo de dónde recibir archivos: llena telegram_chats o nc_url")
    papel = _texto(o, "papel", "carta")
    if papel not in PAPELES:
        raise ErrorConfig(f"papel debe ser uno de: {', '.join(PAPELES)}")
    color = _texto(o, "color", "color")
    if color not in ("color", "bn"):
        raise ErrorConfig("color debe ser color o bn")
    try:
        zona = ZoneInfo(_texto(o, "zona_horaria", "America/Mexico_City"))
    except Exception as e:  # noqa: BLE001
        raise ErrorConfig("zona_horaria no es válida") from e
    return Config(
        impresora=impresora, lugares=lugares, usuarios=usuarios, nextcloud=nextcloud,
        nc_carpeta=_texto(o, "nc_carpeta", "Imprimir").strip("/"),
        base=Opciones(color=color, caras="larga" if o.get("doble_cara") else "una", papel=papel),
        max_paginas=_entero(o, "max_paginas", 20, 1, 500), max_mb=_entero(o, "max_mb", 20, 1, 20),
        espera_max_min=_entero(o, "espera_max_min", 30, 5, 240),
        revisar_cada_seg=_entero(o, "revisar_cada_seg", 20, 10, 600), zona=zona)


def leer_opciones():
    try:
        return json.loads(OPCIONES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit(f"No encontré las opciones del add-on en {OPCIONES}.")


def guardar_opciones(o):
    """Regresa `modo` a simular después de probar, por la API del Supervisor."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log.warning("Sin SUPERVISOR_TOKEN: regresa a mano el modo a simular.")
        return False
    req = urllib.request.Request(f"{SUPERVISOR}/addons/self/options", method="POST",
                                 data=json.dumps({"options": o}).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("No pude regresar el modo a simular (%s); cámbialo a mano.", e)
        return False


def salida_limpia():
    """Al detener el add-on (SIGTERM) termina con código 0: si no, Home Assistant lo marca como «error»."""
    def detener(*_):
        log.info("Add-on detenido.")
        sys.exit(0)
    signal.signal(signal.SIGTERM, detener)


def describir(cfg, modo):
    log.info("Add-on Impresión. Modo: %s. Impresora: %s.", modo, cfg.impresora)
    if cfg.lugares:
        log.info("Telegram: %s lugar(es) (%s); avisos en %s.", len(cfg.lugares),
                 ", ".join(str(lugar) for lugar in cfg.lugares), cfg.avisos)
    else:
        log.info("Telegram: sin chats (los avisos de Nextcloud solo van al registro).")
    if not cfg.usuarios and cfg.lugares:
        log.warning("telegram_usuarios está vacío: nadie puede imprimir por Telegram ni apretar los botones.")
    log.info("Nextcloud: %s.", f"carpeta «{cfg.nc_carpeta}», cada {cfg.revisar_cada_seg} s" if cfg.nextcloud
             else "sin configurar")
    log.info("De siempre: papel %s, %s, %s; la tarjeta marca arriba de %s páginas.", cfg.base.papel,
             "blanco y negro" if cfg.base.color == "bn" else "color",
             "doble cara" if cfg.base.caras != "una" else "una cara", cfg.max_paginas)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    salida_limpia()
    o = leer_opciones()
    modo = _texto(o, "modo", "simular")
    if modo not in ("normal", "simular", "probar"):
        sys.exit(f"Modo desconocido: {modo}")
    try:
        cfg = armar(o)
        nc = Nextcloud(**cfg.nextcloud) if cfg.nextcloud else None
    except ErrorConfig as e:
        sys.exit(f"Error de configuración: {e}. Corrígelo en la pestaña Configuración y vuelve a iniciar el add-on.")
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    srv = Servicio(cfg, Estado(ESTADO), Ha(f"{SUPERVISOR}/core", token), Cups(cfg.impresora, ppd_guardado=PPD),
                   nc, simular=modo != "normal", carpeta=CARPETA)
    describir(cfg, modo)
    if not token:
        log.warning("Sin SUPERVISOR_TOKEN: no puedo escuchar Telegram ni avisar.")
    if modo == "probar":
        srv.probar()
        guardar_opciones({**o, "modo": "simular"})
        modo = "simular"
    if modo == "simular":
        log.info("Simulación: contesta qué imprimiría, sin mandar nada a la impresora ni mover archivos. Para que "
                 "imprima de verdad, pon modo = normal y reinicia el add-on.")
    cola = queue.Queue()
    if token:
        Escucha(WEBSOCKET, token, cola).start()   # desde ya: lo que llegue mientras se arma la cola espera aquí
    srv.arrancar()
    proximo_nc = 0.0
    while True:
        if nc and time.monotonic() >= proximo_nc:
            try:
                srv.revisar_nextcloud()
            except Exception:  # noqa: BLE001
                log.exception("Falló la revisión de Nextcloud")
            proximo_nc = time.monotonic() + cfg.revisar_cada_seg
        try:
            srv.seguir()
        except Exception:  # noqa: BLE001
            log.exception("Falló el seguimiento de los trabajos")
        espera = 3.0 if srv.hay_trabajos() else 15.0
        if nc:
            espera = max(0.5, min(espera, proximo_nc - time.monotonic()))
        try:
            tipo, datos = cola.get(timeout=espera)
        except queue.Empty:
            continue
        try:
            srv.procesar(tipo, datos)
        except Exception:  # noqa: BLE001
            log.exception("Falló al atender algo que llegó de Telegram")


if __name__ == "__main__":
    main()
