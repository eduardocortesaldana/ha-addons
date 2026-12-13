#!/usr/bin/env python3
"""Ensayo de punta a punta con un CUPS de verdad y la Brother simulada (no corre con pytest).

Necesita: cupsd corriendo con el cupsd.conf del add-on (socket /run/cups/cups.sock), brother_simulada.py en
el puerto indicado y este programa corriendo como un usuario del grupo lpadmin (como `app` en el add-on).

    python3 ensayo_cups.py PUERTO CARPETA_TRABAJO CARPETA_SALIDA_DE_LA_BROTHER ARCHIVO_CONTROL

Manda PDF, JPG y PNG por el camino de Telegram (con Home Assistant falso), sigue cada trabajo hasta que la
impresora lo «imprime» y revisa lo que le llegó: formato, atributos IPP, número de páginas y hacia dónde quedó
cada página."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from conftest import GRUPO, HaFalso, archivo_tg, boton, configuracion  # noqa: E402
from impresion.cups import Cups  # noqa: E402
from impresion.estado import Estado  # noqa: E402
from impresion.servicio import Servicio  # noqa: E402
from muestras import forma, jpg_marcado, parada, pdf, pdf_marcado, png  # noqa: E402

PUERTO, CARPETA, SALIDA, CONTROL = int(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
fallas = []


def revisar(cond, que):
    print(("  ok   " if cond else "  MAL  ") + que)
    if not cond:
        fallas.append(que)


def urf(datos):
    """Del primer encabezado de página de un URF (Apple raster): bits por pixel, caras, ancho y alto en pixeles."""
    if not datos.startswith(b"UNIRAST\x00"):
        return None
    h = datos[12:44]
    return {"bpp": h[0], "caras": {1: "una", 2: "corta", 3: "larga"}.get(h[2], h[2]),
            "ancho": int.from_bytes(h[12:16], "big"), "alto": int.from_bytes(h[16:20], "big"),
            "ppp": int.from_bytes(h[20:24], "big")}


def raster(datos):
    """(páginas, mayor diferencia entre canales de color) convirtiendo el URF a PDF y a imagen."""
    with tempfile.TemporaryDirectory() as tmp:
        entrada, salida = Path(tmp) / "doc.urf", Path(tmp) / "doc.pdf"
        entrada.write_bytes(datos)
        env = {**os.environ, "CONTENT_TYPE": "image/urf", "FINAL_CONTENT_TYPE": "application/pdf"}
        with open(salida, "wb") as f:
            r = subprocess.run(["/usr/lib/cups/filter/pwgtopdf", "1", "ensayo", "t", "1", "", str(entrada)], stdout=f,
                               stderr=subprocess.PIPE, env=env, timeout=120)
        if r.returncode != 0:
            return None, None
        info = subprocess.run(["pdfinfo", str(salida)], capture_output=True, text=True).stdout
        paginas = next((int(x.split()[1]) for x in info.splitlines() if x.startswith("Pages:")), None)
        subprocess.run(["pdftoppm", "-r", "15", "-png", str(salida), str(Path(tmp) / "p")], check=True)
        from PIL import Image
        diferencia = 0
        for png_pagina in Path(tmp).glob("p*.png"):
            im = Image.open(png_pagina).convert("RGB")
            pix = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
            diferencia = max(diferencia, max(max(abs(r - g), abs(g - b)) for r, g, b in pix))
        return paginas, diferencia


def forma_urf(datos):
    """Hacia dónde quedó la primera página del URF (ver muestras.forma), sin la imagen."""
    with tempfile.TemporaryDirectory() as tmp:
        entrada, salida = Path(tmp) / "doc.urf", Path(tmp) / "doc.pdf"
        entrada.write_bytes(datos)
        env = {**os.environ, "CONTENT_TYPE": "image/urf", "FINAL_CONTENT_TYPE": "application/pdf"}
        with open(salida, "wb") as f:
            r = subprocess.run(["/usr/lib/cups/filter/pwgtopdf", "1", "ensayo", "t", "1", "", str(entrada)], stdout=f,
                               stderr=subprocess.PIPE, env=env, timeout=120)
        if r.returncode != 0:
            return None
        f = forma(salida)
        f.pop("imagen")
        return f


def esperar(srv, segundos=90):
    fin = time.time() + segundos
    while srv.hay_trabajos() and time.time() < fin:
        srv.seguir()
        time.sleep(0.5)
    return not srv.hay_trabajos()


def trabajos_brother():
    salida = {}
    for p in sorted(SALIDA.glob("trabajo-*.json"), key=lambda x: int(x.stem.split("-")[1])):
        j = json.loads(p.read_text())
        j["documento"] = (SALIDA / f"{p.stem}.bin").read_bytes()
        salida[int(p.stem.split("-")[1])] = j
    return salida


def nuevo_trabajo(antes):
    ahora = trabajos_brother()
    nuevos = [k for k in ahora if k not in antes]
    return ahora[nuevos[-1]] if nuevos else None


def foto_color(ancho, alto):
    """Foto acostada: mitad izquierda roja y mitad derecha azul."""
    import io
    from PIL import Image
    im = Image.new("RGB", (ancho, alto), (220, 20, 20))
    im.paste((20, 20, 220), (ancho // 2, 0, ancho, alto))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return b.getvalue()


class Mundo:
    pass


m = Mundo()
m.ha = HaFalso()
m.reloj = time.time
estado = Estado(str(Path(CARPETA).parent / "estado-ensayo.json"))
cups = Cups(f"ipp://127.0.0.1:{PUERTO}/ipp/print", ppd_guardado=str(Path(CARPETA).parent / "casa-ensayo.ppd"))
srv = Servicio(configuracion(), estado, m.ha, cups, None, simular=False, carpeta=CARPETA)
srv.arrancar()
CONTROL.write_text(json.dumps({"segundos": 1}))


def imprimir_tg(d):
    """Lo que hace la persona: manda el archivo y aprieta «Imprimir» en la tarjeta."""
    srv.procesar("archivo", d)
    tarjeta = m.ha.ultimo()[0]
    srv.procesar("boton", boton(m.ha.comando(tarjeta, "ok")))
    return tarjeta


def mandar(datos, **kw):
    antes = trabajos_brother()
    d = archivo_tg(m, datos, **kw)
    imprimir_tg(d)
    termino = esperar(srv)
    return antes, termino


print("1) PDF de 3 páginas: «bn doble cara 2 copias»")
antes, termino = mandar(pdf(3), nombre="Contrato.pdf", texto="bn doble cara 2 copias")
t = nuevo_trabajo(antes)
revisar(termino, "el trabajo terminó")
revisar(m.ha.ultimo()[1]["texto"].startswith("✅ Impreso «Contrato» — 3 págs · blanco y negro · doble cara · 2 copias"),
        "aviso final: " + m.ha.ultimo()[1]["texto"])
revisar(t is not None and t["formato"] == "image/urf", f"le llegó URF (formato {t and t['formato']})")
info = urf(t["documento"]) if t else None
print("     URF:", info, "| atributos:", json.dumps(t["trabajo"], ensure_ascii=False)[:300] if t else "")
revisar(info and info["caras"] == "larga", "a doble cara por el lado largo")
revisar(t and t["trabajo"].get("sides") == ["two-sided-long-edge"], "sides=two-sided-long-edge en el trabajo IPP")
revisar(t and t["trabajo"].get("print-color-mode", ["monochrome"])[0] in ("monochrome", "auto-monochrome"),
        "print-color-mode monocromático")
paginas, diferencia = raster(t["documento"]) if t else (None, None)
revisar(paginas == 8, f"8 páginas (3 + 1 en blanco para la vuelta, × 2 copias), contadas: {paginas}")
revisar(diferencia is not None and diferencia <= 3, f"todo gris (diferencia entre canales {diferencia})")

print("2) Foto JPG con «bn»")
antes, termino = mandar(foto_color(1600, 1200), mime="image/jpeg", texto="bn")
t = nuevo_trabajo(antes)
revisar(termino and m.ha.ultimo()[1]["texto"].startswith("✅ Impreso la foto — 1 hoja · blanco y negro"),
        "aviso final: " + m.ha.ultimo()[1]["texto"])
print("     formato:", t and t["formato"], "| atributos:", json.dumps(t["trabajo"], ensure_ascii=False)[:400] if t else "")
info = urf(t["documento"]) if t else None
paginas, diferencia = raster(t["documento"]) if t else (None, None)
print("     URF:", info)
revisar(t is not None and t["formato"] == "image/urf", "le llegó URF (la foto va como hoja PDF)")
revisar(info and info["alto"] > info["ancho"], "la foto acostada se giró a la hoja vertical")
revisar(paginas == 1 and diferencia is not None and diferencia <= 3, f"1 hoja en gris ({paginas}, {diferencia})")

print("3) PNG a color")
antes, termino = mandar(png(900, 600), nombre="captura.png", mime="image/png")
t = nuevo_trabajo(antes)
revisar(termino and m.ha.ultimo()[1]["texto"].startswith("✅ Impreso «captura» — 1 hoja · color"),
        "aviso final: " + m.ha.ultimo()[1]["texto"])
paginas, diferencia = raster(t["documento"]) if t else (None, None)
revisar(t is not None and t["formato"] == "image/urf" and diferencia and diferencia > 100,
        f"URF a color (diferencia entre canales {diferencia})")

print("4) PDF de 5 páginas, solo la 2 a la 3, papel oficio")
antes, termino = mandar(pdf(5), nombre="Escrito.pdf", texto="págs 2-3 papel oficio")
t = nuevo_trabajo(antes)
revisar(termino, "terminó: " + m.ha.ultimo()[1]["texto"])
paginas, diferencia = raster(t["documento"]) if t else (None, None)
revisar(paginas == 2, f"2 páginas, contadas: {paginas}")
revisar(t and t["trabajo"].get("job-name", [0, 0])[1] == 34036, "papel oficio (13.4 pulgadas de largo)")
revisar(diferencia and diferencia > 100, "a color")
print("     atributos:", json.dumps(t["trabajo"], ensure_ascii=False)[:400] if t else "")

print("5) PDF con contraseña de dueño (se puede abrir sin contraseña)")
with tempfile.TemporaryDirectory() as tmp:
    abierto, cerrado = Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"
    abierto.write_bytes(pdf(2))
    subprocess.run(["qpdf", "--encrypt", "", "duenio", "256", "--print=full", "--", str(abierto), str(cerrado)],
                   check=True)
    antes, termino = mandar(cerrado.read_bytes(), nombre="Protegido.pdf")
t = nuevo_trabajo(antes)
revisar(termino and m.ha.ultimo()[1]["texto"].startswith("✅ Impreso «Protegido» — 2 págs"),
        "aviso final: " + m.ha.ultimo()[1]["texto"])

print("6) Orientación automática: un PDF acostado (lo gira CUPS para llenar la hoja)")
antes, termino = mandar(pdf_marcado(792, 612), nombre="Acostado.pdf")
t = nuevo_trabajo(antes)
f = forma_urf(t["documento"]) if t else None
print("     forma:", f)
revisar(termino and f and parada(f) == "parado", "lo acostado quedó girado, llenando la hoja")

print("7) «vertical»: el mismo PDF acostado, sin girar")
antes, termino = mandar(pdf_marcado(792, 612), nombre="Plano.pdf", texto="vertical")
t = nuevo_trabajo(antes)
f = forma_urf(t["documento"]) if t else None
print("     forma:", f)
revisar(termino and m.ha.ultimo()[1]["texto"].startswith("✅ Impreso «Plano» — 1 pág · color · una cara · vertical"),
        "aviso final: " + m.ha.ultimo()[1]["texto"])
revisar(f and (parada(f), f["marca"]) == ("acostado", "arriba-izq"), "acostado y derecho en la hoja parada")

print("8) «horizontal doble cara»: un PDF parado de 2 páginas, girado a la izquierda y con vuelta por el lado corto")
antes, termino = mandar(pdf_marcado(612, 792, paginas=2), nombre="Tabla.pdf", texto="horizontal doble cara")
t = nuevo_trabajo(antes)
info = urf(t["documento"]) if t else None
f = forma_urf(t["documento"]) if t else None
print("     URF:", info, "| forma:", f, "| sides:", t and t["trabajo"].get("sides"))
revisar(termino, "terminó: " + m.ha.ultimo()[1]["texto"])
revisar(info and info["caras"] == "corta", "a doble cara por el lado corto")
revisar(t and t["trabajo"].get("sides") == ["two-sided-short-edge"], "sides=two-sided-short-edge en el trabajo IPP")
revisar(f and (parada(f), f["marca"]) == ("acostado", "abajo-izq"), "girado a la izquierda: lo de arriba a la orilla "
                                                                     "izquierda")

print("9) Foto acostada «vertical bn»: sin girar y en gris")
antes, termino = mandar(jpg_marcado(1200, 900), mime="image/jpeg", texto="vertical bn")
t = nuevo_trabajo(antes)
f = forma_urf(t["documento"]) if t else None
paginas, diferencia = raster(t["documento"]) if t else (None, None)
print("     forma:", f)
revisar(termino and f and (parada(f), f["marca"]) == ("acostado", "arriba-izq"), "acostada y derecha en la hoja")
revisar(diferencia is not None and diferencia <= 3, f"en gris (diferencia entre canales {diferencia})")

print("10) Foto parada «horizontal»: girada a la izquierda")
antes, termino = mandar(jpg_marcado(900, 1200), mime="image/jpeg", texto="horizontal")
t = nuevo_trabajo(antes)
f = forma_urf(t["documento"]) if t else None
print("     forma:", f)
revisar(termino and f and (parada(f), f["marca"]) == ("acostado", "abajo-izq"), "girada a la izquierda")

print("11) Foto acostada en automática (la gira CUPS)")
antes, termino = mandar(jpg_marcado(1200, 900), mime="image/jpeg")
t = nuevo_trabajo(antes)
f = forma_urf(t["documento"]) if t else None
print("     forma:", f)
revisar(termino and f and parada(f) == "parado", "girada para llenar la hoja")

print("12) Sin papel: avisa, y cuando se pone papel sale")
CONTROL.write_text(json.dumps({"razones": ["media-empty-error"], "detener": True}))
antes = trabajos_brother()
srv_reloj = [time.time()]
srv.reloj = lambda: srv_reloj[0]
imprimir_tg(archivo_tg(m, pdf(1), nombre="Urgente.pdf"))
fin = time.time() + 40
avisado = False
while time.time() < fin and not avisado:
    srv.seguir()
    srv_reloj[0] += 5
    avisado = m.ha.ultimo()[1]["texto"].startswith("⏳")
    time.sleep(0.5)
revisar(avisado, "aviso de espera: " + m.ha.ultimo()[1]["texto"])
CONTROL.write_text(json.dumps({"segundos": 1}))
srv.reloj = time.time
revisar(esperar(srv), "después de poner papel, terminó")
revisar(m.ha.ultimo()[1]["texto"].startswith("✅ Impreso «Urgente»"), "aviso final: " + m.ha.ultimo()[1]["texto"])

print("13) Cancelar desde Telegram")
CONTROL.write_text(json.dumps({"detener": True}))
numero = imprimir_tg(archivo_tg(m, pdf(2), nombre="Cancelar.pdf"))
time.sleep(1.5)
srv.procesar("boton", boton(m.ha.comando(numero, "/impr_cancelar"), cb="cb2"))
revisar(esperar(srv, 30), "terminó después de cancelar")
revisar(m.ha.mensajes[(GRUPO, numero)]["texto"] == "🚫 Cancelado «Cancelar».",
        "aviso: " + m.ha.mensajes[(GRUPO, numero)]["texto"])
CONTROL.write_text(json.dumps({"segundos": 1}))

print("14) Impresora apagada (la Brother simulada no contesta): se cancela al pasar la espera")
os.kill(int((CONTROL.parent / "brother.pid").read_text().split()[0]), 15)
time.sleep(1)
reloj = [time.time()]
srv.reloj = lambda: reloj[0]
imprimir_tg(archivo_tg(m, pdf(1), nombre="Apagada.pdf"))
fin = time.time() + 90
while srv.hay_trabajos() and time.time() < fin:
    srv.seguir()
    reloj[0] += 60
    time.sleep(1)
print("     mensajes:", [t for t in m.ha.visibles()[-2:]])
revisar(not srv.hay_trabajos(), "ya no hay trabajos pendientes")
revisar(any(x.startswith("⏳ «Apagada» está esperando: la impresora no responde") for x in
            [mm["texto"] for mm in m.ha.mensajes.values()]), "avisó que no responde")
revisar("no lo sacó en 30 min y lo cancelé" in m.ha.ultimo()[1]["texto"], "aviso final: " + m.ha.ultimo()[1]["texto"])

print()
print("FALLAS:" if fallas else "Todo bien.", *fallas, sep="\n  ")
sys.exit(1 if fallas else 0)
