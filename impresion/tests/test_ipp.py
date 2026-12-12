"""El IPP mínimo: arma peticiones y lee respuestas (con la respuesta real de la Brother)."""
import struct
from pathlib import Path

import pytest

from impresion import ipp

ATRIBUTOS_BROTHER = Path(__file__).parent / "datos" / "brother_mfc_t910dw.ipp"


def test_peticion():
    p = ipp.peticion(ipp.GET_JOB_ATTRIBUTES, [(ipp.URI, "printer-uri", "ipp://localhost/printers/casa"),
                                              (ipp.ENTERO, "job-id", 12),
                                              (ipp.PALABRA, "requested-attributes", ["job-state", "job-state-reasons"])])
    assert p[:2] == b"\x02\x00" and struct.unpack(">H", p[2:4])[0] == 0x0009
    assert p.endswith(b"\x03")
    # se lee de vuelta con el mismo decodificador (las peticiones y las respuestas tienen la misma forma)
    _, grupos = ipp.respuesta(p)
    op = ipp.grupo(grupos, ipp.OPERACION)
    assert op["job-id"] == [12]
    assert op["requested-attributes"] == ["job-state", "job-state-reasons"]
    assert op["attributes-charset"] == ["utf-8"]


def test_respuesta_de_trabajo():
    cuerpo = (b"\x02\x00\x00\x00\x00\x00\x00\x01" + b"\x01" + ipp._atributo(ipp.CHARSET, "attributes-charset", "utf-8")
              + b"\x02" + ipp._atributo(ipp.ENUM, "job-state", struct.pack(">i", 5))
              + ipp._valores(ipp.PALABRA, "job-state-reasons", [b"job-printing", b"media-empty-error"])
              + ipp._atributo(0x41, "job-printer-state-message", "Out of paper") + b"\x03")
    estado, grupos = ipp.respuesta(cuerpo)
    t = ipp.grupo(grupos, ipp.TRABAJO)
    assert estado == 0 and t["job-state"] == [5]
    assert t["job-state-reasons"] == ["job-printing", "media-empty-error"]
    assert ipp.uno(t, "job-printer-state-message") == "Out of paper"


def test_respuesta_cortada():
    with pytest.raises(ipp.ErrorIpp):
        ipp.respuesta(b"\x02\x00\x00")
    with pytest.raises(ipp.ErrorIpp):
        ipp.respuesta(b"\x02\x00\x00\x00\x00\x00\x00\x01\x01\x47\x00\x10attri")


@pytest.mark.skipif(not ATRIBUTOS_BROTHER.exists(), reason="sin la respuesta guardada de la Brother")
def test_respuesta_real_de_la_brother():
    estado, grupos = ipp.respuesta(ATRIBUTOS_BROTHER.read_bytes())
    imp = ipp.grupo(grupos, ipp.IMPRESORA)
    assert estado == 0
    assert ipp.uno(imp, "printer-make-and-model") == "Brother MFC-T910DW"
    assert "image/urf" in imp["document-format-supported"]
    assert "application/pdf" not in imp["document-format-supported"]      # por eso CUPS convierte
    assert imp["sides-supported"] == ["one-sided", "two-sided-long-edge", "two-sided-short-edge"]
    assert imp["copies-supported"] == [(1, 99)]
    carta = imp["media-col-ready"][0]["media-size"][0]
    assert (carta["x-dimension"], carta["y-dimension"]) == ([21590], [27940])
