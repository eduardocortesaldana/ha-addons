#!/usr/bin/env python3
"""Home Assistant y Supervisor simulados para ensayar el add-on completo (no corre con pytest; necesita
`websockets`). Contesta las acciones de telegram_bot como Home Assistant 2026.12 (con `?return_response`),
el websocket con su autenticación y la API del Supervisor para regresar las opciones.

    python3 ha_simulado.py PUERTO CARPETA

En CARPETA: `eventos/*.json` (cada archivo es un evento que se manda por el websocket y luego se borra),
`archivos/<file_id>` (lo que «baja» download_file) y `llamadas.jsonl` (lo que pidió el add-on)."""
import asyncio
import json
import shutil
import sys
from pathlib import Path

import websockets
from websockets.http11 import Response
from websockets.datastructures import Headers

PUERTO, CARPETA = int(sys.argv[1]), Path(sys.argv[2])
TOKEN = "token-de-prueba"
(CARPETA / "eventos").mkdir(parents=True, exist_ok=True)
(CARPETA / "archivos").mkdir(exist_ok=True)
siguiente = [5000]


def anotar(que, datos):
    with open(CARPETA / "llamadas.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"que": que, "datos": datos}, ensure_ascii=False) + "\n")


def servicio(nombre, datos, con_respuesta):
    anotar(nombre, datos)
    respuesta = None
    if nombre == "telegram_bot/send_message":
        siguiente[0] += 1
        respuesta = {"chats": [{"chat_id": int(datos["chat_id"]), "message_id": siguiente[0]}]}   # como HA 2026.12
    elif nombre == "telegram_bot/download_file":
        origen = CARPETA / "archivos" / datos["file_id"]
        if not origen.exists():
            return 500, {"message": "Error: archivo no encontrado"}
        destino = Path(datos["directory_path"]) / datos["file_name"]
        shutil.copyfile(origen, destino)
        respuesta = {"file_path": str(destino)}
    cuerpo = {"changed_states": []}
    if con_respuesta:
        cuerpo["service_response"] = respuesta
    return 200, cuerpo


async def http(conexion, peticion):
    """Lo que no es el websocket: la API REST de Home Assistant y la del Supervisor."""
    if peticion.path.startswith("/core/websocket"):
        return None
    return Response(404, "Not Found", Headers([("Content-Length", "0")]), b"")


class Rest(asyncio.Protocol):
    def __init__(self):
        self.buf = b""

    def connection_made(self, transport):
        self.t = transport

    def data_received(self, data):
        self.buf += data
        if b"\r\n\r\n" not in self.buf:
            return
        cabeza, _, cuerpo = self.buf.partition(b"\r\n\r\n")
        lineas = cabeza.decode().split("\r\n")
        metodo, ruta, _ = lineas[0].split(" ", 2)
        h = {k.lower(): v.strip() for k, _, v in (x.partition(":") for x in lineas[1:])}
        largo = int(h.get("content-length", "0"))
        if len(cuerpo) < largo:
            return
        datos = json.loads(cuerpo[:largo] or b"{}")
        if h.get("authorization") != f"Bearer {TOKEN}":
            codigo, resp = 401, {"message": "no"}
        elif ruta.startswith("/core/api/services/"):
            nombre, _, consulta = ruta[len("/core/api/services/"):].partition("?")
            codigo, resp = servicio(nombre, datos, "return_response" in consulta)
        elif ruta == "/addons/self/options":
            anotar("supervisor/options", datos)
            codigo, resp = 200, {"result": "ok", "data": {}}
        else:
            codigo, resp = 404, {"message": "no"}
        b = json.dumps(resp).encode()
        self.t.write(f"HTTP/1.1 {codigo} X\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n"
                     f"Connection: close\r\n\r\n".encode() + b)
        self.t.close()


async def ws(conexion):
    await conexion.send(json.dumps({"type": "auth_required"}))
    auth = json.loads(await conexion.recv())
    if auth.get("access_token") != TOKEN:
        await conexion.send(json.dumps({"type": "auth_invalid"}))
        return
    await conexion.send(json.dumps({"type": "auth_ok"}))
    suscritos = {}

    async def leer():
        async for m in conexion:
            m = json.loads(m)
            if m.get("type") == "subscribe_events":
                suscritos[m["event_type"]] = m["id"]
                anotar("ws/subscribe", m["event_type"])
                await conexion.send(json.dumps({"id": m["id"], "type": "result", "success": True}))
    lector = asyncio.create_task(leer())
    try:
        while True:
            for p in sorted((CARPETA / "eventos").glob("*.json")):
                ev = json.loads(p.read_text())
                p.unlink()
                if ev["event_type"] in suscritos:
                    await conexion.send(json.dumps({"id": suscritos[ev["event_type"]], "type": "event",
                                                    "event": {"event_type": ev["event_type"], "data": ev["data"]}}))
            await asyncio.sleep(0.2)
    finally:
        lector.cancel()


async def main():
    lazo = asyncio.get_running_loop()
    await lazo.create_server(Rest, "127.0.0.1", PUERTO)
    async with websockets.serve(ws, "127.0.0.1", PUERTO + 1, process_request=http):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
