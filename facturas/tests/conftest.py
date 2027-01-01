"""Piezas falsas para probar el servicio sin correo, sin Nextcloud, sin SAT y sin Telegram."""
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # la carpeta del add-on: `import facturas`
sys.path.insert(0, str(Path(__file__).resolve().parent))       # muestras

from facturas.config import Buzon, Config, Duenio  # noqa: E402
from facturas.estado import Estado  # noqa: E402
from facturas.nextcloud import FaltaCarpeta  # noqa: E402
from facturas.sat import EstadoSat  # noqa: E402
from facturas.servicio import Servicio  # noqa: E402
from muestras import RFC_EMPRESA, RFC_PERSONAL  # noqa: E402

ZONA = ZoneInfo("America/Mexico_City")
LALO = "6923595163"


class NextcloudFalso:
    """Como el Nextcloud del usuario del add-on: solo existen las carpetas compartidas de los dueños y lo que se
    cree por debajo de ellas. `caido` (una excepción) hace fallar todo, como un Nextcloud que no responde."""

    def __init__(self, raices=("Empresa - Facturas", "Personal - Facturas")):
        self.carpetas = {r: {} for r in raices}     # carpeta -> {nombre: [bytes, modificado]}
        self.llamadas = []
        self.caido = None

    def _c(self, carpeta):
        if self.caido:
            raise self.caido
        return carpeta.strip("/")

    def listar(self, carpeta):
        c = self.carpetas.get(self._c(carpeta))
        if c is None:
            return None
        return {n: {"etag": str(hash(d)), "modificado": m, "tamano": len(d)} for n, (d, m) in c.items()}

    def existe(self, carpeta):
        return self._c(carpeta) in self.carpetas

    def subcarpetas(self, carpeta=""):
        base = self._c(carpeta)
        return sorted({k[len(base) + 1 if base else 0:].split("/")[0] for k in self.carpetas
                       if (k.startswith(base + "/") if base else True)})

    def asegurar_carpeta(self, carpeta, base):
        partes, partes_base = self._c(carpeta).split("/"), self._c(base).split("/")
        assert partes[:len(partes_base)] == partes_base, f"«{carpeta}» no está dentro de «{base}»"
        if "/".join(partes_base) not in self.carpetas:
            raise FaltaCarpeta(f"No encuentro la carpeta «{base}» en Nextcloud y no la creo")
        for i in range(len(partes_base) + 1, len(partes) + 1):
            self.carpetas.setdefault("/".join(partes[:i]), {})

    def quitar(self, carpeta):
        """Quita una carpeta con todo lo de adentro (como dejar de compartirla); devuelve lo quitado."""
        c = self._c(carpeta)
        quitadas = {k: v for k, v in self.carpetas.items() if k == c or k.startswith(c + "/")}
        for k in quitadas:
            del self.carpetas[k]
        return quitadas

    def _crear(self, carpeta):
        partes = self._c(carpeta).split("/")
        for i in range(1, len(partes) + 1):
            self.carpetas.setdefault("/".join(partes[:i]), {})

    def subir(self, carpeta, nombre, datos, tipo="application/octet-stream", sobrescribir=False):
        assert "/" not in nombre and "\\" not in nombre, f"nombre con diagonal: {nombre!r}"
        if self._c(carpeta) not in self.carpetas:
            raise RuntimeError(f"Error 409 al subir: no existe la carpeta «{carpeta}»")   # WebDAV no crea carpetas
        c = self.carpetas[self._c(carpeta)]
        if nombre in c and not sobrescribir:
            raise RuntimeError(f'Ya existe "{nombre}" en "{carpeta}"; no lo sobrescribo.')
        c[nombre] = [bytes(datos), 0.0]
        self.llamadas.append(("subir", self._c(carpeta), nombre))

    def descargar(self, carpeta, nombre):
        return self.carpetas[self._c(carpeta)][nombre][0]

    def mover(self, carpeta, nombre, carpeta_destino, nombre_destino=None):
        origen = self.carpetas[self._c(carpeta)]
        destino = self.carpetas.setdefault(self._c(carpeta_destino), {})
        nombre_destino = nombre_destino or nombre
        if nombre_destino in destino:
            raise RuntimeError("ya existe")
        if nombre not in origen:
            raise RuntimeError("no existe")
        destino[nombre_destino] = origen.pop(nombre)

    def poner(self, carpeta, nombre, datos, modificado=0.0):
        self._crear(carpeta)
        self.carpetas[self._c(carpeta)][nombre] = [datos, modificado]

    def archivos(self, carpeta):
        return sorted((self.carpetas.get(self._c(carpeta)) or {}).keys())


class LectorFalso:
    """Los correos viven en BUZONES[usuario][carpeta] = {uid: msg}."""
    BUZONES = {}

    def __init__(self, buzon):
        self.buzon = buzon
        self.carpeta = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def carpetas(self):
        todas = list(self.BUZONES.get(self.buzon.usuario, {}))
        if self.buzon.carpetas:
            todas = [c for c in todas if c in self.buzon.carpetas]
        return [(c, c) for c in todas]

    def abrir(self, crudo):
        self.carpeta = self.BUZONES[self.buzon.usuario][crudo]
        return 1, max(self.carpeta, default=0) + 1

    def buscar(self, desde_uid=None, desde_fecha=None):
        return sorted(u for u in self.carpeta if not desde_uid or u >= desde_uid)

    def traer(self, uid):
        return self.carpeta.get(uid)


class AvisosFalsos:
    def __init__(self):
        self.enviados = []      # (texto, botones)
        self.respuestas = []    # (callback_id, texto)
        self.ediciones = []     # (chat_id, message_id, texto)
        self.eventos = []       # (tipo, datos)
        self.simular = False

    def enviar(self, texto, botones=None):
        self.enviados.append((texto, botones))
        return True

    def reintentar(self):
        pass

    def evento(self, tipo, datos):
        self.eventos.append((tipo, datos))
        return True

    def responder_boton(self, callback_id, texto):
        self.respuestas.append((callback_id, texto))

    def editar(self, chat_id, message_id, texto):
        self.ediciones.append((chat_id, message_id, texto))

    @property
    def textos(self):
        return [t for t, _ in self.enviados]


class SatFalso:
    def __init__(self):
        self.respuestas = {}    # uuid -> EstadoSat (o lista de EstadoSat, una por consulta)
        self.consultas = []

    def consultar(self, f):
        self.consultas.append(f.uuid)
        r = self.respuestas.get(f.uuid, EstadoSat("vigente", estado="Vigente", detalle="S - Comprobante obtenido"))
        if isinstance(r, list):
            return r.pop(0) if len(r) > 1 else r[0]
        return r


@pytest.fixture
def mundo(tmp_path):
    LectorFalso.BUZONES.clear()
    cfg = Config(
        buzones=[Buzon("imap.ejemplo", 993, "invoice@ejemplo.mx", "x", []),
                 Buzon("imap.ejemplo", 993, "admin@ejemplo.mx", "x", [])],
        duenios={"empresa": Duenio("empresa", "Empresa Ejemplo", RFC_EMPRESA, "Empresa - Facturas"),
                 "personal": Duenio("personal", "Personal", RFC_PERSONAL, "Personal - Facturas")},
        nextcloud={}, avisos={}, usuarios_permitidos={LALO}, zona=ZONA, historial_desde=date(2023, 9, 1))

    class Mundo:
        pass

    m = Mundo()
    m.cfg, m.nc, m.avisos, m.sat = cfg, NextcloudFalso(), AvisosFalsos(), SatFalso()
    m.estado = Estado(str(tmp_path / "estado.json"))
    m.ahora = datetime(2026, 12, 2, 12, 0, tzinfo=ZONA)
    m.buzones = LectorFalso.BUZONES

    def servicio(simular=False):
        return Servicio(cfg, m.estado, m.nc, m.avisos, sat=m.sat, simular=simular, ahora=m.ahora, lector=LectorFalso)

    def llegar(uid, msg, usuario="invoice@ejemplo.mx", carpeta="INBOX"):
        m.buzones.setdefault(usuario, {}).setdefault(carpeta, {})[uid] = msg

    m.servicio = servicio
    m.llegar = llegar
    return m
