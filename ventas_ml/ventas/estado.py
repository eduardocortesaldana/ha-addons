"""Memoria del servicio entre reinicios (en /data, que entra en el respaldo de Home Assistant). Guarda los tokens de
Mercado Libre y lo que ya se hizo con cada envío; no guarda etiquetas."""
import json
import os
import tempfile

_SECCIONES = {
    "ml": dict,            # tokens de Mercado Libre: access_token, refresh_token, expira, user_id, apodo
    "autorizacion": dict,  # la liga vigente para autorizar: state, verificador (PKCE), reto, creada
    "envios": dict,        # envío -> lo que ya se hizo: aviso, etiqueta, cancelación
    "envios_sim": dict,    # lo mismo en modo simular, aparte para que la simulación no tape ventas reales
    "stock": dict,         # publicación (o variante) -> cómo iba su stock: nivel, cantidad, título
    "piezas": dict,        # pieza en físico -> nombre, cantidad, mínimo, cómo anda
    "recetas": dict,       # publicación -> qué piezas usa, cuando se corrigió a mano con /receta
    "pendientes": list,    # avisos que no se pudieron mandar
    "meta": dict,          # inicio, avisos diarios ya enviados, fallas en curso
}


class Estado:
    def __init__(self, ruta):
        self.ruta = ruta
        try:
            with open(ruta, encoding="utf-8") as f:
                self.d = json.load(f)
        except FileNotFoundError:
            self.d = {}
        except ValueError:
            self.d = {}   # dañado: se empieza de cero (lo peor es volver a autorizar y tomar nota otra vez)
        for k, tipo in _SECCIONES.items():
            if not isinstance(self.d.get(k), tipo):
                self.d[k] = tipo()

    def guardar(self):
        carpeta = os.path.dirname(self.ruta) or "."
        os.makedirs(carpeta, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=".estado-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.chmod(tmp, 0o600)   # lleva los tokens de Mercado Libre
        os.replace(tmp, self.ruta)
