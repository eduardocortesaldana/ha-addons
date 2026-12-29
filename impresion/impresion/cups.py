"""La impresora vista desde el CUPS de adentro del add-on. Crea la cola «casa» apuntando a la Brother con el
controlador «IPP Everywhere» (CUPS le pregunta a la impresora qué sabe hacer y arma su descripción, el PPD),
manda trabajos con `lp`, pregunta cómo van y los cancela.

La Brother no recibe PDF: CUPS convierte cada página a imagen (URF o PWG, sus formatos) dentro del add-on."""
import logging
import os
import re
import subprocess
import tempfile

from . import ipp

log = logging.getLogger("impresion")
COLA = "casa"
SOCKET = os.environ.get("CUPS_SOCKET", "/run/cups/cups.sock")

# printer-state-reasons / job-state-reasons -> cómo decirlo (sin el sufijo -error, -warning o -report)
MOTIVOS = {
    "media-empty": "no tiene papel",
    "media-needed": "no tiene papel",
    "media-jam": "tiene papel atorado",
    "door-open": "tiene una tapa abierta",
    "cover-open": "tiene una tapa abierta",
    "interlock-open": "tiene una tapa abierta",
    "input-tray-missing": "le falta la bandeja de papel",
    "marker-supply-empty": "se quedó sin tinta",
    "toner-empty": "se quedó sin tinta",
    "marker-waste-full": "tiene lleno el depósito de tinta usada",
    "offline": "no responde (¿está apagada o sin red?)",
    "connecting-to-device": "no responde (¿está apagada o sin red?)",
    "timed-out": "no responde (¿está apagada o sin red?)",
    "shutdown": "está apagada",
    "paused": "está en pausa",
    "spool-area-full": "tiene la memoria llena",
    # La Brother dice «other-error» cuando muestra un error en su pantalla que no tiene nombre en IPP. También es lo
    # que se dice de cualquier otra razón «…-error» que no está en esta lista.
    "other": "tiene un error (revisa su pantalla)",
}
# Por qué terminó mal un trabajo (job-state-reasons, también sin el sufijo -error)
FINALES = {
    "document-format": "no pude convertir el archivo para la impresora",
    "document-unprintable": "no pude convertir el archivo para la impresora",
    "document-access": "no pude leer el archivo",
    "job-canceled-at-device": "lo cancelaron en la impresora",
    "aborted-by-system": "la impresora o la conversión fallaron",
    "job-aborted-by-system": "la impresora o la conversión fallaron",
    "printer-stopped": "la impresora se detuvo",
    "unsupported-document-format": "la impresora no acepta ese formato",
}


class ErrorCups(RuntimeError):
    pass


def problemas(razones):
    """Las razones que sí son un problema, ya dichas en español y sin repetir."""
    vistas = []
    for r in razones or []:
        r = str(r or "")
        base = re.sub(r"-(error|warning|report)$", "", r)
        if r.endswith("-warning") or (r.endswith("-report") and base != "offline"):
            continue
        if base in MOTIVOS:
            texto = MOTIVOS[base]
        elif r.endswith("-error"):              # un error sin nombre aquí: también detiene a la impresora
            texto = MOTIVOS["other"]
        else:
            continue
        if texto not in vistas:
            vistas.append(texto)
    return vistas


def motivo_final(razones):
    for r in razones or []:
        r = re.sub(r"-(error|warning|report)$", "", str(r or ""))
        if r in FINALES:
            return FINALES[r]
        if r in MOTIVOS:
            return "la impresora " + MOTIVOS[r]
    return ""


class Cups:
    def __init__(self, uri, ppd_guardado="/data/casa.ppd", cliente=None, cliente_impresora=None,
                 correr=subprocess.run):
        self.uri = uri
        self.ppd_guardado = ppd_guardado
        self.ipp = cliente or ipp.Cliente(socket_cups=SOCKET)
        self.directo = cliente_impresora or ipp.Cliente(uri=uri, timeout=8)
        self._correr = correr
        self.entorno = {**os.environ, "CUPS_SERVER": SOCKET, "LANG": "C", "LC_ALL": "C"}

    def _cmd(self, args, timeout=60):
        try:
            return self._correr(args, capture_output=True, text=True, timeout=timeout, env=self.entorno)
        except subprocess.TimeoutExpired as e:
            raise ErrorCups(f"{args[0]} tardó más de {timeout} s") from e

    @staticmethod
    def _primera(r):
        texto = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
        return texto.splitlines()[0][:200] if texto else f"código {r.returncode}"

    # ---- la cola ----
    def _attrs_cola(self, pedir=("printer-state", "printer-state-reasons", "printer-state-message",
                                 "printer-is-accepting-jobs")):
        estado, grupos = self.ipp.pedir(ipp.GET_PRINTER_ATTRIBUTES, [
            (ipp.URI, "printer-uri", f"ipp://localhost/printers/{COLA}"),
            (ipp.PALABRA, "requested-attributes", list(pedir))], ruta=f"/printers/{COLA}")
        if estado >= 0x0400:
            return None
        return ipp.grupo(grupos, ipp.IMPRESORA)

    def asegurar_cola(self):
        """True si la cola existe y recibe trabajos (la crea si hace falta). False si no se pudo."""
        try:
            attrs = self._attrs_cola()
        except ipp.ErrorIpp as e:
            log.warning("CUPS no contesta dentro del add-on: %s", e)
            return False
        if attrs is None:
            return self._crear_cola()
        if ipp.uno(attrs, "printer-state") == 5 or not ipp.uno(attrs, "printer-is-accepting-jobs", True):
            for orden in (["cupsenable", COLA], ["cupsaccept", COLA]):
                r = self._cmd(orden, timeout=30)
                if r.returncode != 0:
                    log.warning("%s falló: %s", orden[0], self._primera(r))
        return True

    def _crear_cola(self):
        base = ["lpadmin", "-p", COLA, "-E", "-v", self.uri, "-o", "printer-error-policy=abort-job",
                "-o", "printer-is-shared=false"]
        r = self._cmd(base + ["-m", "everywhere"], timeout=120)
        if r.returncode == 0:
            log.info("Cola de impresión lista: CUPS le preguntó a la impresora qué sabe hacer.")
            self._guardar_ppd()
            return True
        motivo = self._primera(r)
        if self.ppd_guardado and os.path.exists(self.ppd_guardado):
            r2 = self._cmd(base + ["-P", self.ppd_guardado], timeout=60)
            if r2.returncode == 0:
                log.info("La impresora no contestó (%s); armé la cola con la descripción guardada.", motivo)
                return True
            motivo = self._primera(r2)
        log.warning("No pude armar la cola de impresión: %s", motivo)
        return False

    def _guardar_ppd(self):
        """Copia de la descripción de la impresora (PPD), para armar la cola aunque esté apagada al arrancar."""
        if not self.ppd_guardado:
            return
        try:
            datos = self.ipp.obtener(f"/printers/{COLA}.ppd")
        except ipp.ErrorIpp as e:
            log.warning("No pude guardar la descripción de la impresora: %s", e)
            return
        if not datos or not datos.startswith(b"*PPD-Adobe"):
            return
        carpeta = os.path.dirname(self.ppd_guardado) or "."
        os.makedirs(carpeta, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=".ppd-")
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
        os.replace(tmp, self.ppd_guardado)

    def estado_cola(self):
        """{estado, razones, mensaje} de la cola (lo último que CUPS supo de la impresora)."""
        attrs = self._attrs_cola() or {}
        return {"estado": ipp.uno(attrs, "printer-state"),
                "razones": [r for r in attrs.get("printer-state-reasons", []) if r and r != "none"],
                "mensaje": ipp.uno(attrs, "printer-state-message", "")}

    def preguntar_impresora(self):
        """Pregunta directo a la impresora (sin CUPS): {modelo, estado, razones, papel}. ErrorIpp si no responde."""
        estado, grupos = self.directo.pedir(ipp.GET_PRINTER_ATTRIBUTES, [
            (ipp.URI, "printer-uri", self.uri),
            (ipp.PALABRA, "requested-attributes", ["printer-make-and-model", "printer-state",
                                                    "printer-state-reasons", "media-ready"])])
        if estado >= 0x0400:
            raise ipp.ErrorIpp(f"la impresora contestó con el código 0x{estado:04X}")
        attrs = ipp.grupo(grupos, ipp.IMPRESORA)
        return {"modelo": ipp.uno(attrs, "printer-make-and-model", ""),
                "estado": ipp.uno(attrs, "printer-state"),
                "razones": [r for r in attrs.get("printer-state-reasons", []) if r and r != "none"],
                "papel": [m for m in attrs.get("media-ready", []) if isinstance(m, str)]}

    # ---- los trabajos ----
    def enviar(self, ruta, titulo, opciones, copias=1):
        """Manda el archivo a la cola; devuelve el número de trabajo de CUPS."""
        titulo = re.sub(r"[\x00-\x1f\x7f]", " ", str(titulo or "Impresión"))[:100]
        args = ["lp", "-d", COLA, "-t", titulo, "-n", str(int(copias))]
        for clave, valor in opciones.items():
            args += ["-o", f"{clave}={valor}"]
        r = self._cmd(args + ["--", ruta], timeout=180)
        if r.returncode != 0:
            raise ErrorCups(self._primera(r))
        m = re.search(r"request id is \S+-(\d+)", r.stdout or "")
        if not m:
            raise ErrorCups(f"lp no dijo el número de trabajo: {self._primera(r)}")
        return int(m.group(1))

    def estado_trabajo(self, numero):
        """{estado (3-9), razones, mensaje, hojas} o None si CUPS ya no lo conoce."""
        estado, grupos = self.ipp.pedir(ipp.GET_JOB_ATTRIBUTES, [
            (ipp.URI, "printer-uri", f"ipp://localhost/printers/{COLA}"),
            (ipp.ENTERO, "job-id", int(numero)),
            (ipp.PALABRA, "requested-attributes", ["job-state", "job-state-reasons", "job-printer-state-message",
                                                    "job-media-sheets-completed"])], ruta="/")
        if estado == 0x0406:
            return None
        if estado >= 0x0400:
            raise ipp.ErrorIpp(f"CUPS contestó 0x{estado:04X} al preguntar por el trabajo {numero}")
        attrs = ipp.grupo(grupos, ipp.TRABAJO)
        return {"estado": ipp.uno(attrs, "job-state"),
                "razones": [r for r in attrs.get("job-state-reasons", []) if r and r != "none"],
                "mensaje": ipp.uno(attrs, "job-printer-state-message", "") or "",
                "hojas": ipp.uno(attrs, "job-media-sheets-completed", 0) or 0}

    def cancelar(self, numero):
        r = self._cmd(["cancel", f"{COLA}-{int(numero)}"], timeout=30)
        if r.returncode != 0:
            raise ErrorCups(self._primera(r))
