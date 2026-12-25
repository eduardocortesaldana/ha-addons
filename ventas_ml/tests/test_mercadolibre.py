import io
import re
import zipfile

import pytest

from ventas.mercadolibre import (ErrorMl, EtiquetaNoLista, MercadoLibre, SinAutorizacion, SinPermiso, leer_codigo,
                                 liga_autorizacion, pkce, reto_de)

PDF = b"%PDF-1.7\n%%EOF\n"


class Resp:
    def __init__(self, status=200, json=None, content=b""):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._json = json
        self.content = content
        self.text = ""

    def json(self):
        if self._json is None:
            raise ValueError("no es JSON")
        return self._json


class SesionFalsa:
    def __init__(self):
        self.posts, self.gets = [], []
        self.para_post, self.para_get = [], []

    def post(self, url, data=None, headers=None, timeout=None):
        self.posts.append((url, dict(data or {})))
        return self.para_post.pop(0)

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append((url, dict(params or {}), dict(headers or {})))
        return self.para_get.pop(0)


def token(acceso="APP_USR-nuevo", refresh="TG-refresh-2", expira=21600):
    return Resp(200, {"access_token": acceso, "token_type": "Bearer", "expires_in": expira,
                      "scope": "offline_access read", "user_id": 99, "refresh_token": refresh})


@pytest.fixture
def ml():
    class Reloj:
        t = 1_800_000_000.0

    guardados = []
    s = SesionFalsa()
    tokens = {"access_token": "APP_USR-viejo", "refresh_token": "TG-refresh-1", "expira": Reloj.t + 3600,
              "user_id": 99}
    cliente = MercadoLibre("1234567890123456", "secreto", "https://ejemplo.com/ml", tokens,
                           guardar=lambda: guardados.append(dict(tokens)), sesion=s, reloj=lambda: Reloj.t)
    cliente.sesion_falsa, cliente.guardados, cliente.reloj_falso = s, guardados, Reloj
    return cliente


# ------------------------------------------------------------------ autorización
def test_reto_pkce_como_el_rfc_7636():
    assert reto_de("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_verificador_pkce_valido():
    verificador, reto = pkce()
    assert 43 <= len(verificador) <= 128 and re.fullmatch(r"[A-Za-z0-9\-._~]+", verificador)
    assert reto == reto_de(verificador)


def test_liga_de_autorizacion():
    liga = liga_autorizacion("https://auth.mercadolibre.com.mx", "123", "https://ejemplo.com/ml", "abc", "RETO")
    assert liga == ("https://auth.mercadolibre.com.mx/authorization?response_type=code&client_id=123&redirect_uri="
                    "https%3A%2F%2Fejemplo.com%2Fml&state=abc&code_challenge=RETO&code_challenge_method=S256")
    assert "code_challenge" not in liga_autorizacion("https://auth.mercadolibre.com.mx", "123", "https://x.mx", "abc")


@pytest.mark.parametrize("pegado, esperado", [
    ("https://ejemplo.com/ml?code=TG-abc-1&state=xyz", ("TG-abc-1", "xyz")),
    ("https://ejemplo.com/ml?state=xyz&code=TG-abc-1", ("TG-abc-1", "xyz")),
    ("  TG-5b9032b4e4b0714aed1f959f-8035443 ", ("TG-5b9032b4e4b0714aed1f959f-8035443", None)),
    ("ejemplo.com/ml?code=TG-abc-1", ("TG-abc-1", None)),
    ("hola", (None, None)),
    ("", (None, None)),
    ("https://ejemplo.com/ml?error=access_denied", (None, None)),
])
def test_leer_codigo(pegado, esperado):
    assert leer_codigo(pegado) == esperado


def test_canjear_guarda_los_tokens(ml):
    ml.tokens.clear()
    ml.sesion_falsa.para_post.append(token())
    ml.canjear("TG-codigo", "verificador")
    url, datos = ml.sesion_falsa.posts[0]
    assert url == "https://api.mercadolibre.com/oauth/token"
    assert datos == {"client_id": "1234567890123456", "client_secret": "secreto", "grant_type": "authorization_code",
                     "code": "TG-codigo", "redirect_uri": "https://ejemplo.com/ml", "code_verifier": "verificador"}
    assert ml.tokens["access_token"] == "APP_USR-nuevo" and ml.tokens["refresh_token"] == "TG-refresh-2"
    assert ml.tokens["expira"] == ml.reloj_falso.t + 21600 and ml.guardados


def test_canjear_codigo_vencido(ml):
    ml.tokens.clear()
    ml.sesion_falsa.para_post.append(Resp(400, {"error": "invalid_grant", "error_description": "code expired"}))
    with pytest.raises(SinAutorizacion, match="invalid_grant: code expired"):
        ml.canjear("TG-viejo")


def test_clave_secreta_equivocada(ml):
    ml.tokens.clear()
    ml.sesion_falsa.para_post.append(Resp(401, {"error": "invalid_client", "error_description": "bad secret"}))
    with pytest.raises(ErrorMl, match="revisa ml_app_id y ml_clave_secreta") as e:
        ml.canjear("TG-x")
    assert not isinstance(e.value, SinAutorizacion)


# ------------------------------------------------------------------ renovar el token
def test_renueva_antes_de_que_venza_y_guarda_el_refresh_nuevo(ml):
    ml.tokens["expira"] = ml.reloj_falso.t + 300            # le quedan 5 minutos
    ml.sesion_falsa.para_post.append(token())
    ml.sesion_falsa.para_get.append(Resp(200, {"results": []}))
    assert ml.ventas(99) == []
    _, datos = ml.sesion_falsa.posts[0]
    assert datos["grant_type"] == "refresh_token" and datos["refresh_token"] == "TG-refresh-1"
    assert ml.tokens["refresh_token"] == "TG-refresh-2"
    _, params, cabeceras = ml.sesion_falsa.gets[0]
    assert cabeceras["Authorization"] == "Bearer APP_USR-nuevo"
    assert params == {"seller": 99, "sort": "date_desc", "limit": 50}


def test_no_renueva_si_falta_tiempo(ml):
    ml.sesion_falsa.para_get.append(Resp(200, {"results": [{"id": 1}]}))
    assert ml.ventas(99) == [{"id": 1}] and ml.sesion_falsa.posts == []


def test_refresh_rechazado_olvida_los_tokens(ml):
    ml.tokens["expira"] = 0
    ml.sesion_falsa.para_post.append(Resp(400, {"error": "invalid_grant", "error_description": "revoked"}))
    with pytest.raises(SinAutorizacion):
        ml.ventas(99)
    assert ml.tokens == {} and not ml.autorizado


def test_sin_refresh_token_pide_autorizar(ml):
    ml.tokens.pop("refresh_token")
    ml.tokens["expira"] = 0
    with pytest.raises(SinAutorizacion, match="offline_access"):
        ml.ventas(99)


def test_401_renueva_y_repite_una_vez(ml):
    ml.sesion_falsa.para_get += [Resp(401), Resp(200, {"id": 99, "nickname": "TIENDA_EJEMPLO"})]
    ml.sesion_falsa.para_post.append(token())
    assert ml.yo()["nickname"] == "TIENDA_EJEMPLO"
    assert len(ml.sesion_falsa.posts) == 1 and len(ml.sesion_falsa.gets) == 2


def test_errores_de_consulta(ml):
    ml.sesion_falsa.para_get += [Resp(403), Resp(429), Resp(500)]
    with pytest.raises(ErrorMl, match="permisos"):
        ml.ventas(99)
    with pytest.raises(ErrorMl, match="esperar"):
        ml.ventas(99)
    with pytest.raises(ErrorMl, match="respuesta 500"):
        ml.ventas(99)


def test_sin_autorizar_no_consulta(ml):
    ml.tokens.clear()
    with pytest.raises(SinAutorizacion):
        ml.ventas(99)
    assert ml.sesion_falsa.gets == []


# ------------------------------------------------------------------ envíos y etiquetas
def test_envio_pide_el_formato_nuevo(ml):
    ml.sesion_falsa.para_get.append(Resp(200, {"id": 5, "status": "ready_to_ship"}))
    assert ml.envio(5)["status"] == "ready_to_ship"
    url, _, cabeceras = ml.sesion_falsa.gets[0]
    assert url == "https://api.mercadolibre.com/shipments/5" and cabeceras["x-format-new"] == "true"


def test_plazos_del_envio(ml):
    plazos = {"option_id": 7, "estimated_handling_limit": {"date": "2026-12-28T00:00:00.000-06:00"}}
    ml.sesion_falsa.para_get.append(Resp(200, plazos))
    assert ml.plazos(5) == plazos
    url, _, cabeceras = ml.sesion_falsa.gets[0]
    assert url == "https://api.mercadolibre.com/shipments/5/lead_time" and cabeceras["x-format-new"] == "true"
    ml.sesion_falsa.para_get.append(Resp(200, {"lead_time": plazos}))
    assert ml.plazos(5) == plazos                        # por si un día vienen envueltos
    ml.sesion_falsa.para_get.append(Resp(200, ["no", "es", "esto"]))
    with pytest.raises(ErrorMl, match="plazos"):
        ml.plazos(5)
    ml.sesion_falsa.para_get.append(Resp(404, {"message": "not found"}))
    with pytest.raises(ErrorMl, match="respuesta 404"):
        ml.plazos(5)


def test_plazo_de_despacho_del_envio(ml):
    sla = {"status": "on_time", "service": "drop_off", "expected_date": "2026-12-28T23:59:59-06:00"}
    ml.sesion_falsa.para_get.append(Resp(200, sla))
    assert ml.sla(5) == sla
    url, _, cabeceras = ml.sesion_falsa.gets[0]
    assert url == "https://api.mercadolibre.com/shipments/5/sla" and cabeceras["x-format-new"] == "true"
    ml.sesion_falsa.para_get.append(Resp(403, {"message": "forbidden"}))
    with pytest.raises(SinPermiso):
        ml.sla(5)
    ml.sesion_falsa.para_get.append(Resp(200, "on_time"))
    with pytest.raises(ErrorMl, match="plazo de despacho"):
        ml.sla(5)


def test_etiqueta_en_pdf(ml):
    ml.sesion_falsa.para_get.append(Resp(200, content=PDF))
    assert ml.etiqueta(40000000001) == PDF
    url, params, _ = ml.sesion_falsa.gets[0]
    assert url == "https://api.mercadolibre.com/shipment_labels"
    assert params == {"shipment_ids": 40000000001, "response_type": "pdf"}


def test_etiqueta_dentro_de_un_zip(ml):
    zbytes = io.BytesIO()
    with zipfile.ZipFile(zbytes, "w") as z:
        z.writestr("Etiqueta.txt", "^XA^XZ")
        z.writestr("Etiqueta.pdf", PDF)
    ml.sesion_falsa.para_get.append(Resp(200, content=zbytes.getvalue()))
    assert ml.etiqueta(1) == PDF


@pytest.mark.parametrize("resp", [Resp(400, {"message": "not printable"}), Resp(404), Resp(200, content=b"<html>"),
                                  Resp(200, content=b"PK\x03\x04roto")])
def test_etiqueta_que_no_esta_lista(ml, resp):
    ml.sesion_falsa.para_get.append(resp)
    with pytest.raises(EtiquetaNoLista):
        ml.etiqueta(1)


# ------------------------------------------------------------------ publicaciones (para el stock)
def test_publicaciones_pide_todas_las_paginas(ml):
    primera = [f"MLM{1000 + i}" for i in range(50)]
    ml.sesion_falsa.para_get += [
        Resp(200, {"results": primera, "paging": {"total": 52, "offset": 0, "limit": 50}}),
        Resp(200, {"results": ["MLM2001", "MLM1000", "../orders", 7], "paging": {"total": 52, "offset": 50}})]
    ids = ml.publicaciones(99)
    assert ids == primera + ["MLM2001"]                  # sin repetidos ni nada que no sea un número de publicación
    (url, params, _), (_, params2, _) = ml.sesion_falsa.gets
    assert url == "https://api.mercadolibre.com/users/99/items/search"
    assert params == {"limit": 50, "offset": 0} and params2 == {"limit": 50, "offset": 50}


def test_publicaciones_sin_resultados(ml):
    ml.sesion_falsa.para_get.append(Resp(200, {"results": [], "paging": {"total": 0}}))
    assert ml.publicaciones(99) == [] and len(ml.sesion_falsa.gets) == 1
    ml.sesion_falsa.para_get.append(Resp(200, {"otra": "cosa"}))
    with pytest.raises(ErrorMl, match="lista de publicaciones"):
        ml.publicaciones(99)


def test_publicacion(ml):
    ml.sesion_falsa.para_get.append(Resp(200, {"id": "MLM1001", "title": "Filtro", "available_quantity": 5}))
    assert ml.publicacion("MLM1001")["available_quantity"] == 5
    assert ml.sesion_falsa.gets[0][0] == "https://api.mercadolibre.com/items/MLM1001"
    with pytest.raises(ErrorMl, match="número de publicación"):
        ml.publicacion("MLM1/../../users/me")
    assert len(ml.sesion_falsa.gets) == 1


def test_sin_el_permiso_de_publicaciones(ml):
    ml.sesion_falsa.para_get.append(Resp(403, {"message": "At least one policy returned UNAUTHORIZED.",
                                               "status": 403}))
    with pytest.raises(SinPermiso):
        ml.publicaciones(99)


def test_renovar_pide_un_token_nuevo(ml):
    ml.sesion_falsa.para_post.append(token())
    ml.renovar()
    assert ml.tokens["access_token"] == "APP_USR-nuevo" and ml.tokens["refresh_token"] == "TG-refresh-2"

