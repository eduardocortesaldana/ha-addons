"""Nextcloud por WebDAV (el mismo cliente de tus otros add-ons, recortado): solo ve si existe la carpeta «Imprimir» y
deja ahí cada etiqueta. No crea carpetas, no borra y no sobrescribe.

Con un certificado válido (por ejemplo de Let's Encrypt) el certificado se verifica como lo haría un navegador. Con
un certificado propio (autofirmado) se fija por su huella SHA-256."""
from urllib.parse import quote, urlsplit

import requests
from requests.adapters import HTTPAdapter

from .config import ErrorConfig

PROPFIND = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>')


class FaltaCarpeta(RuntimeError):
    """La carpeta no está (o se dejó de compartir con el usuario del add-on). Nunca se crea sola: creada por el
    add-on sería una carpeta privada suya, donde el add-on Impresión no la ve."""


class AccesoNegado(RuntimeError):
    """Nextcloud rechazó el usuario o la contraseña (401)."""


class YaExiste(RuntimeError):
    """Ya hay un archivo con ese nombre: no se sobrescribe."""


class AdaptadorConHuella(HTTPAdapter):
    """Acepta el certificado autofirmado solo si su huella SHA-256 coincide con la fijada."""

    def __init__(self, huella, **kwargs):
        self._huella = huella
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["assert_fingerprint"] = self._huella
        super().init_poolmanager(*args, **kwargs)


class Nextcloud:
    def __init__(self, url, usuario, clave, huella="", sesion=None):
        if not url.startswith(("https://", "http://")):
            raise ErrorConfig(f"nc_url debe empezar con https:// o http://: {url}")
        self.raiz = f"{url.rstrip('/')}/remote.php/dav/files/{quote(usuario, safe='')}/"
        self.con_huella = bool(huella) and url.startswith("https://")
        self.s = sesion or requests.Session()
        self.s.auth = (usuario, clave)
        self.s.headers["User-Agent"] = "ventas_ml"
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
                raise RuntimeError(f"el certificado de Nextcloud ({host}) no coincide con la huella fijada en "
                                   "nc_huella_sha256") from e
            raise RuntimeError(f"no confío en el certificado de Nextcloud ({host})") from e
        except requests.RequestException as e:
            raise RuntimeError(f"Nextcloud no contestó ({type(e).__name__})") from e

    def url_carpeta(self, carpeta):
        partes = [p for p in carpeta.strip("/").split("/") if p]
        return self.raiz + "".join(quote(p, safe="") + "/" for p in partes)

    def url_archivo(self, carpeta, nombre):
        return self.url_carpeta(carpeta) + quote(nombre, safe="")

    @staticmethod
    def _verificar(r, que):
        if r.ok:
            return r
        texto = r.text[:300]
        if r.status_code == 401:
            raise AccesoNegado(f"Nextcloud rechazó usuario o contraseña al {que} (401)")
        if r.status_code == 400 and "trusted" in texto.lower():
            raise RuntimeError(f"Nextcloud no acepta la dirección {urlsplit(r.url).hostname} (untrusted domain)")
        raise RuntimeError(f"error {r.status_code} al {que}")

    def existe(self, carpeta):
        """True si la carpeta existe (sin listar lo que tiene)."""
        r = self._pedir("PROPFIND", self.url_carpeta(carpeta), data=PROPFIND, timeout=60,
                        headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"})
        if r.status_code == 404:
            return False
        self._verificar(r, f"buscar «{carpeta}»")
        return True

    def subir(self, carpeta, nombre, datos, tipo="application/pdf"):
        """Deja el archivo en la carpeta; YaExiste si ya hay uno con ese nombre, FaltaCarpeta si la carpeta no está."""
        r = self._pedir("PUT", self.url_archivo(carpeta, nombre), data=datos, timeout=120,
                        headers={"Content-Type": tipo, "If-None-Match": "*"})
        if r.status_code == 412:
            raise YaExiste(f"ya hay un archivo con ese nombre en «{carpeta}»")
        if r.status_code in (404, 409):
            raise FaltaCarpeta(f"no encuentro la carpeta «{carpeta}» en Nextcloud")
        self._verificar(r, "subir la etiqueta")
