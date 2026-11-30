"""portal_hey.bajar con un navegador de verdad contra un portal falso local (sin salir a Internet).
Se salta si no está Playwright con su navegador."""
import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from estados import portal_hey  # noqa: E402

playwright = pytest.importorskip("playwright.sync_api")

FORM = """<!doctype html><html><head><title>Estados de Cuenta</title></head><body>
<h1>Descarga tu Estado de Cuenta</h1>
<input type="text" id="c1"> <input type="text" id="c2">
<span id="zona"><button type="submit" id="b">Descarga Documentos</button></span>
<label>Descargar XML <input type="checkbox" id="opt-in"></label>
<script>
function bajar(){ var a=document.createElement('a'); a.href='/archivo.pdf'; a.download='estado.pdf';
  document.body.appendChild(a); a.click();
  var x=document.createElement('a'); x.href='/archivo.xml'; x.download='estado.xml'; document.body.appendChild(x);
  setTimeout(function(){ x.click(); }, 500); }
document.getElementById('b').onclick = function(){ MODO };
EXTRA
</script></body></html>"""
MODOS = {
    "ok": "bajar();",
    "alerta": "alert('El documento no está disponible');",
    "nada": "console.log('nada');",
    "504dos": "fetch('/api/datoscliente/504dos').then(r=>{ if(!r.ok){ alert('Datos incorrectos'); } else { bajar(); } });",
    "504siempre": "fetch('/api/datoscliente/504siempre').then(r=>{ if(!r.ok){ alert('Datos incorrectos'); } else { bajar(); } });",
    "botontarde": "bajar();",
    "caducada": "",
}
EXTRAS = {"botontarde": "var z=document.getElementById('zona'); var h=z.innerHTML; z.innerHTML='';"
                        " setTimeout(function(){ z.innerHTML=h; document.getElementById('b').onclick=function(){ bajar(); }; }, 3000);"}
CADUCADA = "<!doctype html><html><head><title>Estados</title></head><body><p>La liga ha expirado.</p></body></html>"


class Portal(http.server.BaseHTTPRequestHandler):
    fallos = {"504dos": 2, "504siempre": 99}

    def log_message(self, *a):
        pass

    def _manda(self, codigo, tipo, cuerpo):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        ruta = self.path.split("?")[0]
        if ruta.startswith("/form/"):
            modo = ruta.split("/")[2]
            if modo == "caducada":
                return self._manda(200, "text/html; charset=utf-8", CADUCADA.encode())
            cuerpo = FORM.replace("MODO", MODOS[modo]).replace("EXTRA", EXTRAS.get(modo, ""))
            return self._manda(200, "text/html; charset=utf-8", cuerpo.encode())
        if ruta == "/archivo.pdf":
            return self._manda(200, "application/pdf", b"%PDF-1.4 falso\n%%EOF")
        if ruta == "/archivo.xml":
            return self._manda(200, "application/xml", b"<?xml version='1.0'?><cfdi/>")
        if ruta.startswith("/api/datoscliente/"):
            modo = ruta.rsplit("/", 1)[1]
            if self.fallos.get(modo, 0) > 0:
                self.fallos[modo] -= 1
                return self._manda(504, "text/html", b"<html>504 Gateway Time-out</html>")
            return self._manda(200, "application/json", json.dumps({"ok": True}).encode())
        self._manda(404, "text/plain", b"no")


@pytest.fixture(scope="module")
def portal():
    srv = http.server.HTTPServer(("127.0.0.1", 0), Portal)
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def navegador():
    with playwright.sync_playwright() as p:
        nav = p.chromium.launch(headless=True, chromium_sandbox=False, args=["--disable-dev-shm-usage"])
        yield nav
        nav.close()


def bajar(portal, navegador, modo, tmp_path, **kw):
    return portal_hey.bajar(f"{portal}/form/{modo}#/TOKENFALSO?hey=1", "123456789012", "55555",
                            diag_carpeta=tmp_path, diag_nombre=f"diag {modo}", navegador=navegador,
                            espera_archivo=4, pausa=1, **kw)


def test_descarga_pdf_y_xml(portal, navegador, tmp_path):
    archivos, intentos = bajar(portal, navegador, "ok", tmp_path)
    assert intentos == 1
    assert sorted(t for _, _, t in archivos) == ["PDF", "XML"]
    assert archivos[0][1].startswith(b"%PDF")


def test_boton_que_tarda(portal, navegador, tmp_path):
    archivos, _ = bajar(portal, navegador, "botontarde", tmp_path)
    assert any(t == "PDF" for _, _, t in archivos)


def test_504_reintenta_y_logra(portal, navegador, tmp_path):
    Portal.fallos["504dos"] = 2
    archivos, intentos = bajar(portal, navegador, "504dos", tmp_path)
    assert intentos == 3 and any(t == "PDF" for _, _, t in archivos)


def test_504_siempre_falla_con_explicacion(portal, navegador, tmp_path):
    with pytest.raises(portal_hey.Falla) as e:
        bajar(portal, navegador, "504siempre", tmp_path)
    texto = str(e.value)
    assert "Datos incorrectos" in texto and "504" in texto and "3 intentos" in texto
    assert "123456789012" not in texto and "55555" not in texto and "TOKENFALSO" not in texto
    diag = (tmp_path / "diag 504siempre.txt").read_text(encoding="utf-8")
    assert "tras el clic (intento 3)" in diag and "123456789012" not in diag and "TOKENFALSO" not in diag
    assert not (tmp_path / "diag 504siempre.png").exists()


def test_alerta_sin_5xx_no_reintenta(portal, navegador, tmp_path):
    with pytest.raises(portal_hey.Falla) as e:
        bajar(portal, navegador, "alerta", tmp_path)
    assert "El documento no está disponible" in str(e.value) and "intentos" not in str(e.value)


def test_silencio(portal, navegador, tmp_path):
    with pytest.raises(portal_hey.Falla) as e:
        bajar(portal, navegador, "nada", tmp_path, foto=True)
    assert "no respondió nada al clic" in str(e.value)
    assert (tmp_path / "diag nada.png").exists()


def test_liga_caducada(portal, navegador, tmp_path):
    with pytest.raises(portal_hey.LigaCaducada):
        bajar(portal, navegador, "caducada", tmp_path, espera_formulario=8)
