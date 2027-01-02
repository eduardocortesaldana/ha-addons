"""Memoria del servicio entre reinicios (en /data, que entra en el respaldo de Home Assistant)."""
import json
import os
import tempfile

_SECCIONES = {
    "buzones": dict,        # "usuario|carpeta" -> {uidvalidity, ultimo_uid}
    "facturas": dict,       # "UUID|dueño|lado" -> datos de la factura (lo que va en la tabla)
    "emisores": dict,       # RFC -> {nombre, estado: conocido|historial|no_reconocido, desde}
    "solicitudes": dict,    # token -> factura(s) en «Por revisar» esperando tu respuesta
    "sin_confirmar": dict,  # "UUID|dueño|lado" -> factura que el SAT todavía no encuentra
    "sospechosos": dict,    # correos con adjuntos peligrosos ya avisados
    "pendientes": list,     # avisos que no se pudieron mandar
    "eventos": list,        # eventos para Home Assistant que no se pudieron mandar
    "meta": dict,           # revision_sat (AAAA-MM), historial (fecha), etc.
}


class Estado:
    def __init__(self, ruta):
        self.ruta = ruta
        try:
            with open(ruta, encoding="utf-8") as f:
                self.d = json.load(f)
        except FileNotFoundError:
            self.d = {}
        for k, tipo in _SECCIONES.items():
            if not isinstance(self.d.get(k), tipo):
                self.d[k] = tipo()

    @property
    def carpeta(self):
        return os.path.dirname(self.ruta) or "."

    def guardar(self):
        os.makedirs(self.carpeta, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.carpeta, prefix=".estado-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.ruta)
