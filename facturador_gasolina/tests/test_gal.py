"""Flujo completo contra el portal simulado (necesita Chromium o Chrome)."""
import asyncio

import pytest

import portal_simulado as ps
from app.cadenas.base import Contexto
from app.cadenas.gal import GAL
from app.capturas import Capturas
from app.config import Config, Cuenta
from app.modelos import Ticket
from app.registro import Registro
from app.servicio import Servicio


@pytest.fixture
def portal():
    estado = ps.Estado()
    servidor, url = ps.arrancar(estado)
    yield estado, url
    servidor.shutdown()


def cuenta(contrasena=ps.CONTRASENA):
    return Cuenta(cadena="gal", usuario=ps.USUARIO, contrasena=contrasena, rfc=ps.RFC)


def correr(url, tmp_path, ticket, *, modo_prueba, contrasena=ps.CONTRASENA, verificar_total=True):
    ctx = Contexto(capturas=Capturas(tmp_path / "capturas", "t"), dir_datos=tmp_path,
                   modo_prueba=modo_prueba, verificar_total=verificar_total)
    return asyncio.run(GAL(portal=url).facturar(ticket, cuenta(contrasena), ctx))


def test_modo_prueba_llega_a_enviar_sin_darle(portal, tmp_path):
    estado, url = portal
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK, total=915.6), modo_prueba=True)
    assert r.estado == "prueba_ok", r.mensaje
    assert "total ✓" in r.mensaje
    assert estado.logins == 1 and estado.envios == 0
    assert estado.codigos_iniciados == [ps.CODIGO_OK]  # lo puso aunque el login perdió el CODEBAR
    assert (tmp_path / "sesion_gal.json").exists()


def test_factura_y_reusa_la_sesion(portal, tmp_path):
    estado, url = portal
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK, total=915.6), modo_prueba=False)
    assert r.estado == "facturado", r.mensaje
    assert r.uuid == ps.UUID and estado.envios == 1
    # Segunda vez: ya no inicia sesión gracias a las cookies guardadas
    correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK), modo_prueba=True)
    assert estado.logins == 1


def test_confirmacion_y_exito_en_alerta(portal, tmp_path):
    estado, url = portal
    estado.confirmar = True
    estado.exito_en_alerta = True
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK), modo_prueba=False)
    assert r.estado == "facturado", r.mensaje
    assert r.uuid == ps.UUID and estado.envios == 1


def test_escribe_el_codigo_si_el_link_no_lo_precarga(portal, tmp_path):
    estado, url = portal
    estado.ignora_codebar = True
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK, total=915.6), modo_prueba=True)
    assert r.estado == "prueba_ok", r.mensaje
    # Lo escribió en el campo del ticket, no en el de «Código de cliente» que también se ve
    assert estado.codigos_iniciados == [ps.CODIGO_OK]


def test_ticket_ya_facturado(portal, tmp_path):
    estado, url = portal
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_FACTURADO), modo_prueba=False)
    assert r.estado == "rechazado" and "ya fue facturado" in r.mensaje
    assert estado.envios == 0


def test_total_que_no_cuadra_no_envia(portal, tmp_path):
    estado, url = portal
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK, total=999.99), modo_prueba=False)
    assert r.estado == "rechazado" and "total" in r.mensaje
    assert estado.envios == 0
    # /forzar: sin revisar el total sí envía
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK, total=999.99), modo_prueba=False, verificar_total=False)
    assert r.estado == "facturado"


def test_contrasena_incorrecta(portal, tmp_path):
    estado, url = portal
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK), modo_prueba=False, contrasena="otra")
    assert r.estado == "error" and "incorrectos" in r.mensaje
    assert estado.envios == 0


def test_servicio_no_factura_dos_veces(portal, tmp_path, monkeypatch):
    estado, url = portal
    from app import cadenas

    monkeypatch.setitem(cadenas.CADENAS, "gal", GAL(portal=url))
    cfg = Config(telegram_token="x", cuentas={"gal": cuenta()}, modo_prueba=False,
                 dir_datos=tmp_path, dir_capturas=tmp_path / "capturas")
    servicio = Servicio(cfg, Registro(tmp_path / "facturador.db"))
    nombre, r1 = asyncio.run(servicio.facturar(Ticket(codigo=ps.CODIGO_OK, total=915.6)))
    nombre, r2 = asyncio.run(servicio.facturar(Ticket(codigo=ps.CODIGO_OK, total=915.6)))
    assert (r1.estado, r2.estado) == ("facturado", "duplicado")
    assert estado.envios == 1
    fila = servicio.registro.buscar("gal", ps.CODIGO_OK)
    assert fila["estado"] == "facturado" and fila["uuid"] == ps.UUID and fila["total"] == 915.6


def test_entra_solo_con_rfc_como_el_portal_real(portal, tmp_path):
    estado, url = portal
    estado.solo_rfc = True
    r = correr(url, tmp_path, Ticket(codigo=ps.CODIGO_OK, total=915.6), modo_prueba=True, contrasena="")
    assert r.estado == "prueba_ok", r.mensaje
    assert estado.logins == 1 and estado.envios == 0
    assert estado.codigos_iniciados == [ps.CODIGO_OK]


def test_rfc_no_registrado(portal, tmp_path):
    estado, url = portal
    estado.solo_rfc = True
    ctx = Contexto(capturas=Capturas(tmp_path / "capturas", "t"), dir_datos=tmp_path, modo_prueba=True)
    otra = Cuenta(cadena="gal", usuario="BBB010101BBB", contrasena="", rfc="BBB010101BBB")
    r = asyncio.run(GAL(portal=url).facturar(Ticket(codigo=ps.CODIGO_OK), otra, ctx))
    assert r.estado == "error" and "RFC no está registrado" in r.mensaje, r.mensaje
