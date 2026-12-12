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

# ---------------------------------------------------------------- GAL real: FacturacionV40.aspx
RUTA_V40 = "/FACTURACION_GALCDMX/FacturacionV40.aspx"
CORREO = "facturas@ejemplo.com"
CODIGO_OTRO = "9999999999999"

POSTBACK = """<input type="hidden" name="__EVENTTARGET" value=""><input type="hidden" name="__EVENTARGUMENT" value="">
<script>function __doPostBack(t, a) { var f = document.forms[0]; f.__EVENTTARGET.value = t; f.__EVENTARGUMENT.value = a; f.submit(); }</script>"""


def enlace(id_: str, texto: str, clase: str = "btn btn-primary") -> str:
    return (f'<a id="ContentPlaceHolder1_{id_}" class="{clase}" style="display:block" '
            f"href=\"javascript:__doPostBack('ctl00$ContentPlaceHolder1${id_}','')\"><i class=\"icon\"></i><br>{texto}</a>")


def v40_html(notas: list[str], ventana: bool, mensaje: str = "") -> str:
    filas = "".join(
        f'<tr><td><input type="image" id="ContentPlaceHolder1_dgvNotasV33_btnView_{i}" alt=""></td>'
        f"<td>{n}</td><td>23079 REGULAR MIN. 87 OCTANOS</td><td>40</td><td>19.81433</td><td>915.6</td><td>0</td></tr>"
        for i, n in enumerate(notas)
    )
    total = f"{round(915.6 * len(notas), 2):g}"
    mostrar = "block" if ventana else "none"
    return f"""
<div class="menu"><a href="#">Facturación 4.0</a> <a href="#">Consultar facturas</a> <a href="#">Salir</a></div>
<h3>FACTURACIÓN 4.0</h3><h2>Codigo de cliente: 81733</h2>
<div><b>Nombre:</b> EMPRESA DE PRUEBA<br><b>RFC:</b> {RFC}<br><b>Correo:</b> {CORREO}</div>
<p>Código de facturación</p>
<input type="text" id="ContentPlaceHolder1_txtnota_facturacion_codigo" name="ctl00$ContentPlaceHolder1$txtnota_facturacion_codigo" class="form-control txtnota_facturacion_codigo">
{enlace("btnVerificaCodigo", "Calcular", "btn btn-success")}
<p>Datos a facturar</p>
<table id="ContentPlaceHolder1_dgvNotasV33"><tr><th></th><th>NotaID</th><th>Producto</th><th>Volumen</th><th>Precio</th><th>Total</th><th>Descuento</th></tr>{filas}</table>
<p><b>SUB TOTAL: 792.57</b><br><b>TOTAL IVA: 123.03</b><br><b>TOTAL DESCUENTO: 0</b><br><b>TOTAL IMPORTE: {total}</b></p>
<span class="span_btnFacturar">{enlace("btnFacturar", "Facturar")}</span>
{enlace("btnCancelarfactura", "Cancelar", "btn btn-default")}
<div class="ayuda"><p>¿Cómo facturar?</p>
  <table><tr><td>250743389</td><td>34006 DIESEL</td><td>$1,150.00</td></tr><tr><td>Total:</td><td>$1,250.00</td></tr></table>
  <p>...3234456567878989 ...sajasjk</p><p>5. Haz clic en Facturar</p></div>
{mensaje}
<div id="modal_confirmar" class="modal" style="display:none"><p>¿Realmente desea eliminar la nota seleccionada?</p>
  {enlace("btnConfirmar", "Aceptar")}</div>
<div id="modal_confirmar_factura" class="modal" style="display:{mostrar}">
  <p>Para finalizar complete el siguiente formulario</p>
  <label>Folio:</label> <span>A-1234</span> <label>Fecha:</label> <input id="ContentPlaceHolder1_txtFechaFact" value="12/12/2026" disabled>
  <label>Cuenta de Pago</label> <input id="ContentPlaceHolder1_txtCuentaPago" name="ctl00$ContentPlaceHolder1$txtCuentaPago">
  <label>Regimen Fiscal:</label> <span>601 General de Ley Personas Morales</span>
  <label>Tipo de Relacion:</label>
  <select id="ContentPlaceHolder1_cmbtipoRelacion"><option value="0">-- Seleccione --</option>
    <option>04 Sustitucion de los CFDI previos</option><option>06 Factura generada por los traslados previos</option></select>
  <label>Documento Relacionado:</label> <input id="ContentPlaceHolder1_txtUUID">
  <input type="checkbox" id="ContentPlaceHolder1_chkEnviar" name="ctl00$ContentPlaceHolder1$chkEnviar" checked> <label>Enviar Facturas</label>
  <table><tr><td><input type="checkbox" checked></td><td>{CORREO}</td></tr></table>
  <div>{enlace("LinkButton1", "Cancelar", "btn btn-default")}</div>
  <div>{enlace("btnFacturarFinProceso", "Aceptar")}</div>
  <div style="display:none">{enlace("btnEjecutabotonEnvio", "Aceptar")}</div>
</div>
{POSTBACK}"""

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
    gal_v40: bool = False            # el flujo real: FacturacionV40 → «Facturar» → ventana → «Aceptar»
    pierde_codebar: bool = False     # (gal_v40) tras iniciar sesión no trae el ticket: hay que «Calcular»
    sin_ventana: bool = False        # (gal_v40) «Facturar» no abre la ventana para terminar
    lista: list[str] = field(default_factory=list)  # (gal_v40) tickets en «Datos a facturar»
    facturar_clics: int = 0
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
            consulta = {k.upper(): v[0] for k, v in parse_qs(partes.query).items()}
            if partes.path.upper() == RUTA_V40.upper():
                if not self._sesion():
                    self._redirigir(RUTA)
                    return
                codigo = consulta.get("CODEBAR", "")
                if codigo == CODIGO_OK and codigo not in estado.lista:
                    estado.lista.append(codigo)
                self._html(pagina(v40_html(estado.lista, False), RUTA_V40))
                return
            if partes.path.upper() != RUTA.upper():
                self.send_error(404)
                return
            if not self._sesion():
                accion = RUTA + (f"?{partes.query}" if partes.query else "")
                self._html(pagina(LOGIN_RFC if (estado.solo_rfc or estado.gal_v40) else LOGIN, accion))
                return
            if estado.gal_v40:
                codigo = "" if estado.pierde_codebar else consulta.get("CODEBAR", "")
                self._redirigir(RUTA_V40 + (f"?CODEBAR={codigo}" if codigo else ""))
                return
            precargado = "" if estado.ignora_codebar else consulta.get("CODEBAR", "")
            self._html(pagina(ticket_html(precargado)))

        def do_POST(self):  # noqa: N802
            largo = int(self.headers.get("Content-Length", 0))
            datos = {k: v[0] for k, v in parse_qs(self.rfile.read(largo).decode()).items()}
            if "btnIniciaSesion2" in datos:
                if datos.get("txt1USer", "").strip().upper() == RFC:
                    estado.logins += 1
                    if estado.gal_v40:
                        codigo = {k.upper(): v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}.get("CODEBAR", "")
                        destino = RUTA_V40 + ("" if estado.pierde_codebar or not codigo else f"?CODEBAR={codigo}")
                        self._redirigir(destino, cookie="sesion=ok; Path=/")
                    else:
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
            objetivo = datos.get("__EVENTTARGET", "").rsplit("$", 1)[-1]
            if objetivo == "btnVerificaCodigo":
                codigo = datos.get("ctl00$ContentPlaceHolder1$txtnota_facturacion_codigo", "").strip()
                estado.codigos_iniciados.append(codigo)
                mensaje = ""
                if codigo == CODIGO_FACTURADO:
                    mensaje = "<script>alert('El ticket ya fue facturado anteriormente.');</script>"
                elif codigo != CODIGO_OK:
                    mensaje = "<p>El código de facturación no existe.</p>"
                elif codigo not in estado.lista:
                    estado.lista.append(codigo)
                self._html(pagina(v40_html(estado.lista, False, mensaje), RUTA_V40))
                return
            if objetivo == "btnFacturar":
                estado.facturar_clics += 1
                self._html(pagina(v40_html(estado.lista, not estado.sin_ventana), RUTA_V40))
                return
            if objetivo in ("btnFacturarFinProceso", "btnEjecutabotonEnvio"):
                estado.envios += 1
                estado.lista.clear()
                self._html(pagina(
                    f"<h3>La factura se generó correctamente</h3><p>Folio fiscal: {UUID}</p>" + v40_html([], False),
                    RUTA_V40,
                ))
                return
            if objetivo:
                self._html(pagina(f"<p>Error: botón inesperado {objetivo}</p>" + v40_html(estado.lista, False), RUTA_V40))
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
