"""Lo que entiende del texto que acompaña al archivo."""
import pytest

from impresion.opciones import ErrorOpciones, Opciones, con_orientacion, interpretar, paginas_elegidas, resumen


@pytest.mark.parametrize("texto, esperado", [
    ("", {}),
    ("bn", {"color": "bn"}),
    ("B/N", {"color": "bn"}),
    ("en blanco y negro porfa", {"color": "bn"}),
    ("escala de grises", {"color": "bn"}),
    ("a color", {"color": "color"}),
    ("doble cara", {"caras": "larga"}),
    ("Dúplex", {"caras": "larga"}),
    ("ambos lados, borde corto", {"caras": "corta"}),
    ("una cara", {"caras": "una"}),
    ("2 copias", {"copias": 2}),
    ("dos copias", {"copias": 2}),
    ("x3", {"copias": 3}),
    ("3x", {"copias": 3}),
    ("copias: 4", {"copias": 4}),
    ("páginas 1-3", {"paginas": "1-3"}),
    ("pags 1 a 3 y 5", {"paginas": "1-3,5"}),
    ("pág 2", {"paginas": "2"}),
    ("de la 4 a la 6", {"paginas": "4-6"}),
    ("hojas 2,4", {"paginas": "2,4"}),
    ("papel oficio", {"papel": "oficio"}),
    ("tamaño carta", {"papel": "carta"}),
    ("en A4", {"papel": "a4"}),
    ("calidad alta", {"calidad_alta": True}),
    ("horizontal", {"orientacion": "horizontal"}),
    ("en vertical", {"orientacion": "vertical"}),
    ("apaisada", {"orientacion": "horizontal"}),
    ("Horizontal, doble cara", {"orientacion": "horizontal", "caras": "corta"}),
    ("bn doble cara 2 copias págs 1-4", {"color": "bn", "caras": "larga", "copias": 2, "paginas": "1-4"}),
])
def test_entiende(texto, esperado):
    o = interpretar(texto)
    for clave, valor in esperado.items():
        assert getattr(o, clave) == valor, (texto, clave)
    for clave in set(Opciones.__dataclass_fields__) - set(esperado):
        assert getattr(o, clave) == getattr(Opciones(), clave), (texto, clave)


def test_horizontal_voltea_por_el_lado_corto():
    """Un documento acostado a doble cara se pasa como libro por el lado corto de la hoja."""
    doble = Opciones(caras="larga")
    assert con_orientacion(doble, "horizontal").caras == "corta"
    assert con_orientacion(con_orientacion(doble, "horizontal"), "auto").caras == "larga"
    assert con_orientacion(Opciones(), "horizontal").caras == "una"
    assert con_orientacion(Opciones(caras="corta"), "vertical").caras == "corta"    # lo pidió así
    assert interpretar("horizontal", doble).caras == "corta"                       # doble cara de siempre
    assert Opciones.de_dict({"orientacion": "de lado"}).orientacion == "auto"
    assert Opciones.de_dict({}).orientacion == "auto"                              # tarjetas de la 0.2


def test_documentos_que_se_llaman_como_un_papel():
    """«Carta poder» u «Oficio del SAT» son documentos, no tamaños de papel."""
    assert interpretar("Oficio del SAT").papel == "carta"
    assert interpretar("carta poder firmada").papel == "carta"
    assert interpretar("oficio", Opciones(papel="a4")).papel == "a4"


def test_las_copias_no_se_leen_como_paginas():
    o = interpretar("2 copias")
    assert (o.copias, o.paginas) == (2, "")


def test_sobre_lo_de_siempre():
    base = Opciones(color="bn", caras="larga", papel="oficio")
    o = interpretar("a color", base)
    assert (o.color, o.caras, o.papel) == ("color", "larga", "oficio")
    assert interpretar("", base) == base


@pytest.mark.parametrize("texto", ["páginas 3-1", "pag 0", "200 copias"])
def test_lo_que_no_tiene_sentido(texto):
    with pytest.raises(ErrorOpciones):
        interpretar(texto)


def test_paginas_elegidas():
    assert paginas_elegidas("", 7) == 7
    assert paginas_elegidas("1-3,5", 7) == 4
    assert paginas_elegidas("2-3,3", 7) == 2
    assert paginas_elegidas("5-99", 7) == 3
    with pytest.raises(ErrorOpciones, match="página 9"):
        paginas_elegidas("9", 7)


def test_para_cups():
    o = interpretar("bn doble cara págs 1-2 papel oficio calidad alta")
    assert o.para_cups() == {"media": "na_oficio_8.5x13.4in", "sides": "two-sided-long-edge",
                             "print-color-mode": "monochrome", "page-ranges": "1-2", "print-quality": "5"}
    foto = interpretar("bn").para_cups(es_imagen=True)
    assert foto["print-scaling"] == "fit" and "page-ranges" not in foto


def test_resumen():
    base = Opciones()
    assert resumen(interpretar("bn doble cara 2 copias"), 3, 3, base=base) == \
        "3 págs · blanco y negro · doble cara · 2 copias"
    assert resumen(interpretar("págs 1-2"), 2, 10, base=base) == "págs 1-2 de 10 · color · una cara"
    assert resumen(interpretar("papel oficio"), 1, 1, base=base) == "1 pág · color · una cara · papel oficio"
    assert resumen(Opciones(), 1, 1, es_imagen=True, base=base) == "1 hoja · color"
    assert resumen(interpretar("horizontal 2 copias"), 1, 1, base=base) == \
        "1 pág · color · una cara · horizontal · 2 copias"
    assert resumen(interpretar("vertical"), 1, 1, es_imagen=True, base=base) == "1 hoja · color · vertical"
