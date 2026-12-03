from decimal import Decimal
from types import SimpleNamespace

import requests
from muestras import RFC_EMPRESA, RFC_GAS, UUID1

from facturas import sat

VIGENTE = (b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><ConsultaResponse '
           b'xmlns="http://tempuri.org/"><ConsultaResult xmlns:a="http://schemas.datacontract.org/2004/07/Sat.Cfdi.'
           b'Negocio.ConsultaCfdi.Servicio"><a:CodigoEstatus>S - Comprobante obtenido satisfactoriamente.'
           b'</a:CodigoEstatus><a:EsCancelable>Cancelable con aceptaci\xc3\xb3n</a:EsCancelable><a:Estado>Vigente'
           b'</a:Estado><a:EstatusCancelacion/><a:ValidacionEFOS>200</a:ValidacionEFOS></ConsultaResult>'
           b'</ConsultaResponse></s:Body></s:Envelope>')


def respuesta(codigo, estado, efos="200"):
    return (VIGENTE.replace(b"S - Comprobante obtenido satisfactoriamente.", codigo.encode())
            .replace(b">Vigente<", f">{estado}<".encode()).replace(b">200<", f">{efos}<".encode()))


def factura(total="1160.00", emisor=RFC_GAS):
    return SimpleNamespace(uuid=UUID1, emisor_rfc=emisor, receptor_rfc=RFC_EMPRESA, total=Decimal(total),
                           sello8="ABCDEFGH")


def test_total_como_en_el_qr():
    assert sat.total_qr(Decimal("1160.00")) == "1160.0"
    assert sat.total_qr(Decimal("1234.5678")) == "1234.5678"
    assert sat.total_qr(Decimal("0")) == "0.0"
    assert sat.total_qr("99.10") == "99.1"


def test_expresion():
    e = sat.expresion(factura())
    assert e.startswith(sat.VERIFICADOR + "?id=" + UUID1)
    assert f"&re={RFC_GAS}&rr={RFC_EMPRESA}&tt=1160.0&fe=ABCDEFGH" in e
    assert sat.expresion_vieja(factura()).endswith(f"&tt=0000001160.000000&id={UUID1}")


def test_rfc_con_ampersand_va_escapado():
    e = sat.expresion(factura(emisor="A&B010101AB1"))
    assert "re=A&amp;B010101AB1" in e
    assert b"A&amp;amp;B010101AB1" in sat._sobre(e)


def test_leer_respuestas():
    assert sat.leer_respuesta(VIGENTE).resultado == "vigente"
    r = sat.leer_respuesta(respuesta("S - Comprobante obtenido satisfactoriamente.", "Cancelado"))
    assert r.resultado == "cancelado" and r.texto() == "cancelada"
    r = sat.leer_respuesta(respuesta("N - 602: Comprobante no encontrado.", "No Encontrado"))
    assert r.resultado == "no_encontrado" and not r.confirmado
    r = sat.leer_respuesta(respuesta("S - Comprobante obtenido satisfactoriamente.", "Vigente", efos="100"))
    assert r.resultado == "vigente" and r.efos
    assert sat.leer_respuesta(b"<html>error</html>").resultado == "error"
    assert sat.leer_respuesta(b"<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>").resultado == "error"


class SesionFalsa:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.cuerpos = []

    def post(self, url, data=None, timeout=None, headers=None):
        self.cuerpos.append(data)
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(status_code=200, content=r)


def test_si_no_acepta_la_expresion_usa_el_formato_viejo():
    s = SesionFalsa([respuesta("N - 601: La expresión impresa proporcionada no es válida.", ""), VIGENTE])
    r = sat.ConsultaSat(sesion=s, pausa=0).consultar(factura())
    assert r.resultado == "vigente" and len(s.cuerpos) == 2 and b"tt=0000001160.000000" in s.cuerpos[1]


def test_sin_conexion_es_error_no_falsa():
    s = SesionFalsa([requests.ConnectionError("x")])
    r = sat.ConsultaSat(sesion=s, pausa=0).consultar(factura())
    assert r.resultado == "error" and not r.confirmado
