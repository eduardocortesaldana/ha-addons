"""Portal GAL simulado (estilo ASP.NET) para probar el flujo sin tocar el real.

Imita lo que se sabe del portal: login con usuario/contraseña y «Recordarme», un panel de
registro oculto con sus propios «Usuario», «Contraseña» y «Enviar», el código del ticket
precargado desde ?CODEBAR=, un botón «INICIAR» y la pantalla de datos con «Enviar».
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

RUTA = "/FACTURACION_GALCDMX/DEFAULTAPP.ASPX"
USUARIO = "AAA010101AAA"
RFC = "AAA010101AAA"
CONTRASENA = "secreta"
CODIGO_OK = "1234567890123"
CODIGO_FACTURADO = "1111111111111"
UUID = "1B2C3D4E-1111-2222-3333-444455556666"
TOTAL = "$915.60"

REGISTRO_OCULTO = """
<div id="pnlRegistro" style="display:none">
  <label>*Usuario:</label><input id="ctl00_cphMain_txtRegUsuario" name="ctl00$cphMain$txtRegUsuario">
  <label>* Contraseña:</label><input type="password" id="ctl00_cphMain_txtRegPassword">
  <input type="submit" value="Registrar"><input type="submit" value="Siguiente">
  <input type="submit" value="Enviar"><input type="button" value="Aceptar">
  <span>REGISTRO EXITOSO</span><span>Factura enviada con éxito</span>
</div>"""

LOGIN = """
<div id="pnlLogin">
  <label for="ctl00_cphMain_txtUsuario">Usuario</label>
  <input type="text" id="ctl00_cphMain_txtUsuario" name="ctl00$cphMain$txtUsuario">
  <label for="ctl00_cphMain_txtPassword">Contraseña</label>
  <input type="password" id="ctl00_cphMain_txtPassword" name="ctl00$cphMain$txtPassword">
  <input type="checkbox" id="chkRecordarme" name="chkRecordarme"><label for="chkRecordarme">Recordarme</label>
  <input type="submit" name="btnLogin" value="Iniciar Sesion">
  <a href="#">¡Registrate Aqui!</a> <a href="#">¿Olvidaste tu contraseña?</a>
</div>"""


# Como el portal real (captura del 12 dic 2026): se entra solo con el RFC en la barra de arriba;
# las cajas de usuario y contraseña existen, pero dentro de ventanas ocultas.
LOGIN_RFC = """
<div class="navbar">
  <input name="txtAccion" type="text" id="txtAccion" class="txtAccion" style="display:none">
  <input name="txt1USer" type="text" id="txt1USer" class="form-control searchbar txt1USer" placeholder="ESCRIBE TU RFC">
  <input type="submit" name="btnIniciaSesion2" value="ACEPTAR" id="btnIniciaSesion2">
  <input id="chRecordar" type="checkbox" name="chRecordar"><span>Recordarme</span>
</div>
<p>Facturación en Linea</p><p>CFDI 4.0</p><p>GRUPO GAL</p>
<div class="modal" style="display:none">
  <input name="txtUsername" type="text" id="txtUsername" placeholder="Usuario">
  <input name="txtpassword_user" type="password" id="txtpassword_user" placeholder="Contraseña">
  <input type="submit" name="LoginButton" value="Iniciar Sesion" id="LoginButton">
</div>"""

def ticket_html(codigo: str) -> str:
    return f"""
<div id="pnlTicket">
  <p>Bienvenido</p>
  <label>Código de cliente:</label><input id="ctl00_cphMain_txtCodigoCliente" value="102874" readonly>
  <label for="ctl00_cphMain_txtCodigoBarras">Código de facturación</label>
  <input type="text" id="ctl00_cphMain_txtCodigoBarras" name="ctl00$cphMain$txtCodigoBarras" value="{codigo}">
  <input type="submit" name="btnIniciar" value="INICIAR">
</div>"""


def datos_html(confirmar: bool) -> str:
    onclick = " onclick=\"return confirm('¿Desea generar la factura?');\"" if confirmar else ""
    return f"""
<div id="pnlDatos">
  <p>INGRESE LOS SIGUIENTES DATOS</p>
  <label>RFC:</label><input id="ctl00_cphMain_txtRFC" value="{RFC}" readonly>
  <label>Razón social:</label><input value="EMPRESA DE PRUEBA" readonly>
  <label>Uso CFDI:</label><select><option>G03 - Gastos en general</option></select>
  <table>
    <tr><td>REGULAR MIN. 87</td><td>40.000</td><td>22.89</td><td>{TOTAL}</td></tr>
    <tr><td>Total</td><td>{TOTAL}</td></tr>
  </table>
  <input type="hidden" name="ctl00$cphMain$txtCodigoBarras" value="{CODIGO_OK}">
  <input type="submit" name="btnAnterior" value="Anterior">
  <input type="submit" name="btnEnviar" value="Enviar"{onclick}>
</div>"""


def pagina(cuerpo: str, accion: str = RUTA) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Facturación GRUPO GAL</title></head>
<body><form method="post" action="{accion}">{cuerpo}{REGISTRO_OCULTO}</form>
<footer>Brentec 2021 · v1.2.0.45</footer></body></html>"""


@dataclass
class Estado:
    confirmar: bool = False          # «Enviar» pide confirm() de JavaScript
    exito_en_alerta: bool = False    # el éxito llega como alert() en vez de texto
    ignora_codebar: bool = False     # el link no precarga el código: hay que escribirlo
    solo_rfc: bool = False           # se entra solo con el RFC, como el portal real
    logins: int = 0
    envios: int = 0
    codigos_iniciados: list[str] = field(default_factory=list)


def arrancar(estado: Estado) -> tuple[ThreadingHTTPServer, str]:
    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silencio
            pass

        def _sesion(self) -> bool:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            return "sesion" in cookie and cookie["sesion"].value == "ok"

        def _html(self, cuerpo: str, cookie: str | None = None) -> None:
            datos = cuerpo.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(datos)))
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(datos)

        def _redirigir(self, destino: str, cookie: str | None = None) -> None:
            self.send_response(302)
            self.send_header("Location", destino)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):  # noqa: N802
            partes = urlsplit(self.path)
            if partes.path.upper() != RUTA.upper():
                self.send_error(404)
                return
            consulta = {k.upper(): v[0] for k, v in parse_qs(partes.query).items()}
            if not self._sesion():
                accion = RUTA + (f"?{partes.query}" if partes.query else "")
                self._html(pagina(LOGIN_RFC if estado.solo_rfc else LOGIN, accion))
                return
            precargado = "" if estado.ignora_codebar else consulta.get("CODEBAR", "")
            self._html(pagina(ticket_html(precargado)))

        def do_POST(self):  # noqa: N802
            largo = int(self.headers.get("Content-Length", 0))
            datos = {k: v[0] for k, v in parse_qs(self.rfile.read(largo).decode()).items()}
            if "btnIniciaSesion2" in datos:
                if datos.get("txt1USer", "").strip().upper() == RFC:
                    estado.logins += 1
                    self._redirigir(RUTA, cookie="sesion=ok; Path=/")
                    return
                self._html(pagina("<script>alert('El RFC no está registrado');</script>" + LOGIN_RFC))
                return
            if "btnLogin" in datos:
                if (datos.get("ctl00$cphMain$txtUsuario") == USUARIO
                        and datos.get("ctl00$cphMain$txtPassword") == CONTRASENA):
                    estado.logins += 1
                    # Como podría hacerlo el real: después del login se pierde el CODEBAR
                    self._redirigir(RUTA, cookie="sesion=ok; Path=/")
                    return
                self._html(pagina('<p class="error">Usuario o contraseña incorrectos</p>' + LOGIN))
                return
            if not self._sesion():
                self._html(pagina(LOGIN))
                return
            if "btnIniciar" in datos:
                codigo = datos.get("ctl00$cphMain$txtCodigoBarras", "").strip()
                estado.codigos_iniciados.append(codigo)
                if codigo == CODIGO_FACTURADO:
                    self._html(pagina("<p>El ticket ya fue facturado anteriormente.</p>" + ticket_html(codigo)))
                elif codigo != CODIGO_OK:
                    self._html(pagina("<p>El ticket no existe.</p>" + ticket_html(codigo)))
                else:
                    self._html(pagina(datos_html(estado.confirmar)))
                return
            if "btnEnviar" in datos:
                estado.envios += 1
                if estado.exito_en_alerta:
                    self._html(pagina(f"<p>Proceso terminado</p><script>alert('Factura generada correctamente. UUID {UUID}');</script>"))
                else:
                    self._html(pagina(
                        f"<h2>Factura generada correctamente</h2><p>Folio fiscal: {UUID}</p>"
                        "<p>Se envió a su correo.</p>"
                    ))
                return
            self._html(pagina(ticket_html("")))

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor, f"http://127.0.0.1:{servidor.server_port}{RUTA}"
