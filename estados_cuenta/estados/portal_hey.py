"""Descarga del estado de cuenta desde el portal de Hey (miecu.hey.inc) con un navegador sin cabeza.

Viene de la herramienta de escritorio probar-hey (nov 2026). Reglas:
  - La liga la da el correo ya verificado (ver servicio.py); aquí solo se abre esa liga, en un contexto
    nuevo y vacío, y se cierra al terminar. Nada queda guardado en el navegador.
  - Los datos de identidad solo se escriben en los dos campos del formulario. Nunca van al registro,
    al diagnóstico ni a las excepciones; el token de la liga tampoco.
  - Si el servidor del banco falla (5xx, que la página tapa con «Datos incorrectos»), se insiste con
    la misma liga hasta `intentos` veces.
"""
import logging
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger("estados-cuenta")

CAMPOS = ", ".join(f"input{t}:visible" for t in (
    ":not([type])", "[type=text]", "[type=tel]", "[type=number]", "[type=email]", "[type=password]"))
CADUCA = re.compile(r"expir|caduc|vencid|ya no (?:es|est[aá]) disponible|no es v[aá]lid", re.I)


class Falla(Exception):
    """Algo salió mal de una forma que se puede explicar (sin datos del cliente)."""


class LigaCaducada(Falla):
    pass


# ---------------------------------------------------------------- texto sin datos
def discreto(texto, largo=300):
    """Texto para el diagnóstico sin datos: tapa números largos (cuentas, CP) y cadenas tipo token."""
    texto = " ".join(str(texto).split())
    texto = re.sub(r"[A-Za-z0-9_%=+/-]{24,}", "[…]", texto)
    texto = re.sub(r"\d{5,}", "#####", texto)
    return texto[:largo]


def tapar(texto, secretos):
    """Quita del texto los datos de identidad, por si alguno se colara (p. ej. en un error del navegador)."""
    texto = str(texto)
    for s in secretos or ():
        if s and len(str(s).strip()) >= 3:
            texto = texto.replace(str(s).strip(), "[dato]")
    return texto


def discreto_lineas(texto, secretos=(), largo=3000):
    """Como discreto, pero conserva los renglones (para el texto visible de la página)."""
    texto = tapar(texto, secretos)
    lineas = [re.sub(r"\d{5,}", "#####", re.sub(r"[A-Za-z0-9_%=+/-]{24,}", "[…]", l)) for l in texto.splitlines()]
    return "\n".join(lineas)[:largo]


def ruta_discreta(url):
    p = urlparse(url)
    partes = [s if len(s) < 24 else "[…]" for s in p.path.split("/")]
    return f"{p.hostname}{'/'.join(partes)}" + ("?…" if p.query else "")


def tipo_de(datos):
    inicio = datos[:256].lstrip().lower()
    if inicio.startswith(b"%pdf"):
        return "PDF"
    if inicio.startswith(b"pk"):
        return "ZIP"
    if inicio.startswith((b"<!doctype html", b"<html")):
        return "HTML"
    if inicio.startswith(b"<"):
        return "XML"
    return "desconocido"


# ---------------------------------------------------------------- bitácora del portal
class Bitacora:
    """Lo que el portal dice y responde: avisos (alert) y respuestas del servidor, por fase e intento."""

    def __init__(self):
        self.avisos, self.respuestas, self.intento, self.fase = [], [], 1, "al abrir"

    def vigilar(self, pg):
        pg.on("dialog", self._dialogo)
        pg.on("response", self._respuesta)

    def _dialogo(self, d):
        self.avisos.append((self.intento, self.fase, f"{d.type} «{discreto(d.message, 200)}»"))
        try:
            d.dismiss()
        except Exception:  # noqa: BLE001
            pass

    def _respuesta(self, r):
        try:   # solo la referencia; el cuerpo se lee después, fuera del evento
            if r.request.resource_type in ("document", "xhr", "fetch", "other") and len(self.respuestas) < 60:
                self.respuestas.append((self.intento, self.fase, r))
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _etiqueta(i, f):
        return f if i == 1 else f"{f} (intento {i})"

    def avisos_de(self, intento, fase=None):
        return [t for i, f, t in self.avisos if i == intento and (fase is None or f == fase)]

    def lineas(self, intento=None, fase=None):
        salida = []
        for i, f, r in self.respuestas:
            if (intento is not None and i != intento) or (fase is not None and f != fase):
                continue
            try:
                ct = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                if ct == "application/pdf":
                    continue
                cuerpo = ""
                if ct.startswith("text/") or "json" in ct or "xml" in ct:
                    try:
                        cuerpo = discreto(re.sub(r"<[^>]+>", " ", r.text()), 240)
                    except Exception:  # noqa: BLE001
                        cuerpo = "(sin cuerpo legible)"
                salida.append(f"{self._etiqueta(i, f)}: {r.request.method} {ruta_discreta(r.url)} → "
                              f"{r.status} {ct or '?'}" + (f"  {cuerpo}" if cuerpo else ""))
            except Exception:  # noqa: BLE001
                pass
        return salida

    def lineas_de_avisos(self):
        return [f"{self._etiqueta(i, f)}: {t}" for i, f, t in self.avisos]

    def fallo_del_banco(self, intento):
        """True si el servidor del banco falló (5xx) y la página lo tapó con un aviso."""
        estados = [r.status for i, f, r in self.respuestas if i == intento and f == "tras el clic"]
        return any(s >= 500 for s in estados) and bool(self.avisos_de(intento, "tras el clic"))

    def resumen(self, intento):
        partes = []
        avisos = self.avisos_de(intento, "tras el clic")
        if avisos:
            partes.append("el portal avisó: " + " | ".join(avisos)[:160])
        tras = [l.split(": ", 1)[1] for l in self.lineas(intento, "tras el clic")]
        raras = [l for l in tras if not re.search(r" → 2\d\d text/html$", l)]
        if raras:
            partes.append("el servidor respondió: " + " | ".join(raras)[:200])
        elif tras:
            partes.append("el servidor solo devolvió páginas, ningún archivo")
        else:
            partes.append("el servidor no respondió nada al clic")
        if intento > 1:
            partes.append(f"{intento} intentos")
        return "; ".join(partes)


# ---------------------------------------------------------------- el formulario
def _texto(page):
    try:
        return page.inner_text("body", timeout=3000)
    except Exception:  # noqa: BLE001
        return ""


def _cuenta_inputs(marco):
    try:
        return marco.locator("input:visible").count()
    except Exception:  # noqa: BLE001
        return 0


def esperar_formulario(page, segundos):
    inicio = time.time()
    while time.time() - inicio < segundos:
        for marco in page.frames:   # el formulario puede venir dentro de un marco
            try:
                if marco.locator(CAMPOS).count() >= 2:
                    return marco
            except Exception:  # noqa: BLE001
                pass
        if time.time() - inicio > 6 and not any(_cuenta_inputs(f) for f in page.frames):
            if CADUCA.search(_texto(page)):
                raise LigaCaducada("la página dice que la liga ya no sirve")
        page.wait_for_timeout(500)
    if CADUCA.search(_texto(page)):
        raise LigaCaducada("la página dice que la liga ya no sirve")
    raise Falla("no apareció el formulario con los dos campos")


def escribir(campo, valor):
    campo.fill(valor)
    if re.sub(r"\D", "", campo.input_value()) != re.sub(r"\D", "", valor):
        campo.fill("")
        campo.press_sequentially(valor, delay=60)   # campos con máscara que no aceptan pegado


def marcar_xml(marco):
    try:
        caja = marco.get_by_label(re.compile(r"\bxml\b", re.I))
        if caja.count():
            caja.first.check()
            return True
    except Exception:  # noqa: BLE001
        pass
    cajas = marco.locator("input[type=checkbox]:visible")
    if cajas.count() == 1 and re.search(r"\bxml\b", marco.locator("body").inner_text(), re.I):
        cajas.first.check()
        return True
    return False   # si hay varias casillas no adivina: podría aceptar algo sin querer


def boton_descarga(marco, segundos=12):
    """El botón que descarga. Nunca algo que diga XML: eso es la casilla, y darle clic la desmarcaría."""
    nombres = (re.compile(r"descarga\s+documentos", re.I),
               re.compile(r"descarg|revisar|consultar|ver\s+(?:mi\s+)?estado", re.I))
    fin = time.time() + segundos
    while True:
        for nombre in nombres:
            for loc in (marco.get_by_role("button", name=nombre), marco.get_by_role("link", name=nombre)):
                try:
                    for i in range(loc.count()):
                        c = loc.nth(i)
                        if c.is_visible() and not re.search(r"\bxml\b", c.inner_text() or "", re.I):
                            return c
                except Exception:  # noqa: BLE001 - la página se está redibujando
                    pass
        if time.time() > fin:
            raise Falla("no encontré el botón de descarga")
        marco.wait_for_timeout(500)


def diagnostico(page, carpeta, nombre, bitacora, foto=False, secretos=()):
    """Descripción de la página sin lo escrito en los campos. La foto (opcional) va con los campos vacíos."""
    try:
        carpeta = Path(carpeta)
        carpeta.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        return
    for marco in page.frames:
        try:
            marco.evaluate("() => document.querySelectorAll('input, textarea').forEach(e => {"
                           " if (!['checkbox','radio','submit','button','hidden'].includes(e.type)) e.value = ''; })")
        except Exception:  # noqa: BLE001
            pass
    if foto:
        try:
            page.screenshot(path=str(carpeta / f"{nombre}.png"), full_page=True)
        except Exception:  # noqa: BLE001
            pass
    try:
        lineas = [f"Página: {urlparse(page.url).hostname}  (sin token)", f"Título: {page.title()}", ""]
        for i, marco in enumerate(page.frames):
            for c in marco.locator("input, button, select, textarea, a[role=button]").all()[:40]:
                tag, tipo, nom, ident, ph, aria, texto, vis = c.evaluate(
                    "e => [e.tagName.toLowerCase(), e.type||'', e.name||'', e.id||'', e.placeholder||'',"
                    " e.getAttribute('aria-label')||'', (e.innerText||e.value||'').slice(0,40), !!e.offsetParent]")
                if tag in ("input", "textarea", "select") and tipo not in ("submit", "button", "checkbox", "radio"):
                    texto = ""
                lineas.append(f"[marco {i}] {tag} type={tipo} name={nom} id={ident} "
                              f"placeholder={ph!r} aria={aria!r} texto={texto!r} visible={vis}")
        lineas += ["", "Avisos del portal (alert/confirm):"] + (bitacora.lineas_de_avisos() or ["(ninguno)"])
        lineas += ["", "Respuestas del servidor (sin lo que se envió; números largos y tokens tapados):"]
        lineas += bitacora.lineas() or ["(ninguna)"]
        lineas += ["", "Texto visible de la página:", discreto_lineas(_texto(page), secretos)]
        (carpeta / f"{nombre}.txt").write_text(tapar("\n".join(lineas), secretos), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- descarga
def bajar(liga, cuenta, dato2, xml=True, diag_carpeta=None, diag_nombre="diagnostico", foto=False,
          espera_formulario=40, espera_archivo=90, intentos=3, pausa=25, navegador=None):
    """Abre la liga, llena el formulario y devuelve ([(nombre_sugerido, bytes, tipo), ...], intentos_usados).

    Lanza Falla (con una explicación sin datos) o LigaCaducada. `navegador` sirve para las pruebas
    (un Browser de Playwright ya abierto); si no, se abre y cierra uno aquí.
    """
    if navegador is not None:
        return _bajar_con(navegador, liga, cuenta, dato2, xml, diag_carpeta, diag_nombre, foto,
                          espera_formulario, espera_archivo, intentos, pausa)
    from playwright.sync_api import sync_playwright  # importado aquí: el resto del servicio no lo necesita

    with sync_playwright() as p:
        nav = p.chromium.launch(headless=True, chromium_sandbox=False, args=["--disable-dev-shm-usage"])
        try:
            return _bajar_con(nav, liga, cuenta, dato2, xml, diag_carpeta, diag_nombre, foto,
                              espera_formulario, espera_archivo, intentos, pausa)
        finally:
            nav.close()


def _bajar_con(nav, liga, cuenta, dato2, xml, diag_carpeta, diag_nombre, foto,
               espera_formulario_s, espera_archivo, intentos, pausa):
    bajadas, pdfs = [], []
    bitacora = Bitacora()

    def vigilar(pg):
        pg.on("download", lambda d: bajadas.append(d))
        pg.on("response", lambda r: pdfs.append(r)
              if "application/pdf" in (r.headers.get("content-type") or "").lower() else None)
        pg.on("popup", vigilar)   # si el PDF se abre en otra pestaña
        bitacora.vigilar(pg)

    ctx = nav.new_context(accept_downloads=True, locale="es-MX")
    page = ctx.new_page()
    vigilar(page)
    try:
        for intento in range(1, intentos + 1):
            bitacora.intento, bitacora.fase = intento, "al abrir"
            page.goto(liga, wait_until="domcontentloaded", timeout=60000)
            marco = esperar_formulario(page, espera_formulario_s)
            campos = marco.locator(CAMPOS)
            bitacora.fase = "al llenar"
            escribir(campos.nth(0), cuenta)
            escribir(campos.nth(1), dato2)
            con_xml = marcar_xml(marco) if xml else False
            bitacora.fase = "tras el clic"
            boton_descarga(marco).click()
            fin = time.time() + espera_archivo
            while not bajadas and not pdfs and not bitacora.avisos_de(intento) and time.time() < fin:
                page.wait_for_timeout(500)   # un aviso del portal (alert) corta la espera
            if bajadas or pdfs:
                page.wait_for_timeout(8000)  # por si viene un segundo archivo (el XML)
                break
            page.wait_for_timeout(1500)      # que alcance a llegar la respuesta del servidor, si la hay
            if intento < intentos and bitacora.fallo_del_banco(intento):
                log.info("El portal no contestó a tiempo (intento %d); reintento en %d s.", intento, pausa)
                time.sleep(pausa)
                continue
            raise Falla("di clic en descargar pero no llegó ningún archivo (" + bitacora.resumen(intento) + ")")
        archivos = []
        with tempfile.TemporaryDirectory() as tmp:
            for n, d in enumerate(bajadas):
                destino = Path(tmp) / f"bajada-{n}"
                d.save_as(str(destino))
                datos = destino.read_bytes()
                archivos.append((d.suggested_filename or "estado", datos, tipo_de(datos)))
        if not archivos:   # el PDF se abrió en pantalla en vez de descargarse
            for r in pdfs:
                datos = r.body()
                archivos.append((Path(urlparse(r.url).path).name or "estado.pdf", datos, tipo_de(datos)))
        if not any(t in ("PDF", "ZIP") for _, _, t in archivos):
            raise Falla("el banco devolvió algo que no es el PDF del estado")
        if xml and not con_xml:
            log.info("El portal no mostró la casilla de XML esta vez.")
        return archivos, bitacora.intento
    except LigaCaducada:
        raise
    except Exception:
        if diag_carpeta:
            diagnostico(page, diag_carpeta, diag_nombre, bitacora, foto, secretos=(cuenta, dato2))
        raise
    finally:
        ctx.close()
