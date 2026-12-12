#!/usr/bin/env python3
"""Brother MFC-T910DW simulada para ensayar el add-on con un CUPS de verdad (no corre con pytest).

Contesta como la impresora real: sus atributos son la respuesta que dio la Brother de la casa (en
datos/brother_mfc_t910dw.ipp), con su propia dirección y con el estado que diga el archivo de control. Guarda
cada trabajo (documento + atributos) en la carpeta de salida y lo «imprime» en unos segundos.

    python3 brother_simulada.py PUERTO CARPETA_SALIDA [CONTROL.json]

CONTROL.json (opcional, se lee en cada petición): {"razones": ["media-empty-error"], "segundos": 3,
"detener": false}. Con "detener": true los trabajos se quedan «imprimiendo» (como sin papel)."""
import json
import socketserver
import struct
import sys
import threading
import time
from pathlib import Path

PUERTO, SALIDA = int(sys.argv[1]), Path(sys.argv[2])
CONTROL = Path(sys.argv[3]) if len(sys.argv) > 3 else None
PROPIA = f"ipp://127.0.0.1:{PUERTO}/ipp/print"
ORIGINAL = (Path(__file__).parent / "datos" / "brother_mfc_t910dw.ipp").read_bytes()
T0 = time.time()
TRABAJOS, CANDADO = {}, threading.Lock()
SALIDA.mkdir(parents=True, exist_ok=True)


def control():
    try:
        return json.loads(CONTROL.read_text()) if CONTROL else {}
    except (OSError, ValueError):
        return {}


def attr(etiqueta, nombre, valor):
    if isinstance(valor, str):
        valor = valor.encode()
    n = nombre.encode()
    return bytes([etiqueta]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(valor)) + valor


def varios(etiqueta, nombre, valores):
    return b"".join(attr(etiqueta, nombre if i == 0 else "", v) for i, v in enumerate(valores))


def recorrer(datos, pos):
    """Atributos crudos desde `pos` hasta el fin del grupo: [(inicio, fin, nombre)] (los valores adicionales y
    los miembros de colecciones quedan dentro del atributo al que pertenecen)."""
    salida, actual = [], None
    while pos < len(datos):
        etiqueta = datos[pos]
        if etiqueta < 0x10:
            break
        n = struct.unpack(">H", datos[pos + 1:pos + 3])[0]
        nombre = datos[pos + 3:pos + 3 + n].decode()
        v = struct.unpack(">H", datos[pos + 3 + n:pos + 5 + n])[0]
        fin = pos + 5 + n + v
        if n and actual is not None and actual[3] == 0:
            salida.append(tuple(actual[:3]))
            actual = None
        if n and actual is None:
            actual = [pos, fin, nombre, 0]
        else:
            actual[1] = fin
        if etiqueta == 0x34:
            actual[3] += 1
        elif etiqueta == 0x37:
            actual[3] -= 1
        pos = fin
    if actual:
        salida.append(tuple(actual[:3]))
    return salida, pos


def grupo_impresora():
    """El grupo de atributos de la Brother real, con su dirección y el estado del archivo de control."""
    _, inicio = recorrer(ORIGINAL, 9)        # se salta el grupo de operación; aquí empieza el de impresora
    attrs, _ = recorrer(ORIGINAL, inicio + 1)
    c = control()
    razones = c.get("razones") or ["none"]
    cambios = {"printer-uri-supported": attr(0x45, "printer-uri-supported", PROPIA),
               "printer-state": attr(0x23, "printer-state", struct.pack(">i", 4 if TRABAJOS_ACTIVOS() else 3)),
               "printer-state-reasons": varios(0x44, "printer-state-reasons", razones),
               "printer-up-time": attr(0x21, "printer-up-time", struct.pack(">i", int(time.time() - T0) + 1)),
               "printer-is-accepting-jobs": attr(0x22, "printer-is-accepting-jobs", b"\x01")}
    cuerpo = b"\x04"
    for a, b, nombre in attrs:
        cuerpo += cambios.get(nombre, ORIGINAL[a:b])
    return cuerpo


def TRABAJOS_ACTIVOS():
    return any(t["estado"] in (3, 5) for t in TRABAJOS.values())


def leer(datos):
    version, op, rid = datos[0:2], struct.unpack(">H", datos[2:4])[0], datos[4:8]
    pos, grupos, actual, ultimo = 8, [], None, None
    while pos < len(datos):
        etiqueta = datos[pos]
        pos += 1
        if etiqueta == 0x03:
            break
        if etiqueta < 0x10:
            actual = {}
            grupos.append((etiqueta, actual))
            continue
        n = struct.unpack(">H", datos[pos:pos + 2])[0]
        nombre = datos[pos + 2:pos + 2 + n].decode()
        pos += 2 + n
        v = struct.unpack(">H", datos[pos:pos + 2])[0]
        valor = datos[pos + 2:pos + 2 + v]
        pos += 2 + v
        if etiqueta in (0x34, 0x37, 0x4A):
            if etiqueta == 0x4A:
                actual.setdefault("_miembros", []).append(valor.decode())
            continue
        if nombre:
            ultimo = nombre
        if etiqueta in (0x21, 0x23) and len(valor) == 4:
            valor = struct.unpack(">i", valor)[0]
        elif etiqueta == 0x22:
            valor = valor != b"\x00"
        else:
            valor = valor.decode("utf-8", "replace")
        actual.setdefault(ultimo, []).append(valor)
    return version, op, rid, grupos, datos[pos:]


def grupo_trabajo(j):
    t = TRABAJOS[j]
    razones = {3: "none", 5: "job-printing", 7: "job-canceled-by-user", 9: "job-completed-successfully"}
    return (b"\x02" + attr(0x21, "job-id", struct.pack(">i", j)) + attr(0x45, "job-uri", f"{PROPIA}/{j}")
            + attr(0x23, "job-state", struct.pack(">i", t["estado"]))
            + attr(0x44, "job-state-reasons", razones.get(t["estado"], "none"))
            + attr(0x21, "job-impressions-completed", struct.pack(">i", t.get("hechas", 0))))


def imprimir(j):
    """Se «imprime» en unos segundos, salvo que el control diga detener."""
    def correr():
        while True:
            c = control()
            if TRABAJOS[j]["estado"] == 7:
                return
            if not c.get("detener"):
                break
            time.sleep(0.5)
        time.sleep(float(c.get("segundos", 2)))
        with CANDADO:
            if TRABAJOS[j]["estado"] != 7:
                TRABAJOS[j]["estado"] = 9
                guardar(j)
    TRABAJOS[j]["estado"] = 5
    threading.Thread(target=correr, daemon=True).start()


def guardar(j):
    t = TRABAJOS[j]
    (SALIDA / f"trabajo-{j}.bin").write_bytes(t["documento"])
    (SALIDA / f"trabajo-{j}.json").write_text(json.dumps({k: v for k, v in t.items() if k != "documento"},
                                                         ensure_ascii=False, indent=1, default=str))


def responder(datos):
    version, op, rid, grupos, documento = leer(datos)
    oper = dict(grupos[0][1]) if grupos else {}
    trabajo_attrs = next((g for e, g in grupos if e == 0x02), {})
    cab = b"\x01" + attr(0x47, "attributes-charset", "utf-8") + attr(0x48, "attributes-natural-language", "en")
    cuerpo, codigo = cab, 0
    with CANDADO:
        if op == 0x0B:
            cuerpo += grupo_impresora()
        elif op in (0x04, 0x3B, 0x3C):
            pass
        elif op in (0x02, 0x05):
            j = len(TRABAJOS) + 1
            TRABAJOS[j] = {"estado": 3, "operacion": hex(op), "trabajo": trabajo_attrs, "op": oper,
                           "documento": b"", "formato": (oper.get("document-format") or [""])[0]}
            if op == 0x02:
                TRABAJOS[j]["documento"] = documento
                imprimir(j)
            cuerpo += grupo_trabajo(j)
        elif op == 0x06:
            j = oper["job-id"][0]
            t = TRABAJOS[j]
            t["documento"] += documento
            t["formato"] = (oper.get("document-format") or [t["formato"]])[0]
            t["op_documento"] = oper
            if (oper.get("last-document") or [True])[0]:
                imprimir(j)
            cuerpo += grupo_trabajo(j)
        elif op == 0x09:
            cuerpo += grupo_trabajo(oper["job-id"][0])
        elif op == 0x0A:
            for j in sorted(TRABAJOS):
                cuerpo += grupo_trabajo(j)
        elif op == 0x08:
            j = oper["job-id"][0]
            TRABAJOS[j]["estado"] = 7
            guardar(j)
            cuerpo += grupo_trabajo(j)
        else:
            codigo = 0x0501
    print(f"op=0x{op:04X} trabajo={oper.get('job-id', [''])[0]} documento={len(documento)} "
          f"formato={(oper.get('document-format') or [''])[0]}", flush=True)
    return version + struct.pack(">H", codigo) + rid + cuerpo + b"\x03"


class Manejador(socketserver.StreamRequestHandler):
    def handle(self):
        while True:
            linea = self.rfile.readline().decode("latin1").strip()
            if not linea:
                return
            h = {}
            while True:
                renglon = self.rfile.readline().decode("latin1").rstrip("\r\n")
                if not renglon:
                    break
                k, _, v = renglon.partition(":")
                h[k.strip().lower()] = v.strip()
            if h.get("expect", "").lower() == "100-continue":
                self.wfile.write(b"HTTP/1.1 100 Continue\r\n\r\n")
                self.wfile.flush()
            if "chunked" in h.get("transfer-encoding", "").lower():
                partes = []
                while True:
                    n = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                    if n == 0:
                        while self.rfile.readline().strip():
                            pass
                        break
                    partes.append(self.rfile.read(n))
                    self.rfile.read(2)
                cuerpo = b"".join(partes)
            else:
                cuerpo = self.rfile.read(int(h.get("content-length", "0")))
            if not linea.startswith("POST /ipp/print"):
                self.wfile.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                continue
            resp = responder(cuerpo)
            self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/ipp\r\nContent-Length: %d\r\n\r\n"
                             % len(resp) + resp)
            self.wfile.flush()
            if h.get("connection", "").lower() == "close":
                return


class Servidor(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    Servidor(("127.0.0.1", PUERTO), Manejador).serve_forever()
