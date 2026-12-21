"""Piezas falsas para probar el servicio sin Mercado Libre, sin Nextcloud y sin Telegram."""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # la carpeta del add-on: `import ventas`

from ventas.config import Config, Lugar  # noqa: E402
from ventas.estado import Estado  # noqa: E402
from ventas.mercadolibre import ErrorMl, SinAutorizacion  # noqa: E402
from ventas.nextcloud import AccesoNegado, FaltaCarpeta, YaExiste  # noqa: E402
from ventas.servicio import Servicio  # noqa: E402

ZONA = ZoneInfo("America/Mexico_City")
PDF = b"%PDF-1.7\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
TITULO = "Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco"


def orden(numero, envio=None, titulo=TITULO, cantidad=1, status="paid", fecha="2026-12-21T10:00:00.000-06:00",
          sku="PRKPP2.5X10X5-3PK", comprador=("Ana", "Ruiz"), total=159.0):
    """Una orden como la devuelve /orders/search."""
    return {"id": numero, "status": status, "date_created": fecha, "total_amount": total,
            "order_items": [{"item": {"id": "MLM3855757301", "title": titulo, "seller_sku": sku},
                             "quantity": cantidad, "unit_price": total}],
            "buyer": {"id": 1, "nickname": "COMPRADOR1", "first_name": comprador[0], "last_name": comprador[1]},
            "shipping": {"id": envio} if envio else {}}


def envio(status="ready_to_ship", substatus="ready_to_print", tipo="cross_docking",
          limite="2026-12-22T00:00:00.000-06:00"):
    """Un envío como lo devuelve /shipments/… con x-format-new."""
    return {"id": 1, "status": status, "substatus": substatus, "logistic": {"mode": "me2", "type": tipo},
            "lead_time": {"estimated_handling_limit": {"date": limite}}}


class MLFalso:
    def __init__(self):
        self.ordenes = []
        self.envios = {}         # número de envío -> envío
        self.etiquetas = {}      # número de envío -> bytes o una excepción (lo de siempre: PDF)
        self.autorizado = True
        self.sin_autorizacion = False
        self.caido = None
        self.bajadas = []
        self.canjes = []

    def _revisar(self):
        if self.sin_autorizacion:
            raise SinAutorizacion("invalid_grant")
        if self.caido:
            raise self.caido

    def ventas(self, vendedor, limite=50):
        self._revisar()
        return [dict(o) for o in self.ordenes]

    def envio(self, envio_id):
        self._revisar()
        e = self.envios.get(envio_id)
        if e is None:
            raise ErrorMl("respuesta 404 en /shipments")
        return dict(e)

    def etiqueta(self, envio_id):
        self._revisar()
        self.bajadas.append(envio_id)
        e = self.etiquetas.get(envio_id, PDF)
        if isinstance(e, Exception):
            raise e
        return e

    def yo(self):
        self._revisar()
        return {"id": 99, "nickname": "TIENDA_EJEMPLO"}

    def canjear(self, codigo, verificador=None):
        self.canjes.append((codigo, verificador))
        self.autorizado = True


class NextcloudFalso:
    """Como el Nextcloud del usuario del add-on: solo ve la carpeta compartida «Imprimir»."""

    def __init__(self):
        self.carpetas = {"Imprimir": {}}
        self.caido = None
        self.rechaza = False

    def existe(self, carpeta):
        if self.caido:
            raise self.caido
        return carpeta in self.carpetas

    def subir(self, carpeta, nombre, datos, tipo="application/pdf"):
        assert "/" not in nombre and "\\" not in nombre, f"nombre con diagonal: {nombre!r}"
        if self.rechaza:
            raise AccesoNegado("Nextcloud rechazó usuario o contraseña (401)")
        if self.caido:
            raise self.caido
        c = self.carpetas.get(carpeta)
        if c is None:
            raise FaltaCarpeta(f"no encuentro la carpeta «{carpeta}» en Nextcloud")
        if nombre in c:
            raise YaExiste("ya hay un archivo con ese nombre")
        c[nombre] = bytes(datos)

    def archivos(self, carpeta="Imprimir"):
        return sorted(self.carpetas.get(carpeta) or {})


class TelegramFalso:
    def __init__(self):
        self.enviados = []       # (texto, sonido, siempre)

    def enviar(self, texto, sonido=False, siempre=False):
        self.enviados.append((texto, sonido, siempre))
        return True

    def reintentar(self):
        pass

    @property
    def textos(self):
        return [t for t, _, _ in self.enviados]


@pytest.fixture
def mundo(tmp_path):
    class Mundo:
        pass

    m = Mundo()
    m.ahora = datetime(2026, 12, 21, 12, 0, tzinfo=ZONA).timestamp()
    m.cfg = Config(app_id="1234567890123456", clave_secreta="secreto", redirect_uri="https://ejemplo.com/ml",
                   lugar=Lugar(123456789), nextcloud={"url": "https://nube.ejemplo.com"}, zona=ZONA)
    m.ml, m.nc, m.tg = MLFalso(), NextcloudFalso(), TelegramFalso()
    m.estado = Estado(str(tmp_path / "estado.json"))
    m.estado.d["ml"]["user_id"] = 99

    def servicio(simular=False, nc=True):
        return Servicio(m.cfg, m.estado, m.ml, m.nc if nc else None, m.tg, simular=simular, reloj=lambda: m.ahora)

    def avanzar(minutos):
        m.ahora += minutos * 60

    m.servicio = servicio
    m.avanzar = avanzar
    return m
