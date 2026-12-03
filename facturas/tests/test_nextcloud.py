"""El cliente de Nextcloud nunca crea la carpeta de un dueño (ni nada por encima de ella)."""
from urllib.parse import unquote

import pytest

from facturas.nextcloud import AccesoNegado, FaltaCarpeta, Nextcloud


class Resp:
    def __init__(self, codigo, contenido=b""):
        self.status_code = codigo
        self.ok = 200 <= codigo < 300
        self.content = contenido
        self.text = contenido.decode("utf-8", "replace")
        self.url = "https://nube.ejemplo/remote.php/dav/files/facturas/"


def cliente(existentes, codigo=None, contenido=b""):
    nc = Nextcloud("https://nube.ejemplo", "facturas", "x")
    llamadas = []

    def pedir(metodo, url, **kw):
        ruta = unquote(url.split("/files/facturas/", 1)[1]).strip("/")
        llamadas.append((metodo, ruta, (kw.get("headers") or {}).get("Depth")))
        if codigo:
            return Resp(codigo, contenido)
        if metodo == "PROPFIND":
            return Resp(207 if ruta in existentes else 404, contenido)
        if metodo == "MKCOL":
            if ruta in existentes:
                return Resp(405)
            existentes.add(ruta)
            return Resp(201)
        raise AssertionError(metodo)

    nc._pedir = pedir
    return nc, llamadas


def test_sin_la_base_no_crea_nada():
    nc, llamadas = cliente({"Facturas"})
    with pytest.raises(FaltaCarpeta, match="Whole Ca - Facturas"):
        nc.asegurar_carpeta("Whole Ca - Facturas/Recibidas/2026", "Whole Ca - Facturas")
    assert llamadas == [("PROPFIND", "Whole Ca - Facturas", "0")]


def test_crea_solo_por_debajo_de_la_base():
    existentes = {"Whole Ca", "Whole Ca/Facturas", "Whole Ca/Facturas/Recibidas"}
    nc, llamadas = cliente(existentes)
    nc.asegurar_carpeta("/Whole Ca/Facturas/Recibidas/2026/", "Whole Ca/Facturas")
    assert [ll for ll in llamadas if ll[0] == "MKCOL"] == [("MKCOL", "Whole Ca/Facturas/Recibidas", None),
                                                          ("MKCOL", "Whole Ca/Facturas/Recibidas/2026", None)]
    assert "Whole Ca/Facturas/Recibidas/2026" in existentes


def test_la_base_misma_no_se_crea():
    nc, llamadas = cliente({"Base"})
    nc.asegurar_carpeta("Base", "Base")
    assert [ll[0] for ll in llamadas] == ["PROPFIND"]


def test_fuera_de_la_base_es_error():
    nc, llamadas = cliente({"Base"})
    with pytest.raises(ValueError):
        nc.asegurar_carpeta("Otra/Recibidas", "Base")
    with pytest.raises(ValueError):
        nc.asegurar_carpeta("Base2/Recibidas", "Base")
    assert llamadas == []


def test_contrasena_rechazada():
    nc, _ = cliente(set(), codigo=401)
    with pytest.raises(AccesoNegado):
        nc.existe("Base")


def test_subcarpetas():
    xml = ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
           '<d:response><d:href>/remote.php/dav/files/facturas/</d:href><d:propstat><d:prop><d:resourcetype>'
           '<d:collection/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>'
           '<d:response><d:href>/remote.php/dav/files/facturas/Facturas/</d:href><d:propstat><d:prop><d:resourcetype>'
           '<d:collection/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>'
           '<d:response><d:href>/remote.php/dav/files/facturas/Whole%20Ca%20-%20Facturas/</d:href><d:propstat><d:prop>'
           '<d:resourcetype><d:collection/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
           '</d:response><d:response><d:href>/remote.php/dav/files/facturas/Manual.pdf</d:href><d:propstat><d:prop>'
           '<d:resourcetype/></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>')
    nc, _ = cliente({""}, contenido=xml.encode())
    assert nc.subcarpetas("") == ["Facturas", "Whole Ca - Facturas"]
