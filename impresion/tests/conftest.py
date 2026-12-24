"""Piezas falsas para probar el servicio sin Telegram, sin Home Assistant, sin CUPS y sin Nextcloud."""
import os
import shutil
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # la carpeta del add-on: `import impresion`
sys.path.insert(0, str(Path(__file__).resolve().parent))       # muestras

from impresion.config import Config, Lugar  # noqa: E402
from impresion.estado import Estado  # noqa: E402
from impresion.ha import ErrorHa, teclado  # noqa: E402
from impresion.ipp import ErrorIpp  # noqa: E402
from impresion.nextcloud import FaltaCarpeta, YaExiste  # noqa: E402
from impresion.opciones import Opciones  # noqa: E402
from impresion.servicio import Servicio  # noqa: E402

ZONA = ZoneInfo("America/Mexico_City")
LALO = 1234567890
GRUPO = -1001987654321
TEMA = 4321
HAY_PDFINFO = shutil.which("pdfinfo") is not None


class HaFalso:
    """Como Home Assistant con su bot: guarda los mensajes que «manda» y entrega archivos por su file_id."""

    def __init__(self):
        self.mensajes = {}          # (chat, número) -> {texto, botones, tema, responder_a, sonido, borrado}
        self.siguiente = 1000
        self.archivos = {}          # file_id -> bytes
        self.botones_contestados = []
        self.eventos = []           # (tipo, datos) de los eventos que dispara el add-on
        self.falla = None           # una excepción para que todo falle

    def _revisar(self):
        if self.falla:
            raise self.falla

    def evento(self, tipo, datos):
        self._revisar()
        self.eventos.append((tipo, dict(datos)))

    def estados(self):
        """Los estados avisados con eventos, en orden."""
        return [d["estado"] for _, d in self.eventos]

    def descargar(self, file_id, carpeta, nombre):
        self._revisar()
        if file_id not in self.archivos:
            raise ErrorHa("telegram_bot.download_file: respuesta 500: archivo no encontrado")
        assert "/" not in nombre and nombre.startswith("tg_")
        ruta = os.path.join(carpeta, nombre)
        with open(ruta, "wb") as f:
            f.write(self.archivos[file_id])
        return ruta

    @staticmethod
    def _renglones(botones):
        return [list(r) for r in teclado(botones) or []]

    def enviar(self, chat, texto, tema=None, responder_a=None, botones=None, sonido=False):
        self._revisar()
        self.siguiente += 1
        self.mensajes[(chat, self.siguiente)] = {"texto": texto, "botones": self._renglones(botones), "tema": tema,
                                                 "responder_a": responder_a, "sonido": sonido, "borrado": False}
        return self.siguiente

    def editar(self, chat, numero, texto, botones=None):
        self._revisar()
        m = self.mensajes.get((chat, numero))
        if m is None or m["borrado"]:
            raise ErrorHa("telegram_bot.edit_message: respuesta 400: mensaje no encontrado")
        if m["texto"] == texto and m["botones"] == self._renglones(botones):
            raise ErrorHa("telegram_bot.edit_message: respuesta 400: Message is not modified")
        m.update(texto=texto, botones=self._renglones(botones), editado=True)
        self.ediciones = getattr(self, "ediciones", 0) + 1

    def borrar(self, chat, numero):
        self._revisar()
        m = self.mensajes.get((chat, numero))
        if m is None:
            raise ErrorHa("telegram_bot.delete_message: respuesta 400")
        m["borrado"] = True

    def contestar_boton(self, cb, texto):
        self.botones_contestados.append((cb, texto))

    def visibles(self, chat=None):
        """Textos de los mensajes que siguen en el chat, en orden."""
        return [m["texto"] for (c, _), m in sorted(self.mensajes.items(), key=lambda x: x[0][1])
                if not m["borrado"] and (chat is None or c == chat)]

    def ultimo(self):
        numero = max(n for (_, n), m in self.mensajes.items() if not m["borrado"])
        return numero, next(m for (_, n), m in self.mensajes.items() if n == numero)

    def mensaje(self, numero):
        return next(m for (_, n), m in self.mensajes.items() if n == numero)

    def comando(self, numero, accion):
        """El comando del botón cuya acción es `accion` («ok», «bn», «mas»…) o que empieza con ella
        («/impr_cancelar»)."""
        for renglon in self.mensaje(numero)["botones"]:
            for texto, comando in renglon:
                if comando.endswith(f" {accion}") or comando.startswith(accion):
                    return comando
        raise AssertionError(f"no hay botón «{accion}» en el mensaje {numero}")

    def etiquetas(self, numero):
        return [texto for renglon in self.mensaje(numero)["botones"] for texto, _ in renglon]


class CupsFalso:
    """Como el CUPS del add-on: recibe trabajos y deja cambiar su estado a mano."""

    def __init__(self):
        self.trabajos = {}          # número -> {estado, razones, opciones, copias, titulo, datos}
        self.siguiente = 1
        self.cola_ok = True
        self.razones_cola = []
        self.cancelados = []
        self.falla_enviar = None
        self.apagada = False        # la impresora misma no contesta (CUPS no siempre lo dice)

    def asegurar_cola(self):
        return self.cola_ok

    def enviar(self, ruta, titulo, opciones, copias=1):
        if self.falla_enviar:
            raise self.falla_enviar
        with open(ruta, "rb") as f:
            datos = f.read()
        n = self.siguiente
        self.siguiente += 1
        self.trabajos[n] = {"estado": 3, "razones": [], "opciones": dict(opciones), "copias": copias,
                            "titulo": titulo, "datos": datos}
        return n

    def estado_trabajo(self, numero):
        t = self.trabajos.get(numero)
        if t is None:
            return None
        return {"estado": t["estado"], "razones": list(t["razones"]), "mensaje": "", "hojas": 0}

    def estado_cola(self):
        return {"estado": 3, "razones": list(self.razones_cola), "mensaje": ""}

    def cancelar(self, numero):
        self.cancelados.append(numero)
        self.trabajos[numero]["estado"] = 7

    def preguntar_impresora(self):
        if not self.cola_ok or self.apagada:
            raise ErrorIpp("timed out")
        return {"modelo": "Brother MFC-T910DW", "estado": 3, "razones": list(self.razones_cola),
                "papel": ["na_letter_8.5x11in"]}

    def ultimo(self):
        return self.trabajos[max(self.trabajos)]


class NextcloudFalso:
    """Como el Nextcloud del usuario `impresion`: solo existe «Imprimir» (compartida) y lo que se cree adentro."""

    def __init__(self, raiz="Imprimir"):
        self.carpetas = {raiz: {}}     # carpeta -> {nombre: [bytes, modificado]}
        self.caido = None
        self.movidos = []

    def _c(self, carpeta):
        if self.caido:
            raise self.caido
        return carpeta.strip("/")

    def poner(self, nombre, datos, modificado=0.0, carpeta="Imprimir"):
        self.carpetas.setdefault(carpeta, {})[nombre] = [datos, modificado]

    def listar(self, carpeta):
        c = self.carpetas.get(self._c(carpeta))
        if c is None:
            return None
        return {n: {"etag": f"e{hash(d)}", "modificado": m, "tamano": len(d)} for n, (d, m) in c.items()}

    def existe(self, carpeta):
        return self._c(carpeta) in self.carpetas

    def asegurar_carpeta(self, carpeta, base):
        partes, partes_base = self._c(carpeta).split("/"), self._c(base).split("/")
        assert partes[:len(partes_base)] == partes_base, f"«{carpeta}» no está dentro de «{base}»"
        if "/".join(partes_base) not in self.carpetas:
            raise FaltaCarpeta(f"No encuentro la carpeta «{base}» en Nextcloud y no la creo")
        for i in range(len(partes_base) + 1, len(partes) + 1):
            self.carpetas.setdefault("/".join(partes[:i]), {})

    def descargar(self, carpeta, nombre):
        return self.carpetas[self._c(carpeta)][nombre][0]

    def mover(self, carpeta, nombre, carpeta_destino, nombre_destino=None):
        origen, destino = self.carpetas[self._c(carpeta)], self.carpetas[self._c(carpeta_destino)]
        nuevo = nombre_destino or nombre
        if nuevo in destino:
            raise YaExiste(nuevo)
        destino[nuevo] = origen.pop(nombre)
        self.movidos.append((self._c(carpeta), nombre, self._c(carpeta_destino), nuevo))

    def nombres(self, carpeta):
        return sorted(self.carpetas.get(carpeta, {}))


class Reloj:
    def __init__(self, t=1_765_555_200.0):   # 12 dic 2025, 10:00 en CDMX
        self.t = t

    def __call__(self):
        return self.t

    def avanzar(self, segundos):
        self.t += segundos


def configuracion(**cambios):
    base = dict(impresora="ipp://192.168.0.68/ipp/print", lugares=[Lugar(GRUPO, TEMA)], usuarios={LALO},
                nextcloud=None, nc_carpeta="Imprimir", base=Opciones(), max_paginas=20, max_mb=20,
                espera_max_min=30, revisar_cada_seg=20, zona=ZONA)
    base.update(cambios)
    return Config(**base)


@pytest.fixture
def mundo(tmp_path):
    """Servicio con piezas falsas; `mundo.servicio(...)` lo vuelve a armar con otra configuración."""
    class Mundo:
        pass
    m = Mundo()
    m.ha, m.cups, m.nc, m.reloj = HaFalso(), CupsFalso(), NextcloudFalso(), Reloj()
    m.carpeta = tmp_path / "entrada"
    m.carpeta.mkdir()
    m.estado_ruta = str(tmp_path / "estado.json")

    def servicio(simular=False, con_nc=False, **cambios):
        cfg = configuracion(**cambios)
        m.estado = Estado(m.estado_ruta)
        m.srv = Servicio(cfg, m.estado, m.ha, m.cups, m.nc if con_nc else None, simular=simular, reloj=m.reloj,
                         carpeta=str(m.carpeta))
        return m.srv
    m.servicio = servicio
    servicio()
    return m


def archivo_tg(mundo, datos, nombre=None, mime=None, texto=None, msg=None, chat=GRUPO, tema=TEMA, usuario=LALO,
               file_id=None):
    """El evento telegram_attachment que manda Home Assistant cuando llega un archivo al bot."""
    mundo.ha.siguiente += 1
    msg = msg or mundo.ha.siguiente
    file_id = file_id or f"F{msg}"
    mundo.ha.archivos[file_id] = datos
    d = {"id": msg, "chat_id": chat, "message_thread_id": tema, "user_id": usuario, "from_first": "Eduardo",
         "file_id": file_id, "file_size": len(datos), "text": texto}
    if nombre:
        d["file_name"] = nombre
    d["file_mime_type"] = mime or ("application/pdf" if datos.startswith(b"%PDF") else "image/jpeg")
    return d


def boton(comando, usuario=LALO, cb="cb1", chat=GRUPO):
    return {"id": cb, "data": comando, "user_id": usuario, "chat_id": chat, "message": {}}


def texto_tg(mundo, texto, chat=GRUPO, tema=TEMA, usuario=LALO):
    """El evento telegram_text de un mensaje escrito."""
    mundo.ha.siguiente += 1
    return {"id": mundo.ha.siguiente, "chat_id": chat, "message_thread_id": tema, "user_id": usuario, "text": texto}
