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
            raise RuntimeError(f"Nextcloud rechazó usuario o contraseña al {que} (401). Revisa nc_usuario y nc_clave.")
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

    def asegurar_carpeta(self, carpeta):
        ruta = ""
        for parte in [p for p in carpeta.strip("/").split("/") if p]:
            ruta = f"{ruta}/{parte}" if ruta else parte
            r = self._pedir("MKCOL", self.url_carpeta(ruta), timeout=60)
            self._verificar(r, f'crear la carpeta "{ruta}"', permitidos=(405,))   # 405 = ya existe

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
