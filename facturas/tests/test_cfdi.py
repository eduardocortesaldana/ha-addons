from decimal import Decimal

import pytest
from muestras import RFC_EMPRESA, RFC_GAS, UUID1, UUID2, UUID3, cfdi

from facturas import cfdi as C


def test_lee_una_factura_4():
    f = C.leer(cfdi(ieps="12.50", ret_isr="10.00", ret_iva="5.00"))
    assert f.version == "4.0" and f.uuid == UUID1 and f.tipo == "I" and f.tipo_texto == "Ingreso"
    assert (f.emisor_rfc, f.receptor_rfc) == (RFC_GAS, RFC_EMPRESA)
    assert f.emisor_nombre == "GAS MEXICO, S.A. DE C.V."
    assert (f.subtotal, f.total, f.iva, f.ieps) == (Decimal("1000.00"), Decimal("1160.00"), Decimal("160.00"),
                                                    Decimal("12.50"))
    assert (f.ret_isr, f.ret_iva) == (Decimal("10.00"), Decimal("5.00"))
    assert f.fecha.year == 2026 and f.fecha.month == 11 and f.metodo == "PUE" and f.forma == "03"
    assert f.receptor_uso == "G03" and len(f.sello8) == 8 and f.conceptos[0].descripcion.startswith("Gasolina")


def test_uuid_en_minusculas_se_normaliza():
    f = C.leer(cfdi(uuid=UUID1.lower()))
    assert f.uuid == UUID1


def test_complemento_de_pagos():
    f = C.leer(cfdi(uuid=UUID3, tipo="P", subtotal="0", total="0", iva=None, moneda="XXX", metodo=None, forma=None,
                    uso="CP01", pagos=[(UUID1, "1160.00"), (UUID2, "580.00")]))
    assert f.tipo == "P" and f.monto_pagos == Decimal("1740.00")
    assert [d["uuid"] for d in f.pagos[0].documentos] == [UUID1, UUID2]


def test_cfdi_33():
    f = C.leer(cfdi(version="3.3"))
    assert f.version == "3.3" and f.uuid == UUID1


@pytest.mark.parametrize("datos", [b"no soy xml", b"<?xml version='1.0'?><otra><cosa/></otra>",
                                   b"<Comprobante Version='4.0'/>", "texto".encode()])
def test_lo_que_no_es_factura_se_ignora(datos):
    with pytest.raises(C.NoEsCfdi):
        C.leer(datos)


def test_sin_timbre_no_vale():
    with pytest.raises(C.CfdiInvalido, match="timbre"):
        C.leer(cfdi(timbre=False))


def test_rfc_e_importes_se_validan():
    with pytest.raises(C.CfdiInvalido, match="RFC"):
        C.leer(cfdi(emisor=("../../etc", "X")))
    with pytest.raises(C.CfdiInvalido, match="importe"):
        C.leer(cfdi(total="1e5"))
    with pytest.raises(C.CfdiInvalido, match="UUID"):
        C.leer(cfdi(uuid="no-es-uuid"))


def test_entidad_externa_xxe_se_rechaza():
    datos = (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
             b'<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0">&e;</cfdi:Comprobante>')
    with pytest.raises(C.XmlPeligroso):
        C.leer(datos)


def test_bomba_de_entidades_se_rechaza():
    datos = (b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">'
             b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;">]><l>&c;</l>')
    with pytest.raises(C.XmlPeligroso):
        C.leer(datos)


def test_hoja_de_estilo_externa_se_rechaza():
    datos = cfdi(antes='<?xml-stylesheet type="text/xsl" href="http://malo.example/x.xsl"?>')
    with pytest.raises(C.XmlPeligroso, match="instrucciones"):
        C.leer(datos)


def test_xml_demasiado_grande():
    with pytest.raises(C.CfdiInvalido, match="grande"):
        C.leer(b"<a>" + b" " * (C.MAX_XML + 10) + b"</a>")


def test_textos_largos_y_caracteres_de_control_se_limpian():
    f = C.leer(cfdi(emisor=(RFC_GAS, "NOMBRE&#10;CON&#9;SALTOS " + "X" * 500)))
    assert "\n" not in f.emisor_nombre and "\t" not in f.emisor_nombre and len(f.emisor_nombre) <= 300
