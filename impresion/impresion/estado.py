"""Memoria del servicio entre reinicios (en /data, que entra en el respaldo de Home Assistant). No guarda
documentos: solo lo necesario para seguir los trabajos y las preguntas pendientes."""
import json
import os
import tempfile

_SECCIONES = {
    "trabajos": dict,      # clave -> trabajo mandado a CUPS que todavía no termina
    "espera": dict,        # token -> archivo con muchas páginas esperando tu ✅
    "recientes": list,     # mensajes de Telegram ya atendidos (para no imprimir dos veces)
    "simulados": dict,     # en simulación: archivos de Nextcloud ya revisados (nombre -> etag)
    "meta": dict,          # avisos diarios ya enviados, etc.
}
MAX_RECIENTES = 300


class Estado:
    def __init__(self, ruta):
        self.ruta = ruta
        try:
            with open(ruta, encoding="utf-8") as f:
                self.d = json.load(f)
        except FileNotFoundError:
            self.d = {}
        except ValueError:
            self.d = {}   # dañado: se empieza de cero (lo peor es repetir un aviso)
        for k, tipo in _SECCIONES.items():
            if not isinstance(self.d.get(k), tipo):
                self.d[k] = tipo()

    def visto(self, clave):
        """True si ya se atendió; si no, lo anota."""
        if clave in self.d["recientes"]:
            return True
        self.d["recientes"] = (self.d["recientes"] + [clave])[-MAX_RECIENTES:]
        return False

    def guardar(self):
        carpeta = os.path.dirname(self.ruta) or "."
        os.makedirs(carpeta, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=".estado-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.ruta)
