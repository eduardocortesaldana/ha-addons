"""Piezas falsas para probar el servicio sin Gmail, sin Nextcloud y sin el portal."""
import email
import email.policy
import sys
from datetime import datetime
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # la carpeta del add-on: `import estados`

from estados import addon, config, correo  # noqa: E402
from estados.avisos import Notificador  # noqa: E402
from estados.estado import Estado  # noqa: E402
from estados.servicio import Servicio  # noqa: E402

LIGA = "https://miecu.hey.inc/#/TOKENDEPRUEBA%3D?hey=1"


def correo_hey(periodo="[10/2026]", titular="EMPRESA EJEMPLO S.A. DE C.V.", liga=LIGA, de="noreply@hey.inc",
               auth="mx.google.com; dkim=pass header.i=@hey.inc header.s=s1 header.b=x; "
                    "spf=pass (ok) smtp.mailfrom=bounce@hey.inc; dmarc=pass (p=REJECT) header.from=hey.inc",
               fecha="Sun, 1 Nov 2026 10:37:00 -0600", extra_html=""):
    cab = f"Authentication-Results: {auth}\r\n" if auth else ""
    cuerpo = (f"<html><body><h2>Hey, {titular}</h2><p>Te enviamos el Estado de Cuenta digital.</p>"
              f'<a href="{liga}">Revisar mi Estado de Cuenta</a>{extra_html}</body></html>')
    raw = (cab + f"From: {de}\r\nTo: yo@gmail.com\r\nDate: {fecha}\r\nSubject: Estado de Cuenta {periodo}\r\n"
           "MIME-Version: 1.0\r\nContent-Type: text/html; charset=utf-8\r\n\r\n" + cuerpo + "\r\n").encode()
    return email.message_from_bytes(raw, policy=email.policy.default)


class NextcloudFalso:
    def __init__(self):
        self.carpetas = {}   # carpeta -> {nombre: bytes}

    def listar(self, carpeta):
        c = self.carpetas.get(carpeta.strip("/"))
        if c is None:
            return None
        return {n: {"etag": str(hash(d)), "modificado": 0.0} for n, d in c.items()}

    def asegurar_carpeta(self, carpeta):
        self.carpetas.setdefault(carpeta.strip("/"), {})

    def subir(self, carpeta, nombre, datos, tipo="application/pdf"):
        c = self.carpetas.setdefault(carpeta.strip("/"), {})
        if nombre in c:
            raise RuntimeError(f'Ya existe "{nombre}" en "{carpeta}"; no lo sobrescribo.')
        c[nombre] = datos

    def descargar(self, carpeta, nombre):
        return self.carpetas[carpeta.strip("/")][nombre]

    def mover(self, carpeta, origen, destino):
        c = self.carpetas[carpeta.strip("/")]
        c[destino] = c.pop(origen)

    def borrar(self, carpeta, nombre):
        del self.carpetas[carpeta.strip("/")][nombre]


class LectorFalso:
    """Sustituye a correo.Lector: los correos viven en BUZONES[id] = {uid: msg}."""
    BUZONES = {}

    def __init__(self, buzon):
        self.buzon = buzon
        self.uidvalidity = 1
        self.correos = self.BUZONES.get(buzon.id, {})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def ultimo_uid(self):
        return max(self.correos, default=0)

    def buscar(self, remitente, desde_uid=None, desde_fecha=None):
        return sorted(u for u, m in self.correos.items()
                      if correo.remitente_coincide(remitente, m) and (not desde_uid or u >= desde_uid))

    def traer(self, uid):
        return self.correos.get(uid)


class AvisosFalsos(Notificador):
    def __init__(self):
        self.enviados = []
        self.simular = False
        self.activo = True

    def enviar(self, texto):
        self.enviados.append(texto)
        return True

    def reintentar(self):
        pass


OPCIONES_HEY = {
    "modo": "normal", "imap_servidor": "imap.titan.email", "imap_puerto": 993, "imap_usuario": "admin@ejemplo.com",
    "imap_clave": "x", "imap_carpeta": "Bancos/BBVA", "nc_url": "https://nube.ejemplo", "nc_usuario": "servicio",
    "nc_clave": "x", "nc_carpeta": "Empresa - Estados de cuenta/BBVA Maestra PyME", "bbva_nombre": "BBVA Maestra PyME",
    "bbva_archivo": "{anio}-{mes} BBVA Maestra PyME.pdf", "bbva_pdf_clave": "", "bbva_remitente": "bbva.mx",
    "avisos_servicio": "telegram_bot.send_message", "avisos_entidad": "notify.casa", "avisos_tema": 11,
    "recordatorio_desde_dia": 5, "recordatorio_cada_dias": 2, "revisar_cada_min": 10,
    "zona_horaria": "America/Mexico_City", "empezar_de_cero": False, "releer_todo": False,
    "hey_activo": True, "gmail_usuario": "yo@gmail.com", "gmail_clave": "clave-gmail", "hey_remitente": "hey.inc",
    "hey_empresa_titular": "EMPRESA EJEMPLO S.A. DE C.V.", "hey_empresa_cuenta": "123456789012", "hey_empresa_dato2": "55555",
    "hey_empresa_carpeta_correo": "Bancos/Hey Empresa/Estados de cuenta",
    "hey_empresa_nc_carpeta": "Empresa - Estados de cuenta/Hey", "hey_empresa_archivo": "{anio}-{mes} Hey Empresa.pdf",
    "hey_personal_titular": "PERSONA EJEMPLO", "hey_personal_cuenta": "210987654321", "hey_personal_dato2": "01/01/1990",
    "hey_personal_carpeta_correo": "Bancos/Hey Personal/Estados de cuenta",
    "hey_personal_nc_carpeta": "Personal - Estados de cuenta/Hey", "hey_personal_archivo": "{anio}-{mes} Hey Personal.pdf",
    "hey_xml": True, "hey_recordatorio_desde_dia": 10, "hey_recordatorio_cada_dias": 2, "hey_dias_reintento": 2,
    "hey_fotos_diagnostico": False, "hey_tarjeta_activo": True, "hey_tarjeta_nombre": "Hey Tarjeta de crédito",
    "hey_tarjeta_nc_carpeta": "Personal - Estados de cuenta/Hey Tarjeta", "hey_tarjeta_archivo": "{anio}-{mes} Hey Tarjeta.pdf",
    "hey_tarjeta_pdf_periodo": "",   # vacío: la regla incorporada
}


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """La configuración que el add-on generaría con las opciones de arriba."""
    ruta = tmp_path / "bancos.yml"
    ruta.write_text(yaml.safe_dump(addon.armar_bancos_yml(OPCIONES_HEY), allow_unicode=True), encoding="utf-8")
    for k, v in {"NC_URL": "https://nube.ejemplo", "NC_USER": "servicio", "NC_APP_PASSWORD": "x", "NC_CERT_SHA256": "",
                 "IMAP_CLAVE": "x", "GMAIL_CLAVE": "clave-gmail", "HEY_EMPRESA_CUENTA": "123456789012",
                 "HEY_EMPRESA_DATO2": "55555", "HEY_PERSONAL_CUENTA": "210987654321", "HEY_PERSONAL_DATO2": "01/01/1990",
                 "HA_TOKEN": "t", "BBVA_PDF_CLAVE": ""}.items():
        monkeypatch.setenv(k, v)
    return config.cargar(str(ruta))


@pytest.fixture
def mundo(cfg, tmp_path, monkeypatch):
    """Servicio con Nextcloud, correo, avisos y portal falsos. `mundo.portal` es la lista de respuestas del portal:
    cada elemento es una lista de archivos [(nombre, bytes, tipo)] o una excepción."""
    monkeypatch.setattr(correo, "Lector", LectorFalso)
    LectorFalso.BUZONES.clear()
    nc = NextcloudFalso()
    for b in cfg.bancos:
        nc.asegurar_carpeta(b.carpeta)
    est = Estado(str(tmp_path / "estado.json"))
    av = AvisosFalsos()

    class Mundo:
        pass

    m = Mundo()
    m.cfg, m.nc, m.estado, m.avisos = cfg, nc, est, av
    m.portal = []        # respuestas que dará el portal, en orden
    m.llamadas = []      # (liga, cuenta, dato2) de cada descarga pedida
    m.ahora = datetime(2026, 11, 2, 12, 0, tzinfo=cfg.zona)

    def bajar(liga, cuenta, dato2, **kw):
        m.llamadas.append((liga, cuenta, dato2))
        r = m.portal.pop(0) if m.portal else [("estado.pdf", b"%PDF-1.4 falso", "PDF")]
        if isinstance(r, Exception):
            raise r
        return r, 1

    def servicio(simular=False):
        srv = Servicio(cfg, est, nc, av, simular=simular, ahora=m.ahora, bajar_portal=bajar,
                       diagnosticos=str(tmp_path / "diag"))
        return srv

    m.servicio = servicio
    m.banco = {b.id: b for b in cfg.bancos}
    return m
