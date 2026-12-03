import json
import queue

import pytest
from muestras import RFC_EMPRESA, RFC_GAS, RFC_PERSONAL

from facturas import addon
from facturas.botones import EscuchaBotones
from facturas.config import ErrorConfig


def opciones(**cambios):
    o = {"modo": "simular", "imap_servidor": "imap.titan.email", "imap_puerto": 993,
         "buzones": [{"usuario": "invoice@ejemplo.mx", "clave": "x", "carpetas": "*"},
                     {"usuario": "admin@ejemplo.mx", "clave": "y", "carpetas": "INBOX, Facturas, Proveedores/VDE"},
                     {"usuario": "", "clave": "", "carpetas": "*"}],
         "nc_url": "https://nube.ejemplo", "nc_usuario": "facturas", "nc_clave": "z", "nc_huella_sha256": "",
         "empresa_nombre": "Empresa Ejemplo", "empresa_rfc": RFC_EMPRESA.lower(), "empresa_nc_carpeta": "Empresa - Facturas/",
         "personal_nombre": "Personal", "personal_rfc": "", "personal_nc_carpeta": "Personal - Facturas",
         "avisos_servicio": "telegram_bot.send_message", "avisos_entidad": "notify.casa_ha", "avisos_tema": 123,
         "avisos_usuarios": "6923595163, abc", "consultar_sat": True, "sat_dias_no_encontrada": 3,
         "adjuntos_peligrosos": True, "emisores_no_reconocidos": f"{RFC_GAS.lower()}", "historial": False,
         "historial_desde": "2023-09-01", "revisar_cada_min": 10, "zona_horaria": "America/Mexico_City"}
    o.update(cambios)
    return o


def test_armar_config():
    cfg = addon.armar(opciones())
    assert [b.usuario for b in cfg.buzones] == ["invoice@ejemplo.mx", "admin@ejemplo.mx"]
    assert cfg.buzones[0].carpetas == [] and cfg.buzones[1].carpetas == ["INBOX", "Facturas", "Proveedores/VDE"]
    assert list(cfg.duenios) == ["empresa"] and cfg.duenios["empresa"].rfc == RFC_EMPRESA
    assert cfg.duenios["empresa"].carpeta == "Empresa - Facturas"
    assert cfg.avisos["datos"] == {"entity_id": "notify.casa_ha", "message_thread_id": 123}
    assert cfg.usuarios_permitidos == {"6923595163"} and cfg.no_reconocidos == {RFC_GAS}


def test_personal_opcional():
    cfg = addon.armar(opciones(personal_rfc=RFC_PERSONAL))
    assert cfg.duenios["personal"].rfc == RFC_PERSONAL


@pytest.mark.parametrize("cambio, error", [
    ({"empresa_rfc": "NO-ES-RFC"}, "empresa_rfc"),
    ({"empresa_rfc": ""}, "empresa_rfc"),
    ({"buzones": [{"usuario": "a@b.mx", "clave": "", "carpetas": "*"}]}, "usuario y clave"),
    ({"buzones": []}, "buzón"),
    ({"nc_clave": ""}, "nc_clave"),
    ({"emisores_no_reconocidos": "XYZ"}, "emisores_no_reconocidos"),
    ({"historial_desde": "ayer"}, "historial_desde"),
])
def test_opciones_invalidas(cambio, error):
    with pytest.raises(ErrorConfig, match=error):
        addon.armar(opciones(**cambio))


class ConexionFalsa:
    def __init__(self, mensajes):
        self.mensajes = [json.dumps(m) for m in mensajes]
        self.enviados = []

    def recv(self):
        if not self.mensajes:
            raise ConnectionError("fin")
        return self.mensajes.pop(0)

    def send(self, texto):
        self.enviados.append(json.loads(texto))

    def settimeout(self, t):
        pass

    def close(self):
        pass


def test_escucha_solo_los_botones_de_facturas():
    con = ConexionFalsa([
        {"type": "auth_required"}, {"type": "auth_ok"}, {"id": 1, "type": "result", "success": True},
        {"id": 1, "type": "event", "event": {"data": {"data": "/update_all", "user_id": 1}}},
        {"id": 1, "type": "event", "event": {"data": {"data": "/fact_si 1a2b3c4d", "user_id": 1}}},
    ])
    cola = queue.Queue()
    e = EscuchaBotones("ws://x", "token", cola, crear_conexion=lambda url, timeout: con, pausa=0)
    with pytest.raises(ConnectionError):
        e._una_conexion()
    assert con.enviados[0] == {"type": "auth", "access_token": "token"}
    assert con.enviados[1]["type"] == "subscribe_events" and con.enviados[1]["event_type"] == "telegram_callback"
    assert cola.get_nowait()["data"] == "/fact_si 1a2b3c4d" and cola.empty()


def test_token_rechazado():
    con = ConexionFalsa([{"type": "auth_required"}, {"type": "auth_invalid"}])
    e = EscuchaBotones("ws://x", "malo", queue.Queue(), crear_conexion=lambda url, timeout: con, pausa=0)
    with pytest.raises(RuntimeError, match="token"):
        e._una_conexion()


def test_detener_termina_sin_error():
    import os
    import signal
    anterior = signal.getsignal(signal.SIGTERM)
    try:
        addon.salida_limpia()
        with pytest.raises(SystemExit) as fin:
            os.kill(os.getpid(), signal.SIGTERM)
            for _ in range(100):   # la señal llega entre dos instrucciones
                pass
        assert fin.value.code == 0
    finally:
        signal.signal(signal.SIGTERM, anterior)
