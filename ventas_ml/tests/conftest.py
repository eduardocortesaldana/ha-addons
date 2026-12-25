"""Piezas falsas para probar el servicio sin Mercado Libre, sin Nextcloud y sin Telegram."""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # la carpeta del add-on: `import ventas`

from ventas.config import Config, Lugar  # noqa: E402
from ventas.estado import Estado  # noqa: E402
from ventas.mercadolibre import ErrorMl, SinAutorizacion, SinPermiso  # noqa: E402
from ventas.nextcloud import AccesoNegado, FaltaCarpeta, YaExiste  # noqa: E402
from ventas.servicio import Servicio  # noqa: E402

ZONA = ZoneInfo("America/Mexico_City")
PDF = b"%PDF-1.7\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
TITULO = "Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco"


def orden(numero, envio=None, titulo=TITULO, cantidad=1, status="paid", fecha="2026-12-21T10:00:00.000-06:00",
          sku="PRKPP2.5X10X5-3PK", comprador=("Ana", "Ruiz"), total=159.0, item="MLM1002", kit=None):
    """Una orden como la devuelve /orders/search. Con kit (el número de la publicación de un kit de Mercado
    Libre), es la orden de uno de los productos de ese kit."""
    renglon = {"item": {"id": item, "title": titulo, "seller_sku": sku}, "quantity": cantidad, "unit_price": total}
    if kit:
        renglon["bundle"] = {"parent_item": {"id": kit, "user_product_id": "MLMU9" + kit[3:]}, "components": None}
    return {"id": numero, "status": status, "date_created": fecha, "total_amount": total,
            "tags": ["pack_order", "paid"] + (["bundle_component"] if kit else []),
            "order_items": [renglon],
            "buyer": {"id": 1, "nickname": "COMPRADOR1", "first_name": comprador[0], "last_name": comprador[1]},
            "shipping": {"id": envio} if envio else {}}


def envio(status="ready_to_ship", substatus="ready_to_print", tipo="cross_docking",
          limite="2026-12-22T00:00:00.000-06:00"):
    """Un envío como lo devuelve /shipments/… con x-format-new."""
    return {"id": 1, "status": status, "substatus": substatus, "logistic": {"mode": "me2", "type": tipo},
            "lead_time": {"estimated_handling_limit": {"date": limite}}}


ENTREGA = {"type": "known_frame", "date": "2026-12-30T00:00:00.000-06:00", "unit": "hour", "shipping": 48,
           "handling": 24, "pay_before": "2026-12-25T00:00:00.000-06:00"}


def envio_sin_limite(status="ready_to_ship", substatus="ready_to_print", tipo="xd_drop_off"):
    """Un envío que no dice hasta cuándo se despacha: sus plazos (lead_time) solo traen el servicio y la entrega al
    comprador. El día límite de despacho hay que pedirlo aparte (/shipments/…/lead_time o /shipments/…/sla)."""
    return {"id": 1, "status": status, "substatus": substatus, "logistic": {"mode": "me2", "type": tipo},
            "lead_time": {"option_id": 7, "shipping_method": {"id": 1, "type": "standard", "deliver_to": "address"},
                          "currency_id": "MXN", "cost": 0, "cost_type": "free", "service_id": 2,
                          "estimated_delivery_time": dict(ENTREGA)}}


def plazos(limite="2026-12-28T00:00:00.000-06:00", liberan=None):
    """Lo que contesta /shipments/…/lead_time: lo del envío más los días límite. liberan: el día en que Mercado
    Libre suelta una etiqueta retenida (buffering)."""
    d = {"option_id": 7, "service_id": 2, "estimated_delivery_time": dict(ENTREGA),
         "estimated_delivery_limit": {"date": "2027-01-04T00:00:00.000-06:00"},
         "estimated_handling_limit": {"date": limite}}
    if liberan:
        d["buffering"] = {"date": liberan}
    return d


def sla(hasta="2026-12-28T23:59:59-06:00"):
    """Lo que contesta /shipments/…/sla."""
    return {"status": "on_time", "service": "drop_off", "expected_date": hasta,
            "last_updated": "2026-12-25T17:35:00Z"}


def publicacion(numero, titulo, cantidad, status="active", sub_status=(), variantes=None, producto=None, kit=None):
    """Una publicación como la devuelve /items/…; variantes: [(id, "Blanco", cantidad), …]. producto: su user
    product (si no se dice, uno propio); kit: los productos que arman un kit de Mercado Libre, [(producto, cuántos),
    …] (con una lista vacía, un kit del que no se sabe qué lleva)."""
    item = {"id": numero, "title": titulo, "available_quantity": cantidad, "status": status,
            "sub_status": list(sub_status), "variations": [], "user_product_id": producto or "MLMU" + numero[3:],
            "tags": ["user_product_listing"]}
    if kit is not None:
        item["tags"].append("bundle")
        if kit:
            item["bundle"] = {"type": "kit", "components": [{"type": "user_product", "user_product_id": up,
                                                              "quantity": n} for up, n in kit]}
    for vid, valor, n in variantes or []:
        item["variations"].append({"id": vid, "available_quantity": n,
                                   "attribute_combinations": [{"name": "Color", "value_name": valor}]})
    return item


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
        self.vistos = []         # los envíos por los que se preguntó, en orden
        self.plazos_de = {}      # número de envío -> sus plazos (/lead_time) o una excepción; sin eso, 404
        self.sla_de = {}         # número de envío -> su plazo de despacho (/sla) o una excepción; sin eso, 404
        self.pedidos = []        # ("plazos" o "sla", número de envío) de cada vez que se preguntó, en orden
        self.items = {}          # número de publicación -> publicación
        self.consultadas = []    # las publicaciones por las que se preguntó, en orden
        self.sin_permiso = False        # la app no tiene el permiso de publicaciones
        self.permiso_al_renovar = False  # …pero un token nuevo ya lo trae
        self.renovaciones = 0

    def _revisar(self):
        if self.sin_autorizacion:
            raise SinAutorizacion("invalid_grant")
        if self.caido:
            raise self.caido

    def _revisar_publicaciones(self):
        self._revisar()
        if self.sin_permiso:
            raise SinPermiso("no deja ver esto: revisa los permisos de la app en Mercado Libre")

    def publicaciones(self, vendedor, maximo=1000):
        self._revisar_publicaciones()
        return list(self.items)

    def publicacion(self, item_id):
        self._revisar_publicaciones()
        self.consultadas.append(item_id)
        return dict(self.items[item_id])

    def renovar(self):
        self._revisar()
        self.renovaciones += 1
        if self.permiso_al_renovar:
            self.sin_permiso = False

    def ventas(self, vendedor, limite=50):
        self._revisar()
        return [dict(o) for o in self.ordenes]

    def envio(self, envio_id):
        self._revisar()
        self.vistos.append(envio_id)
        e = self.envios.get(envio_id)
        if e is None:
            raise ErrorMl("respuesta 404 en /shipments")
        return dict(e)

    def _aparte(self, que, guardado, envio_id):
        self._revisar()
        self.pedidos.append((que, envio_id))
        d = guardado.get(envio_id)
        if d is None:
            raise ErrorMl(f"respuesta 404 en /shipments/{envio_id}/{que}")
        if isinstance(d, Exception):
            raise d
        return dict(d)

    def plazos(self, envio_id):
        return self._aparte("plazos", self.plazos_de, envio_id)

    def sla(self, envio_id):
        return self._aparte("sla", self.sla_de, envio_id)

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
    """Como el bot «Ventas ML»: guarda cada mensaje con su número y lo que se le cambia."""

    def __init__(self, chat=123456789, simular=False):
        self.lugar = Lugar(chat) if chat else None
        self.simular = simular
        self.enviados = []       # (texto, sonido, siempre, botones), en el orden en que se mandaron
        self.mensajes = {}       # número -> {"texto", "botones", "sonido"} tal como se ve ahora
        self.contestados = []    # (callback_id, texto)
        self.otros = []          # (chat, texto): lo que se contestó en otro chat
        self.siguiente = 100
        self.caido = False       # Telegram no contesta

    @property
    def chat(self):
        return self.lugar.chat if self.lugar else None

    @property
    def puede_mandar(self):
        return not self.simular and self.lugar is not None

    def enviar(self, texto, sonido=False, botones=None, siempre=False, guardar=True):
        if (self.simular and not siempre) or self.lugar is None:
            return None
        if self.caido:
            return None
        self.siguiente += 1
        self.enviados.append((texto, sonido, siempre, botones))
        self.mensajes[self.siguiente] = {"texto": texto, "botones": botones, "sonido": sonido}
        return self.siguiente

    def editar(self, numero, texto, botones=None):
        if self.caido or numero not in self.mensajes:
            return False
        self.mensajes[numero].update(texto=texto, botones=botones)
        return True

    def contestar(self, callback_id, texto=""):
        self.contestados.append((callback_id, texto))

    def contestar_a(self, chat, texto, tema=None):
        self.otros.append((chat, texto))

    def reintentar(self):
        pass

    @property
    def textos(self):
        return [t for t, _, _, _ in self.enviados]

    def ultimo(self):
        numero = max(self.mensajes)
        return numero, self.mensajes[numero]

    def boton(self, numero):
        """(texto, dato) del botón del mensaje, o None."""
        b = self.mensajes[numero]["botones"]
        return b[0] if b else None


def apretar(mundo, numero, srv, update_id=None, viejo=False, chat=None):
    """Aprieta el botón del mensaje `numero` como lo mandaría Telegram."""
    _, dato = mundo.tg.boton(numero)
    mundo.update_id = getattr(mundo, "update_id", 500) + 1
    srv.telegram({"update_id": update_id or mundo.update_id,
                  "callback_query": {"id": f"cb{mundo.update_id}", "data": dato,
                                     "from": {"id": chat or mundo.tg.chat},
                                     "message": {"message_id": numero, "chat": {"id": chat or mundo.tg.chat}}}},
                 viejo)


def escribir(mundo, srv, texto, chat=None):
    mundo.update_id = getattr(mundo, "update_id", 500) + 1
    srv.telegram({"update_id": mundo.update_id,
                  "message": {"message_id": 1, "text": texto, "chat": {"id": chat or mundo.tg.chat}}})


@pytest.fixture
def mundo(tmp_path):
    class Mundo:
        pass

    m = Mundo()
    m.ahora = datetime(2026, 12, 21, 12, 0, tzinfo=ZONA).timestamp()
    m.cfg = Config(app_id="1234567890123456", clave_secreta="secreto", redirect_uri="https://ejemplo.com/ml",
                   telegram_token="123456789:" + "A" * 35, lugar=Lugar(123456789),
                   nextcloud={"url": "https://nube.ejemplo.com"}, zona=ZONA)
    m.ml, m.nc, m.tg = MLFalso(), NextcloudFalso(), TelegramFalso()
    m.estado = Estado(str(tmp_path / "estado.json"))
    m.estado.d["ml"]["user_id"] = 99

    def servicio(simular=False, nc=True):
        m.tg.simular = simular
        return Servicio(m.cfg, m.estado, m.ml, m.nc if nc else None, m.tg, simular=simular, reloj=lambda: m.ahora)

    def avanzar(minutos):
        m.ahora += minutos * 60

    def a_las(hora, dia=21):
        """Pone el reloj en ese día de diciembre de 2026 a esa hora («08:00»)."""
        h, mi = (int(x) for x in hora.split(":"))
        m.ahora = datetime(2026, 12, dia, h, mi, tzinfo=ZONA).timestamp()

    m.a_las = a_las

    m.servicio = servicio
    m.avanzar = avanzar
    return m
