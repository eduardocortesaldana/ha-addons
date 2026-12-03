"""Acceso a Nextcloud por WebDAV (el mismo cliente del add-on de estados de cuenta, con mover entre carpetas
y sobrescribir para la tabla).

Con un certificado válido (por ejemplo de Let's Encrypt) el certificado se verifica como lo haría un
navegador. Con un certificado propio (autofirmado) se fija por su huella SHA-256.
"""
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urlsplit

import requests
from requests.adapters import HTTPAdapter

from .config import ErrorConfig

DAV = "{DAV:}"
PROPFIND = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
            "<d:resourcetype/><d:getlastmodified/><d:getetag/><d:getcontentlength/></d:prop></d:propfind>")


class FaltaCarpeta(RuntimeError):
    """La carpeta de un dueño no está en Nextcloud. Nunca se crea sola: si la carpeta compartida se dejó de
    compartir o cambió de nombre, crearla la volvería una carpeta privada del usuario del add-on, donde nadie
    la ve."""


class AccesoNegado(RuntimeError):
    """Nextcloud rechazó el usuario o la contraseña (401)."""


class AdaptadorConHuella(HTTPAdapter):
    """Acepta el certificado autofirmado solo si su huella SHA-256 coincide con la fijada."""

    def __init__(self, huella, **kwargs):
        self._huella = huella
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["assert_fingerprint"] = self._huella
        super().init_poolmanager(*args, **kwargs)


class Nextcloud:
    def __init__(self, url, usuario, clave, huella=""):
        if not url.startswith(("https://", "http://")):
            raise ErrorConfig(f"nc_url debe empezar con https:// o http://: {url}")
        self.raiz = f"{url.rstrip('/')}/remote.php/dav/files/{quote(usuario, safe='')}/"
        self.con_huella = bool(huella) and url.startswith("https://")
        self.s = requests.Session()
        self.s.auth = (usuario, clave)
        self.s.headers["User-Agent"] = "facturas"
        if self.con_huella:
            self.s.verify = False
            self.s.trust_env = False
            self.s.mount("https://", AdaptadorConHuella(huella))

    def _pedir(self, metodo, url, **kwargs):
        try:
            return self.s.request(metodo, url, **kwargs)
        except requests.exceptions.SSLError as e:
            host = urlsplit(url).hostname
            if self.con_huella:
                raise RuntimeError(f"El certificado de Nextcloud ({host}) no coincide con la huella fijada en "
                                   f"nc_huella_sha256. Detalle: {e}") from e
            raise RuntimeError(f"No confío en el certificado de Nextcloud ({host}). Detalle: {e}") from e

    def url_carpeta(self, carpeta):
        partes = [p for p in carpeta.strip("/").split("/") if p]
        return self.raiz + "".join(quote(p, safe="") + "/" for p in partes)

    def url_archivo(self, carpeta, nombre):
        return self.url_carpeta(carpeta) + quote(nombre, safe="")

    @staticmethod
    def _verificar(r, que, permitidos=()):
        if r.ok or r.status_code in permitidos:
            return r
        texto = r.text[:300]
        if r.status_code == 401:
            raise AccesoNegado(f"Nextcloud rechazó usuario o contraseña al {que} (401). Revisa nc_usuario y nc_clave.")
        if r.status_code == 400 and "trusted" in texto.lower():
            raise RuntimeError(f"Nextcloud no acepta la dirección {urlsplit(r.url).hostname} (untrusted domain).")
        raise RuntimeError(f"Error {r.status_code} al {que}: {texto}")

    def listar(self, carpeta):
        """{nombre: {etag, modificado, tamano}} de los archivos de la carpeta, o None si no existe."""
        r = self._pedir("PROPFIND", self.url_carpeta(carpeta), data=PROPFIND, timeout=60,
                        headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
        if r.status_code == 404:
            return None
        self._verificar(r, f'listar "{carpeta}"')
        archivos = {}
        for resp in ET.fromstring(r.content).iter(f"{DAV}response"):
            prop = None
            for ps in resp.iter(f"{DAV}propstat"):
                if " 200 " in (ps.findtext(f"{DAV}status") or ""):
                    prop = ps.find(f"{DAV}prop")
                    break
            if prop is None or prop.find(f"{DAV}resourcetype/{DAV}collection") is not None:
                continue
            nombre = unquote(urlsplit(resp.findtext(f"{DAV}href") or "").path.rstrip("/").rsplit("/", 1)[-1])
            modificado = prop.findtext(f"{DAV}getlastmodified")
            try:
                tamano = int(prop.findtext(f"{DAV}getcontentlength") or 0)
            except ValueError:
                tamano = 0
            archivos[nombre] = {
                "etag": prop.findtext(f"{DAV}getetag"),
                "modificado": parsedate_to_datetime(modificado).timestamp() if modificado else 0.0,
                "tamano": tamano,
            }
        return archivos

    def existe(self, carpeta):
        """True si la carpeta existe (sin listar lo que tiene)."""
        r = self._pedir("PROPFIND", self.url_carpeta(carpeta), data=PROPFIND, timeout=60,
                        headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"})
        if r.status_code == 404:
            return False
        self._verificar(r, f'buscar "{carpeta}"')
        return True

    def subcarpetas(self, carpeta=""):
        """Nombres de las carpetas que hay dentro de `carpeta` (para explicar qué ve el usuario del add-on)."""
        url = self.url_carpeta(carpeta)
        r = self._pedir("PROPFIND", url, data=PROPFIND, timeout=60,
                        headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
        if r.status_code == 404:
            return []
        self._verificar(r, f'listar "{carpeta or "/"}"')
        propia = unquote(urlsplit(url).path).rstrip("/")
        nombres = []
        for resp in ET.fromstring(r.content).iter(f"{DAV}response"):
            ruta = unquote(urlsplit(resp.findtext(f"{DAV}href") or "").path).rstrip("/")
            if ruta != propia and resp.find(f".//{DAV}resourcetype/{DAV}collection") is not None:
                nombres.append(ruta.rsplit("/", 1)[-1])
        return sorted(nombres, key=str.lower)

    def asegurar_carpeta(self, carpeta, base):
        """Crea `carpeta` y las que le falten, solo por debajo de `base` (la carpeta de un dueño). `base` tiene
        que existir: nunca se crea (ver FaltaCarpeta)."""
        partes_base = [p for p in base.split("/") if p]
        partes = [p for p in carpeta.split("/") if p]
        if not partes_base or partes[:len(partes_base)] != partes_base:
            raise ValueError(f"«{carpeta}» no está dentro de «{base}»")
        if not self.existe("/".join(partes_base)):
            raise FaltaCarpeta(f"No encuentro la carpeta «{'/'.join(partes_base)}» en Nextcloud y no la creo: "
                               "¿se dejó de compartir con el usuario del add-on o cambió de nombre?")
        ruta = list(partes_base)
        for parte in partes[len(partes_base):]:
            ruta.append(parte)
            r = self._pedir("MKCOL", self.url_carpeta("/".join(ruta)), timeout=60)
            self._verificar(r, f'crear la carpeta "{"/".join(ruta)}"', permitidos=(405,))   # 405 = ya existe

    def descargar(self, carpeta, nombre):
        r = self._pedir("GET", self.url_archivo(carpeta, nombre), timeout=120)
        return self._verificar(r, f'descargar "{nombre}"').content

    def subir(self, carpeta, nombre, datos, tipo="application/octet-stream", sobrescribir=False):
        cabeceras = {"Content-Type": tipo}
        if not sobrescribir:
            cabeceras["If-None-Match"] = "*"
        r = self._pedir("PUT", self.url_archivo(carpeta, nombre), data=datos, timeout=120, headers=cabeceras)
        if r.status_code == 412:
            raise RuntimeError(f'Ya existe "{nombre}" en "{carpeta}"; no lo sobrescribo.')
        self._verificar(r, f'subir "{nombre}"')

    def mover(self, carpeta, nombre, carpeta_destino, nombre_destino=None):
        r = self._pedir("MOVE", self.url_archivo(carpeta, nombre), timeout=60,
                        headers={"Destination": self.url_archivo(carpeta_destino, nombre_destino or nombre),
                                 "Overwrite": "F"})
        self._verificar(r, f'mover "{nombre}"')
