"""Arranque como add-on de Home Assistant: lee las opciones (/data/options.json), arma la configuración y corre el
servicio según `modo`. Las opciones de un solo uso (ml_autorizacion y el modo probar) se regresan solas por la API
del Supervisor, para que un reinicio no las repita.

Mientras corre, todo lo atiende este hilo: lo que llega al bot de Telegram (botones y comandos) y los avisos de
Impresión (eventos de Home Assistant) pasan por una sola cola; entre uno y otro da la vuelta por tus ventas cada
`revisar_cada_min` y ve si toca el recordatorio de despacho o revisar el stock (el de tus publicaciones y el de
las piezas en físico). Así nada cambia el estado al mismo tiempo."""
import json
import logging
import os
import queue
import re
import signal
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from . import __version__
from .config import Config, ErrorConfig, leer_lugar
from .escucha import Escucha
from .estado import Estado
from .mercadolibre import ErrorMl, MercadoLibre
from .nextcloud import Nextcloud
from .servicio import Servicio
from .telegram import Receptor, Telegram
from .textos import corchetes, opciones_impresion

log = logging.getLogger("ventas")

OPCIONES = Path(os.environ.get("ADDON_OPTIONS", "/data/options.json"))
ESTADO = os.environ.get("ESTADO", "/data/estado.json")
SUPERVISOR = os.environ.get("SUPERVISOR_URL", "http://supervisor").rstrip("/")
WEBSOCKET = os.environ.get("HA_WEBSOCKET", "ws://supervisor/core/websocket")
TOKEN_BOT = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")


def _texto(o, clave, por_omision=""):
    v = o.get(clave)
    return str(v).strip() if v is not None and str(v).strip() else por_omision


def armar(o):
    """Config a partir de las opciones del add-on; ErrorConfig si falta algo o algo no tiene formato."""
    app_id = _texto(o, "ml_app_id")
    clave = str(o.get("ml_clave_secreta") or "").strip()
    if not app_id or not clave:
        raise ErrorConfig("faltan ml_app_id y ml_clave_secreta (el App ID y la clave secreta de tu app en Mercado "
                          "Libre)")
    if not app_id.isdigit():
        raise ErrorConfig("ml_app_id es un número: el App ID de tu app en Mercado Libre")
    redirect = _texto(o, "ml_redirect_uri")
    if not re.match(r"^https://[^\s/]+", redirect):
        raise ErrorConfig("ml_redirect_uri debe ser la misma dirección https:// que pusiste en tu app de Mercado Libre")
    token = str(o.get("telegram_token") or "").strip()
    if not token:
        raise ErrorConfig("falta telegram_token (el token del bot «Ventas ML» que te dio BotFather)")
    if not TOKEN_BOT.match(token):
        raise ErrorConfig("telegram_token no parece un token de BotFather (un número, dos puntos y unas 35 letras)")
    lugar = leer_lugar(_texto(o, "telegram_chat"))
    nextcloud = None
    if _texto(o, "nc_url"):
        for k in ("nc_usuario", "nc_clave"):
            if not _texto(o, k):
                raise ErrorConfig(f"falta {k} (o deja nc_url vacío si no quieres mandar las etiquetas a imprimir)")
        nextcloud = {"url": _texto(o, "nc_url").rstrip("/"), "usuario": _texto(o, "nc_usuario"),
                     "clave": str(o.get("nc_clave") or ""), "huella": _texto(o, "nc_huella_sha256")}
    carpeta = _texto(o, "nc_carpeta", "Imprimir").strip("/")
    if not carpeta:
        raise ErrorConfig("falta nc_carpeta (la carpeta «Imprimir» que revisa el add-on Impresión)")
    try:
        zona = ZoneInfo(_texto(o, "zona_horaria", "America/Mexico_City"))
    except Exception as e:  # noqa: BLE001
        raise ErrorConfig("zona_horaria no es válida") from e
    try:
        cada = int(o.get("revisar_cada_min") or 2)
    except (TypeError, ValueError):
        cada = 2
    hora = _texto(o, "recordatorio_hora", "08:00" if "recordatorio_hora" not in o else "")
    if hora:
        m = re.fullmatch(r"([01]?\d|2[0-3])[:.]([0-5]\d)", hora)
        if not m:
            raise ErrorConfig("recordatorio_hora va como 08:00 (de 0:00 a 23:59), o vacío para no recordar")
        hora = f"{int(m.group(1)):02d}:{m.group(2)}"
    try:
        minimo = int(o.get("stock_minimo", 5) or 0)
    except (TypeError, ValueError) as e:
        raise ErrorConfig("stock_minimo es un número de piezas (0 para no avisar del stock)") from e
    try:
        pieza_minima = int(o.get("pieza_minima", 10) or 0)
    except (TypeError, ValueError) as e:
        raise ErrorConfig("pieza_minima es un número de piezas (0 para no avisar de las piezas en físico)") from e
    return Config(app_id=app_id, clave_secreta=clave, redirect_uri=redirect, pkce=bool(o.get("ml_pkce", True)),
                  telegram_token=token, lugar=lugar, sonido=bool(o.get("sonido", True)), nextcloud=nextcloud,
                  nc_carpeta=carpeta,
                  etiqueta_opciones=opciones_impresion(o.get("etiqueta_opciones") or ""),
                  revisar_cada_min=min(max(cada, 1), 60), recordatorio_hora=hora,
                  stock_minimo=min(max(minimo, 0), 1000), pieza_minima=min(max(pieza_minima, 0), 100000),
                  zona=zona)


def leer_opciones():
    try:
        return json.loads(OPCIONES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit(f"No encontré las opciones del add-on en {OPCIONES}.")


def guardar_opciones(o):
    """Regresa a su valor normal las opciones de un solo uso, por la API del Supervisor."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log.warning("Sin SUPERVISOR_TOKEN: cambia a mano las opciones de un solo uso (modo, ml_autorizacion).")
        return False
    req = urllib.request.Request(f"{SUPERVISOR}/addons/self/options", method="POST",
                                 data=json.dumps({"options": o}).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("No pude regresar las opciones de un solo uso (%s). Cámbialas a mano: modo = simular o normal, "
                    "ml_autorizacion vacía.", e)
        return False


def salida_limpia():
    """Al detener el add-on (SIGTERM) termina con código 0: si no, Home Assistant lo marca como «error»."""
    def detener(*_):
        log.info("Add-on detenido.")
        sys.exit(0)
    signal.signal(signal.SIGTERM, detener)


def describir(cfg, piezas=0):
    log.info("Telegram: %s.", f"chat {cfg.lugar}" if cfg.lugar else "sin chat (los avisos solo quedan en el registro)")
    if cfg.nextcloud:
        log.info("Etiquetas: con el botón «Imprimir», a la carpeta «%s» de Nextcloud con [%s].", cfg.nc_carpeta,
                 corchetes(cfg.etiqueta_opciones))
    else:
        log.info("Etiquetas: sin Nextcloud (solo avisos de venta).")
    log.info("Revisa tus ventas cada %d min. PKCE: %s.", cfg.revisar_cada_min, "sí" if cfg.pkce else "no")
    log.info("Recordatorio de despacho: %s.",
             f"a las {cfg.recordatorio_hora}" if cfg.recordatorio_hora else "apagado")
    log.info("Aviso de stock: %s.", f"cuando a una publicación le queden {cfg.stock_minimo} piezas o menos"
             if cfg.stock_minimo else "apagado")
    if piezas:
        log.info("Piezas en físico: llevo la cuenta de %d (aviso %s).", piezas,
                 f"cuando de una queden {cfg.pieza_minima} o menos" if cfg.pieza_minima else "apagado")
    else:
        log.info("Piezas en físico: ninguna todavía (se dan de alta con /piezas en el bot).")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    salida_limpia()
    o = leer_opciones()
    modo = _texto(o, "modo", "simular")
    try:
        cfg = armar(o)
        nc = Nextcloud(**cfg.nextcloud) if cfg.nextcloud else None
    except ErrorConfig as e:
        sys.exit(f"Error de configuración: {e}. Corrígelo en la pestaña Configuración y vuelve a iniciar el add-on.")
    est = Estado(ESTADO)
    simular = modo != "normal"
    tg = Telegram(cfg.telegram_token, cfg.lugar, est, simular=simular)
    ml = MercadoLibre(cfg.app_id, cfg.clave_secreta, cfg.redirect_uri, est.d["ml"], est.guardar)
    srv = Servicio(cfg, est, ml, nc, tg, simular=simular)
    log.info("Add-on Ventas Mercado Libre %s. Modo: %s.", __version__, modo)
    describir(cfg, len(est.d["piezas"]))
    tg.preparar()

    cambios = {}
    pegado = _texto(o, "ml_autorizacion")
    if pegado:
        try:
            srv.canjear(pegado)
        except ErrorMl as e:
            log.error("No pude usar lo que pegaste en ml_autorizacion: %s", e)
            tg.enviar(f"⚠️ Ventas Mercado Libre: no pude usar lo que pegaste en ml_autorizacion: {e}. Te mando una "
                      "liga nueva.", siempre=True)
            est.d["autorizacion"].clear()
            est.guardar()
            srv.pedir_autorizacion(forzar=True)
        cambios["ml_autorizacion"] = ""
    if modo == "probar":
        try:
            srv.probar()
        except Exception as e:  # noqa: BLE001
            log.error("Falló la prueba: %s", e)
        cambios["modo"] = modo = "simular"
    if cambios:
        guardar_opciones({**o, **cambios})
    if modo not in ("normal", "simular"):
        sys.exit(f"Modo desconocido: {modo}")
    if modo == "simular":
        log.info("Simulación: revisa tus ventas y escribe aquí qué avisaría, sin mandar avisos ni bajar etiquetas. "
                 "Para que trabaje de verdad, pon modo = normal y reinicia el add-on.")

    cola = queue.Queue()
    Receptor(tg, cola, desde=est.d["meta"].get("tg_desde")).start()
    token_ha = os.environ.get("SUPERVISOR_TOKEN", "")
    if token_ha:
        Escucha(WEBSOCKET, token_ha, cola).start()
    else:
        log.warning("Sin SUPERVISOR_TOKEN: no puedo escuchar los avisos de Impresión.")
    proxima = 0.0
    while True:
        if time.monotonic() >= proxima:
            try:
                srv.ciclo()
            except Exception as e:  # noqa: BLE001
                log.exception("Falló una vuelta (sigo en la próxima): %s", e)
            proxima = time.monotonic() + cfg.revisar_cada_min * 60
        for que, tarea in (("la revisión de las impresiones", srv.revisar_impresiones),
                           ("el recordatorio de despacho", srv.recordatorio),
                           ("la revisión del stock", srv.revisar_stock)):
            try:
                tarea()
            except Exception as e:  # noqa: BLE001
                log.exception("Falló %s: %s", que, e)
        try:
            tipo, datos, viejo = cola.get(timeout=max(1.0, min(30.0, proxima - time.monotonic())))
        except queue.Empty:
            continue
        try:
            if tipo == "telegram":
                srv.telegram(datos, viejo)
            elif tipo == "impresion":
                srv.aviso_impresion(datos)
        except Exception as e:  # noqa: BLE001
            log.exception("Falló al atender algo que llegó (%s): %s", tipo, e)


if __name__ == "__main__":
    main()
