"""Arranque como add-on de Home Assistant: lee las opciones (/data/options.json), arma la configuración y corre el
servicio según `modo`. Las opciones de un solo uso (ml_autorizacion y el modo probar) se regresan solas por la API
del Supervisor, para que un reinicio no las repita."""
import json
import logging
import os
import re
import signal
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from . import __version__
from .config import Config, ErrorConfig, leer_lugar
from .estado import Estado
from .mercadolibre import ErrorMl, MercadoLibre
from .nextcloud import Nextcloud
from .servicio import Servicio
from .telegram import Telegram
from .textos import opciones_impresion

log = logging.getLogger("ventas")

OPCIONES = Path(os.environ.get("ADDON_OPTIONS", "/data/options.json"))
ESTADO = os.environ.get("ESTADO", "/data/estado.json")
SUPERVISOR = os.environ.get("SUPERVISOR_URL", "http://supervisor").rstrip("/")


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
    return Config(app_id=app_id, clave_secreta=clave, redirect_uri=redirect, pkce=bool(o.get("ml_pkce", True)),
                  lugar=lugar, sonido=bool(o.get("sonido", True)), nextcloud=nextcloud, nc_carpeta=carpeta,
                  etiqueta_opciones=opciones_impresion(o.get("etiqueta_opciones") or ""),
                  revisar_cada_min=min(max(cada, 1), 60), zona=zona)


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


def describir(cfg):
    log.info("Telegram: %s.", f"chat {cfg.lugar}" if cfg.lugar else "sin chat (los avisos solo quedan en el registro)")
    if cfg.nextcloud:
        log.info("Etiquetas: a la carpeta «%s» de Nextcloud, con [%s].", cfg.nc_carpeta, cfg.etiqueta_opciones or "-")
    else:
        log.info("Etiquetas: sin Nextcloud (solo avisos de venta).")
    log.info("Revisa tus ventas cada %d min. PKCE: %s.", cfg.revisar_cada_min, "sí" if cfg.pkce else "no")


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
    tg = Telegram(f"{SUPERVISOR}/core", os.environ.get("SUPERVISOR_TOKEN", ""), cfg.lugar, est, simular=simular)
    ml = MercadoLibre(cfg.app_id, cfg.clave_secreta, cfg.redirect_uri, est.d["ml"], est.guardar)
    srv = Servicio(cfg, est, ml, nc, tg, simular=simular)
    log.info("Add-on Ventas Mercado Libre %s. Modo: %s.", __version__, modo)
    describir(cfg)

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
        log.info("Simulación: revisa tus ventas y escribe aquí qué avisaría y qué etiqueta dejaría, sin mandar nada ni "
                 "dejar archivos. Para que trabaje de verdad, pon modo = normal y reinicia el add-on.")
    while True:
        try:
            srv.ciclo()
        except Exception as e:  # noqa: BLE001
            log.exception("Falló una vuelta (sigo en la próxima): %s", e)
        time.sleep(cfg.revisar_cada_min * 60)


if __name__ == "__main__":
    main()
