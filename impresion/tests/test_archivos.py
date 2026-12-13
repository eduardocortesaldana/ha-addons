"""Qué es cada archivo de verdad, cuántas páginas tiene y si se puede abrir."""
import shutil
import subprocess

import pytest

from conftest import HAY_PDFINFO
from impresion import archivos
from impresion.archivos import Rechazo
from muestras import centro_anotacion, forma, jpg, parada, pdf, pdf_marcado, png

necesita_pdfinfo = pytest.mark.skipif(not HAY_PDFINFO, reason="falta pdfinfo (poppler-utils)")


def escribir(tmp_path, nombre, datos):
    p = tmp_path / nombre
    p.write_bytes(datos)
    return str(p)


def test_tipo_por_contenido():
    assert archivos.tipo_por_contenido(pdf(1)) == "pdf"
    assert archivos.tipo_por_contenido(b"\n\n" + pdf(1)) == "pdf"     # basura corta antes de %PDF
    assert archivos.tipo_por_contenido(png()) == "png"
    assert archivos.tipo_por_contenido(jpg()) == "jpg"
    assert archivos.tipo_por_contenido(b"PK\x03\x04 un docx") is None


def test_tipo_declarado():
    assert archivos.tipo_declarado("Contrato.PDF") == "pdf"
    assert archivos.tipo_declarado("", "image/jpeg") == "jpg"
    assert archivos.tipo_declarado("foto.jpeg", "application/octet-stream") == "jpg"
    assert archivos.tipo_declarado("tabla.xlsx", "application/vnd.openxmlformats") is None
    assert archivos.tipo_declarado("IMG_0001.HEIC", "image/heic") is None


@necesita_pdfinfo
def test_pdf_cuenta_paginas(tmp_path):
    assert archivos.revisar(escribir(tmp_path, "a.pdf", pdf(7)), "pdf") == ("pdf", 7)


def test_imagenes(tmp_path):
    assert archivos.revisar(escribir(tmp_path, "a.png", png(40, 30)), "png") == ("png", 1)
    assert archivos.revisar(escribir(tmp_path, "a.jpg", jpg(64, 48)), "jpg") == ("jpg", 1)
    assert archivos.revisar_imagen(escribir(tmp_path, "b.jpg", jpg(64, 48)), "jpg") == (64, 48)


def test_imagen_enorme(tmp_path):
    with pytest.raises(Rechazo, match="enorme"):
        archivos.revisar(escribir(tmp_path, "a.png", png(20000, 20000)[:33] + b"\x00" * 10), "png")


def test_no_es_lo_que_dice(tmp_path):
    with pytest.raises(Rechazo, match="dice ser JPG pero por dentro es PDF"):
        archivos.revisar(escribir(tmp_path, "a.jpg", pdf(1)), "jpg")
    with pytest.raises(Rechazo, match="no es un PDF, JPG ni PNG"):
        archivos.revisar(escribir(tmp_path, "a.pdf", b"PK\x03\x04" + b"x" * 100), "pdf")
    with pytest.raises(Rechazo, match="vacío"):
        archivos.revisar(escribir(tmp_path, "a.pdf", b""), "pdf")


@necesita_pdfinfo
def test_pdf_danado(tmp_path):
    with pytest.raises(Rechazo, match="dañado|contar"):
        archivos.revisar(escribir(tmp_path, "a.pdf", b"%PDF-1.4\nbasura sin estructura\n"), "pdf")


@necesita_pdfinfo
@pytest.mark.skipif(not shutil.which("qpdf"), reason="falta qpdf")
def test_pdf_con_contrasena(tmp_path):
    abierto = escribir(tmp_path, "abierto.pdf", pdf(2))
    cerrado = str(tmp_path / "cerrado.pdf")
    subprocess.run(["qpdf", "--encrypt", "secreta", "duenio", "256", "--", abierto, cerrado], check=True)
    with pytest.raises(Rechazo, match="contraseña"):
        archivos.revisar(cerrado, "pdf")
    # con contraseña solo de «dueño» (sin contraseña para abrir) sí se puede
    solo_duenio = str(tmp_path / "solo_duenio.pdf")
    subprocess.run(["qpdf", "--encrypt", "", "duenio", "256", "--", abierto, solo_duenio], check=True)
    assert archivos.revisar(solo_duenio, "pdf") == ("pdf", 2)


def test_nombre_visible():
    assert archivos.nombre_visible("Contrato final [bn 2 copias].pdf") == "Contrato final"
    assert archivos.nombre_visible("../../etc/passwd") == "passwd"
    assert archivos.nombre_visible("a\x00b\x1bc.pdf") == "a b c"
    assert archivos.nombre_visible("") == "archivo"
    assert archivos.nombre_visible("x" * 100 + ".pdf").endswith("…")


def test_opciones_del_nombre():
    assert archivos.opciones_del_nombre("Contrato [bn] [2 copias].pdf") == "bn 2 copias"
    assert archivos.opciones_del_nombre("Contrato.pdf") == ""


def colores(ruta_pdf, tmp_path):
    """La mayor diferencia entre canales de color en la primera página (0 = todo gris)."""
    from PIL import Image
    salida = tmp_path / "pagina"
    subprocess.run(["pdftoppm", "-r", "20", "-f", "1", "-l", "1", "-png", ruta_pdf, str(salida)], check=True)
    im = Image.open(next(tmp_path.glob("pagina*.png"))).convert("RGB")
    pixeles = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
    return max(max(abs(r - g), abs(g - b)) for r, g, b in pixeles)


@necesita_pdfinfo
@pytest.mark.skipif(not (shutil.which("gs") and shutil.which("pdftoppm")), reason="falta ghostscript o pdftoppm")
def test_pdf_a_gris(tmp_path):
    original = escribir(tmp_path, "a.pdf", pdf(4))
    assert colores(original, tmp_path) > 100                        # el rectángulo rojo
    for p in tmp_path.glob("pagina*"):
        p.unlink()
    gris = archivos.pdf_a_gris(original, str(tmp_path / "gris.pdf"), "2-3")
    assert archivos.paginas_pdf(gris) == 2
    assert colores(gris, tmp_path) <= 2


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="falta pdftoppm")
def test_imagen_a_pdf(tmp_path):
    pytest.importorskip("PIL")
    hoja = archivos.imagen_a_pdf(escribir(tmp_path, "a.png", png(400, 300)), str(tmp_path / "a.pdf"))
    assert archivos.revisar(hoja, "pdf") == ("pdf", 1)
    assert colores(hoja, tmp_path) > 100
    for p in tmp_path.glob("pagina*"):
        p.unlink()
    gris = archivos.imagen_a_pdf(escribir(tmp_path, "b.jpg", jpg(64, 48)), str(tmp_path / "b.pdf"), gris=True)
    assert colores(gris, tmp_path) <= 2


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="falta pdftoppm")
def test_imagen_transparente_queda_en_blanco(tmp_path):
    """Una captura con fondo transparente no sale negra."""
    Image = pytest.importorskip("PIL.Image")
    p = tmp_path / "t.png"
    Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(p)
    hoja = archivos.imagen_a_pdf(str(p), str(tmp_path / "t.pdf"))
    subprocess.run(["pdftoppm", "-r", "10", "-png", hoja, str(tmp_path / "render")], check=True)
    im = Image.open(next(tmp_path.glob("render*.png"))).convert("RGB")
    assert im.getpixel((im.width // 2, im.height // 2)) == (255, 255, 255)


def test_imagen_danada(tmp_path):
    pytest.importorskip("PIL")
    with pytest.raises(Rechazo, match="imagen"):
        archivos.imagen_a_pdf(escribir(tmp_path, "a.png", png(10, 10)[:40]), str(tmp_path / "a.pdf"))


necesita_pdftoppm = pytest.mark.skipif(not shutil.which("pdftoppm"), reason="falta pdftoppm")


@necesita_pdftoppm
@pytest.mark.parametrize("ancho, alto, rotar, orientacion, dibujo, marca", [
    (792, 612, 0, "vertical", "acostado", "arriba-izq"),     # acostada, sin girar: angosta en la hoja
    (792, 612, 0, "horizontal", "parado", "abajo-izq"),      # acostada, girada a la izquierda: llena la hoja
    (612, 792, 0, "vertical", "parado", "arriba-izq"),       # parada, igual que siempre
    (612, 792, 0, "horizontal", "acostado", "abajo-izq"),    # parada, girada: angosta en la hoja
    (612, 792, 90, "vertical", "acostado", "arriba-der"),    # /Rotate 90: cuenta como se ve
])
def test_orientar(tmp_path, ancho, alto, rotar, orientacion, dibujo, marca):
    pypdf = pytest.importorskip("pypdf")
    original = escribir(tmp_path, "a.pdf", pdf_marcado(ancho, alto, paginas=2, rotar=rotar))
    hoja = archivos.orientar(original, str(tmp_path / "b.pdf"), orientacion, (612.0, 792.0))
    paginas = pypdf.PdfReader(hoja).pages
    assert len(paginas) == 2
    assert [(float(p.mediabox.width), float(p.mediabox.height), p.rotation) for p in paginas] == [(612, 792, 0)] * 2
    f = forma(hoja, pagina=2)
    assert f["hoja"] == (204, 264) and (parada(f), f["marca"]) == (dibujo, marca)


@necesita_pdftoppm
def test_orientar_en_oficio(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    hoja = archivos.orientar(escribir(tmp_path, "a.pdf", pdf_marcado()), str(tmp_path / "b.pdf"), "horizontal",
                             (612.0, 964.8))
    caja = pypdf.PdfReader(hoja).pages[0].mediabox
    assert (float(caja.width), float(caja.height)) == (612.0, 964.8)


def test_orientar_danado(tmp_path):
    pytest.importorskip("pypdf")
    with pytest.raises(Rechazo, match="acomodar"):
        archivos.orientar(escribir(tmp_path, "a.pdf", pdf(1)[:200]), str(tmp_path / "b.pdf"), "vertical",
                          (612.0, 792.0))


@necesita_pdfinfo
@pytest.mark.skipif(not (shutil.which("gs") and shutil.which("pdftoppm")), reason="falta ghostscript o pdftoppm")
def test_pdf_aplanado_conserva_lo_llenado(tmp_path):
    """Lo que solo existe como anotación (un campo llenado, un sello) queda dibujado en la página."""
    pypdf = pytest.importorskip("pypdf")
    original = escribir(tmp_path, "a.pdf", pdf_marcado(paginas=3, anotacion=True))
    plano = archivos.pdf_con_ghostscript(original, str(tmp_path / "b.pdf"), "2-3", aplanar=True)
    paginas = pypdf.PdfReader(plano).pages
    assert len(paginas) == 2 and not any("/Annots" in p for p in paginas)
    x, y, _ = centro_anotacion(792, 612)
    f = forma(plano)
    assert f["imagen"].getpixel((round(x / 3), round((612 - y) / 3))) < 220     # el cuadro gris sigue ahí
    gris = archivos.pdf_con_ghostscript(escribir(tmp_path, "c.pdf", pdf(2)), str(tmp_path / "d.pdf"), gris=True,
                                        aplanar=True)
    assert colores(gris, tmp_path) <= 2
