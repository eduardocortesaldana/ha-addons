"""Mercado Libre: la autorización (OAuth con PKCE) y lo único que el add-on consulta: tu usuario, tus ventas recientes,
cada envío y su etiqueta y, para avisar del stock, tus publicaciones. No cambia nada en tu cuenta; lo único que
Mercado Libre anota es que la etiqueta se descargó.

Los tokens viven en la memoria del add-on (/data). El de acceso dura 6 horas y se renueva solo un poco antes; cada
renovación trae un refresh token nuevo y Mercado Libre solo acepta el último, así que se guarda en cuanto llega."""
import base64
import hashlib
import io
import logging
import re
import secrets
import time
import zipfile
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

log = logging.getLogger("ventas")

API = "https://api.mercadolibre.com"
MARGEN_RENOVAR = 600            # se renueva si al token de acceso le quedan menos de 10 minutos
MAX_ETIQUETA = 20 * 1024 * 1024  # lo más que acepta el add-on Impresión
ID_PUBLICACION = re.compile(r"^[A-Z]{2,4}\d{4,20}$")   # MLM1234567890


class ErrorMl(RuntimeError):
    """Mercado Libre no contestó o contestó algo que no sirve: se reintenta en la próxima vuelta."""


class SinAutorizacion(ErrorMl):
    """Hace falta autorizar la app (la primera vez, o porque la autorización se venció o se revocó)."""


class EtiquetaNoLista(ErrorMl):
    """Mercado Libre todavía no entrega la etiqueta de ese envío."""


class SinPermiso(ErrorMl):
    """La app no tiene el permiso de esa parte de Mercado Libre (por ejemplo, el de publicaciones para ver el stock)."""


def reto_de(verificador):
    """El code_challenge S256 de un code_verifier (RFC 7636)."""
    digest = hashlib.sha256(verificador.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def pkce():
    """(code_verifier, code_challenge) nuevos."""
    verificador = secrets.token_urlsafe(72)[:96]
    return verificador, reto_de(verificador)


def liga_autorizacion(sitio, app_id, redirect_uri, state, reto=None):
    params = {"response_type": "code", "client_id": app_id, "redirect_uri": redirect_uri, "state": state}
    if reto:
        params.update(code_challenge=reto, code_challenge_method="S256")
    return f"{sitio.rstrip('/')}/authorization?{urlencode(params)}"


def leer_codigo(texto):
    """De lo que pegaste en ml_autorizacion: (código, state). Sirve la dirección completa a la que te mandó Mercado
    Libre o solo el código («TG-…»). (None, None) si no lo encuentra."""
    t = str(texto or "").strip()
    if not t:
        return None, None
    if "code=" in t:
        consulta = urlsplit(t).query if "://" in t else t.split("?", 1)[-1]
        q = parse_qs(consulta)
        codigo = (q.get("code") or [""])[0].strip()
        return (codigo or None), ((q.get("state") or [None])[0])
    if re.fullmatch(r"TG-[A-Za-z0-9._\-]+", t):
        return t, None
    return None, None


class MercadoLibre:
    def __init__(self, app_id, clave_secreta, redirect_uri, tokens, guardar=lambda: None, sesion=None,
                 reloj=time.time):
        self.app_id = str(app_id)
        self.clave = clave_secreta
        self.redirect_uri = redirect_uri
        self.tokens = tokens        # la sección «ml» del estado: se cambia aquí y se guarda con `guardar`
        self.guardar = guardar
        self.s = sesion or requests.Session()
        self.reloj = reloj

    # ------------------------------------------------------------------ tokens
    @property
    def autorizado(self):
        return bool(self.tokens.get("refresh_token") or self.tokens.get("access_token"))

    def olvidar(self):
        self.tokens.clear()
        self.guardar()

    def _pedir_token(self, datos):
        datos = {"client_id": self.app_id, "client_secret": self.clave, **datos}
        try:
            r = self.s.post(f"{API}/oauth/token", data=datos, timeout=30,
                            headers={"accept": "application/json",
                                     "content-type": "application/x-www-form-urlencoded"})
        except requests.RequestException as e:
            raise ErrorMl(f"no contestó al pedir el token ({type(e).__name__})") from e
        try:
            cuerpo = r.json()
        except ValueError:
            cuerpo = {}
        if not isinstance(cuerpo, dict):
            cuerpo = {}
        if not r.ok:
            error = str(cuerpo.get("error") or f"respuesta {r.status_code}")
            detalle = str(cuerpo.get("error_description") or cuerpo.get("message") or "")[:200]
            texto = f"{error}: {detalle}" if detalle else error
            if error == "invalid_grant":
                raise SinAutorizacion(texto)
            if error == "invalid_client":
                raise ErrorMl(f"{texto} (revisa ml_app_id y ml_clave_secreta)")
            raise ErrorMl(texto)
        if not cuerpo.get("access_token"):
            raise ErrorMl("la respuesta del token no trae access_token")
        self.tokens.update(
            access_token=cuerpo["access_token"],
            refresh_token=cuerpo.get("refresh_token") or self.tokens.get("refresh_token"),
            expira=self.reloj() + int(cuerpo.get("expires_in") or 21600),
            user_id=cuerpo.get("user_id") or self.tokens.get("user_id"))
        self.guardar()

    def canjear(self, codigo, verificador=None):
        """Cambia el código de la autorización por los tokens (SinAutorizacion si caducó o ya se usó)."""
        datos = {"grant_type": "authorization_code", "code": codigo, "redirect_uri": self.redirect_uri}
        if verificador:
            datos["code_verifier"] = verificador
        self._pedir_token(datos)

    def _renovar(self):
        refresh = self.tokens.get("refresh_token")
        if not refresh:
            self.olvidar()
            raise SinAutorizacion("no hay refresh token (¿la app tiene acceso sin conexión, offline_access?)")
        try:
            self._pedir_token({"grant_type": "refresh_token", "refresh_token": refresh})
        except SinAutorizacion:
            self.olvidar()
            raise
        log.info("Token de Mercado Libre renovado.")

    def renovar(self):
        """Pide un token de acceso nuevo ya (por si la app acaba de recibir un permiso y el token es de antes)."""
        self._renovar()

    def _token(self):
        if not self.autorizado:
            raise SinAutorizacion("falta autorizar la app")
        vence = float(self.tokens.get("expira") or 0)
        if not self.tokens.get("access_token") or self.reloj() > vence - MARGEN_RENOVAR:
            self._renovar()
        return self.tokens["access_token"]

    # ------------------------------------------------------------------ consultas
    def _pedir(self, ruta, params=None, cabeceras=None, timeout=30):
        """GET con el token; si Mercado Libre lo rechaza (401), lo renueva una vez y repite."""
        for intento in (1, 2):
            h = {"Authorization": f"Bearer {self._token()}", **(cabeceras or {})}
            try:
                r = self.s.get(f"{API}{ruta}", params=params, headers=h, timeout=timeout)
            except requests.RequestException as e:
                raise ErrorMl(f"no contestó ({type(e).__name__})") from e
            if r.status_code == 401 and intento == 1:
                self._renovar()
                continue
            return r
        return r

    @staticmethod
    def _revisar(r, ruta):
        if r.ok:
            return
        if r.status_code == 401:
            raise SinAutorizacion("rechazó el token")
        if r.status_code == 403:
            raise SinPermiso("no deja ver esto: revisa los permisos de la app en Mercado Libre")
        if r.status_code == 429:
            raise ErrorMl("pidió esperar (demasiadas consultas)")
        raise ErrorMl(f"respuesta {r.status_code} en {ruta}")

    def _json(self, ruta, params=None, cabeceras=None):
        r = self._pedir(ruta, params, cabeceras)
        self._revisar(r, ruta)
        try:
            return r.json()
        except ValueError as e:
            raise ErrorMl(f"respuesta que no es JSON en {ruta}") from e

    def yo(self):
        d = self._json("/users/me")
        if not isinstance(d, dict) or not d.get("id"):
            raise ErrorMl("no dijo quién eres (users/me)")
        return d

    def ventas(self, vendedor, limite=50):
        """Tus órdenes más recientes, la más nueva primero (pagadas, canceladas o sin pagar todavía)."""
        d = self._json("/orders/search", {"seller": vendedor, "sort": "date_desc", "limit": int(limite)})
        resultados = d.get("results") if isinstance(d, dict) else None
        if not isinstance(resultados, list):
            raise ErrorMl("la búsqueda de ventas no trajo resultados")
        return resultados

    def envio(self, envio_id):
        d = self._json(f"/shipments/{int(envio_id)}", cabeceras={"x-format-new": "true"})
        if not isinstance(d, dict):
            raise ErrorMl("el envío no vino como se esperaba")
        return d

    def plazos(self, envio_id):
        """Los plazos de un envío (/shipments/…/lead_time). Ahí viene el día límite de despacho
        (estimated_handling_limit), que el envío a secas no siempre trae."""
        d = self._json(f"/shipments/{int(envio_id)}/lead_time", cabeceras={"x-format-new": "true"})
        if not isinstance(d, dict):
            raise ErrorMl("los plazos del envío no vinieron como se esperaba")
        return d["lead_time"] if isinstance(d.get("lead_time"), dict) else d

    def sla(self, envio_id):
        """El plazo máximo de despacho de un envío (/shipments/…/sla): expected_date es hasta cuándo hay que
        despacharlo."""
        d = self._json(f"/shipments/{int(envio_id)}/sla", cabeceras={"x-format-new": "true"})
        if not isinstance(d, dict):
            raise ErrorMl("el plazo de despacho del envío no vino como se esperaba")
        return d

    def publicaciones(self, vendedor, maximo=1000):
        """Los números de todas tus publicaciones (activas, pausadas y finalizadas). Pide el permiso de
        publicaciones."""
        ids, desde = [], 0
        while desde < maximo:
            d = self._json(f"/users/{int(vendedor)}/items/search", {"limit": 50, "offset": desde})
            resultados = d.get("results") if isinstance(d, dict) else None
            if not isinstance(resultados, list):
                raise ErrorMl("la lista de publicaciones no vino como se esperaba")
            ids += [x for x in resultados if isinstance(x, str) and ID_PUBLICACION.match(x) and x not in ids]
            paginas = d.get("paging") if isinstance(d.get("paging"), dict) else {}
            desde += 50
            if not resultados or desde >= int(paginas.get("total") or 0):
                break
        return ids

    def publicacion(self, item_id):
        """Una publicación tuya: título, estado, piezas disponibles y variantes."""
        if not ID_PUBLICACION.match(str(item_id)):
            raise ErrorMl("ese no es un número de publicación")
        d = self._json(f"/items/{item_id}")
        if not isinstance(d, dict):
            raise ErrorMl("la publicación no vino como se esperaba")
        return d

    def etiqueta(self, envio_id):
        """El PDF de la etiqueta (si llega en ZIP, el PDF de adentro). EtiquetaNoLista si todavía no la da."""
        ruta = "/shipment_labels"
        r = self._pedir(ruta, {"shipment_ids": int(envio_id), "response_type": "pdf"}, timeout=60)
        if r.status_code in (400, 404, 409, 422):
            raise EtiquetaNoLista(f"respuesta {r.status_code}")
        self._revisar(r, ruta)
        datos = r.content or b""
        if len(datos) > MAX_ETIQUETA:
            raise EtiquetaNoLista("un archivo demasiado grande")
        if datos[:5] == b"%PDF-":
            return datos
        if datos[:4] == b"PK\x03\x04":
            try:
                with zipfile.ZipFile(io.BytesIO(datos)) as z:
                    for info in z.infolist():
                        if info.filename.lower().endswith(".pdf") and info.file_size <= MAX_ETIQUETA:
                            pdf = z.read(info)
                            if pdf[:5] == b"%PDF-":
                                return pdf
            except zipfile.BadZipFile as e:
                raise EtiquetaNoLista("un ZIP dañado") from e
            raise EtiquetaNoLista("un ZIP sin PDF")
        raise EtiquetaNoLista("algo que no es PDF")
