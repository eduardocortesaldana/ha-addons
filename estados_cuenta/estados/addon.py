"""Arranque como add-on de Home Assistant.

Lee las opciones del add-on (/data/options.json), arma con ellas el bancos.yml que usa el servicio,
pasa las contraseñas como variables de entorno y corre el servicio según la opción `modo`.
Las opciones de un solo uso (probar-correo, probar-avisos, huella, empezar_de_cero, releer_todo)
se regresan solas a su valor normal por la API del Supervisor, para que un reinicio no las repita.
"""
import json
import logging
import os
import sys
import urllib.request
from pathlib import Path

import yaml

from . import __main__ as principal
from . import nextcloud

log = logging.getLogger("estados-cuenta")

OPCIONES = Path(os.environ.get("ADDON_OPTIONS", "/data/options.json"))
CARPETA_CONFIG = Path(os.environ.get("ADDON_CONFIG_DIR", "/config"))
SUPERVISOR = os.environ.get("SUPERVISOR_URL", "http://supervisor").rstrip("/")

REGLA_PDF_BBVA = r"Periodo\s+DEL\s+\d{2}/\d{2}/\d{4}\s+AL\s+\d{2}/(?P<mes>\d{2})/(?P<anio>\d{4})"
OBLIGATORIAS = ("imap_servidor", "imap_usuario", "imap_clave", "nc_url", "nc_usuario", "nc_clave",
                "nc_carpeta", "imap_carpeta")

# Hey: el estado viene como liga al portal; el correo lo manda hey.inc y Gmail lo verifica con alguno de estos
ASUNTO_HEY = r"Estado de Cuenta\s*[\[(]\s*(?P<mes>\d{1,2})\s*/\s*(?P<anio>\d{4})\s*[\])]"
DOMINIOS_HEY = ["hey.inc", "heybanco.com", "banregio.com"]
PORTAL_HEY = "miecu.hey.inc"
# Estado de la tarjeta de crédito Hey: «Periodo: 26-oct-2026 al 25-nov-2026» -> el mes del corte (2026-11)
REGLA_PDF_HEY_TARJETA = (r"Periodo:?\s*\d{1,2}[-/ .](?:[A-Za-zÁÉÍÓÚáéíóú]{3,10}|\d{1,2})\.?[-/ .]\d{4}\s+al\s+"
                         r"\d{1,2}[-/ .](?P<mes>[A-Za-zÁÉÍÓÚáéíóú]{3,10}|\d{1,2})\.?[-/ .](?P<anio>\d{4})")
CUENTAS_HEY = (("empresa", "Hey Empresa"), ("personal", "Hey Personal"))


def _texto(o, clave, por_omision=""):
    v = o.get(clave)
    return str(v).strip() if v is not None and str(v).strip() else por_omision


def cuentas_hey(o):
    """Las cuentas de Hey activas: las que tienen titular, con hey_activo encendido."""
    if not o.get("hey_activo"):
        return []
    return [(c, etiqueta) for c, etiqueta in CUENTAS_HEY if _texto(o, f"hey_{c}_titular")]


def leer_opciones():
    try:
        o = json.loads(OPCIONES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit(f"No encontré las opciones del add-on en {OPCIONES}.")
    if str(o.get("modo") or "") == "huella":
        obligatorias = ["nc_url"]  # para sacar la huella solo hace falta la dirección de Nextcloud
    else:
        obligatorias = list(OBLIGATORIAS)
        if o.get("hey_activo"):
            obligatorias += ["gmail_usuario", "gmail_clave"]
            for c, _ in cuentas_hey(o):
                obligatorias += [f"hey_{c}_cuenta", f"hey_{c}_dato2", f"hey_{c}_carpeta_correo", f"hey_{c}_nc_carpeta"]
            if not cuentas_hey(o):
                sys.exit("hey_activo está encendido pero ninguna cuenta tiene titular "
                         "(hey_empresa_titular / hey_personal_titular).")
        if o.get("hey_tarjeta_activo"):
            obligatorias += ["hey_tarjeta_nc_carpeta"]
    faltan = [k for k in obligatorias if not str(o.get(k, "") or "").strip()]
    if faltan:
        sys.exit("Faltan opciones: " + ", ".join(faltan)
                 + ". Llénalas en la pestaña Configuración del add-on y vuelve a iniciarlo.")
    return o


def datos_aviso(o):
    """Campos extra del servicio de aviso: la entidad del chat de Telegram y, si hay, el tema del grupo."""
    d = {}
    if str(o.get("avisos_entidad") or "").strip():
        d["entity_id"] = str(o["avisos_entidad"]).strip()
    try:
        tema = int(o.get("avisos_tema") or 0)
    except (TypeError, ValueError):
        tema = 0
    if tema > 0:
        d["message_thread_id"] = tema
    return d


def armar_bancos_yml(o):
    """El bancos.yml del servicio, generado a partir de las opciones (sin contraseñas)."""
    buzones = {"principal": {"servidor": o["imap_servidor"], "puerto": int(o.get("imap_puerto") or 993),
                             "usuario": o["imap_usuario"], "clave_env": "IMAP_CLAVE",
                             "carpeta": o["imap_carpeta"]}}
    bancos = {"bbva": {
        "activo": True,
        "nombre": o.get("bbva_nombre") or "BBVA",
        "carpeta": o["nc_carpeta"],
        "archivo": o.get("bbva_archivo") or "{anio}-{mes} BBVA.pdf",
        "pdf": {"contiene": "BBVA", "periodo": REGLA_PDF_BBVA, "clave_env": "BBVA_PDF_CLAVE"},
        "correo": {"buzon": "principal", "remitente": o.get("bbva_remitente") or "bbva.mx",
                   "asunto": r"Atenci[oó]n a Clientes BBVA", "texto": "te compartimos el estado de cuenta",
                   "guardar_adjunto": True},
        "recordatorio": {"desde_dia": int(o.get("recordatorio_desde_dia") or 5),
                         "cada_dias": int(o.get("recordatorio_cada_dias") or 2)},
    }}
    recordatorio_hey = {"desde_dia": int(o.get("hey_recordatorio_desde_dia") or 10),
                        "cada_dias": int(o.get("hey_recordatorio_cada_dias") or 2)}
    for c, etiqueta in cuentas_hey(o):
        buzones[f"gmail_{c}"] = {"servidor": "imap.gmail.com", "puerto": 993, "usuario": _texto(o, "gmail_usuario"),
                                 "clave_env": "GMAIL_CLAVE", "carpeta": _texto(o, f"hey_{c}_carpeta_correo")}
        bancos[f"hey_{c}"] = {
            "activo": True,
            "nombre": etiqueta,
            "carpeta": _texto(o, f"hey_{c}_nc_carpeta"),
            "archivo": _texto(o, f"hey_{c}_archivo", "{anio}-{mes} " + etiqueta + ".pdf"),
            "correo": {"buzon": f"gmail_{c}", "remitente": _texto(o, "hey_remitente", "hey.inc"),
                       "asunto": ASUNTO_HEY, "guardar_adjunto": False,
                       "titular": _texto(o, f"hey_{c}_titular"), "autenticado": list(DOMINIOS_HEY)},
            "portal": {"tipo": "hey", "host": PORTAL_HEY, "cuenta_env": f"HEY_{c.upper()}_CUENTA",
                       "dato2_env": f"HEY_{c.upper()}_DATO2", "xml": bool(o.get("hey_xml", True)),
                       "dias_reintento": int(o.get("hey_dias_reintento") if o.get("hey_dias_reintento") is not None else 5)},
            "recordatorio": dict(recordatorio_hey),
        }
    if o.get("hey_tarjeta_activo"):
        ficha = {
            "activo": True,
            "nombre": _texto(o, "hey_tarjeta_nombre", "Hey Tarjeta de crédito"),
            "carpeta": _texto(o, "hey_tarjeta_nc_carpeta"),
            "archivo": _texto(o, "hey_tarjeta_archivo", "{anio}-{mes} Hey Tarjeta.pdf"),
            "recordatorio": dict(recordatorio_hey),
        }
        regla = _texto(o, "hey_tarjeta_pdf_periodo", REGLA_PDF_HEY_TARJETA)
        if regla != "-":   # «-» apaga el renombrado
            ficha["pdf"] = {"periodo": regla}
        bancos["hey_tarjeta"] = ficha
    return {
        "zona_horaria": o.get("zona_horaria") or "America/Mexico_City",
        "revisar_cada_min": int(o.get("revisar_cada_min") or 10),
        "recordatorios_entre": [10, 21],
        "avisos": {"tipo": "home_assistant", "url": f"{SUPERVISOR}/core",
                   "servicio": o.get("avisos_servicio") or "telegram_bot.send_message",
                   "datos": datos_aviso(o)},
        "buzones": buzones,
        "bancos": bancos,
    }


def preparar_entorno(o):
    CARPETA_CONFIG.mkdir(parents=True, exist_ok=True)
    ruta = CARPETA_CONFIG / "bancos.yml"
    texto = ("# Generado por el add-on a partir de sus opciones. Los cambios se hacen en la pestaña\n"
             "# Configuración del add-on; este archivo se vuelve a escribir en cada arranque.\n"
             + yaml.safe_dump(armar_bancos_yml(o), allow_unicode=True, sort_keys=False))
    ruta.write_text(texto, encoding="utf-8")
    os.environ.update({
        "CONFIG": str(ruta),
        "ESTADO": os.environ.get("ESTADO", "/data/estado.json"),
        "NC_URL": str(o["nc_url"]).strip(),
        "NC_USER": str(o["nc_usuario"]).strip(),
        "NC_APP_PASSWORD": str(o["nc_clave"]),
        "NC_CERT_SHA256": str(o.get("nc_huella_sha256") or "").strip(),
        "IMAP_CLAVE": str(o["imap_clave"]),
        "BBVA_PDF_CLAVE": str(o.get("bbva_pdf_clave") or ""),
        "HA_TOKEN": os.environ.get("SUPERVISOR_TOKEN", ""),
        "GMAIL_CLAVE": str(o.get("gmail_clave") or ""),
        "HEY_EMPRESA_CUENTA": _texto(o, "hey_empresa_cuenta"),
        "HEY_EMPRESA_DATO2": _texto(o, "hey_empresa_dato2"),
        "HEY_PERSONAL_CUENTA": _texto(o, "hey_personal_cuenta"),
        "HEY_PERSONAL_DATO2": _texto(o, "hey_personal_dato2"),
        "DIAGNOSTICOS": str(CARPETA_CONFIG / "diagnosticos"),
        "PORTAL_FOTOS": "1" if o.get("hey_fotos_diagnostico") else "",
    })


def guardar_opciones(o):
    """Regresa a su valor normal las opciones de un solo uso, por la API del Supervisor."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log.warning("Sin SUPERVISOR_TOKEN: no puedo regresar las opciones de un solo uso; cámbialas a mano.")
        return False
    req = urllib.request.Request(f"{SUPERVISOR}/addons/self/options", method="POST",
                                 data=json.dumps({"options": o}).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("No pude regresar las opciones de un solo uso (%s). Cámbialas a mano en Configuración: "
                    "modo = simular o normal, empezar_de_cero = false, releer_todo = false.", e)
        return False


def correr_una_vez(args):
    """Corre una opción de prueba del servicio y no deja que un error tire el add-on."""
    try:
        principal.main(args)
    except SystemExit as e:
        if e.code not in (None, 0):
            log.error("%s", e.code)
    except Exception as e:  # noqa: BLE001
        log.error("Falló la prueba %s: %s", " ".join(args), e)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    o = leer_opciones()
    modo = str(o.get("modo") or "simular")
    if modo == "huella":
        try:
            h = nextcloud.huella_servidor(str(o["nc_url"]).strip())
            log.info("Huella SHA-256 del certificado de Nextcloud: %s", h)
            log.info("Si Nextcloud usa un certificado propio (autofirmado), cópiala en la opción nc_huella_sha256. "
                     "Si usa un certificado válido (por ejemplo de Let's Encrypt), deja nc_huella_sha256 vacía: "
                     "se verifica como en un navegador y no hay que actualizarla en cada renovación. "
                     "Luego llena lo que falte y vuelve a iniciar el add-on.")
        except Exception as e:  # noqa: BLE001
            log.error("No pude leer el certificado de %s: %s", o["nc_url"], e)
        guardar_opciones({**o, "modo": "simular"})
        return
    preparar_entorno(o)
    log.info("Add-on estados-cuenta. Modo: %s. Buzón: %s, carpeta «%s». Nextcloud: %s como %s, carpeta «%s».",
             modo, o["imap_usuario"], o["imap_carpeta"], o["nc_url"], o["nc_usuario"], o["nc_carpeta"])
    if cuentas_hey(o):
        log.info("Hey activo: %s; Gmail %s, carpetas %s.",
                 ", ".join(f"{e} → «{_texto(o, f'hey_{c}_nc_carpeta')}»" for c, e in cuentas_hey(o)),
                 _texto(o, "gmail_usuario"),
                 ", ".join(f"«{_texto(o, f'hey_{c}_carpeta_correo')}»" for c, _ in cuentas_hey(o)))
    elif o.get("hey_activo"):
        log.info("Hey: hey_activo está encendido pero sin cuentas con titular; sigo solo con BBVA.")

    cambios = {}
    banderas = []
    if o.get("empezar_de_cero"):
        banderas.append("--desde-cero")
        cambios["empezar_de_cero"] = False
    if o.get("releer_todo"):
        banderas.append("--releer")
        cambios["releer_todo"] = False

    if modo == "probar-avisos":
        correr_una_vez(["--probar-avisos"])
        cambios["modo"] = modo = "simular"
    elif modo == "probar-correo":
        correr_una_vez(["--probar-correo", "60"])
        cambios["modo"] = modo = "simular"
    elif modo == "probar-hey":
        if cuentas_hey(o):
            correr_una_vez(["--probar-hey"])
        else:
            log.error("probar-hey: enciende hey_activo y pon el titular de al menos una cuenta.")
        cambios["modo"] = modo = "simular"

    if cambios:
        guardar_opciones({**o, **cambios})

    if modo == "simular":
        log.info("Simulación: muestra qué haría, sin guardar nada ni avisar, y no recuerda nada entre reinicios. "
                 "Para que trabaje de verdad, pon modo = normal y reinicia el add-on.")
        principal.main(banderas + ["--simular", "--seguir"])
    elif modo == "normal":
        principal.main(banderas)
    else:
        sys.exit(f"Modo desconocido: {modo}")


if __name__ == "__main__":
    main()
