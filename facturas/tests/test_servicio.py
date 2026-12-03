import re
from datetime import timedelta

from conftest import LALO
from muestras import (RFC_EMPRESA, RFC_GAS, RFC_NUEVO, RFC_PERSONAL, UUID1, UUID2, cfdi, correo, zip_cifrado,
                      zip_con)

from facturas.sat import EstadoSat

EMPRESA = "Empresa - Facturas"
PERSONAL = "Personal - Facturas"


def con_factura(xml, nombre="F.xml", **kw):
    return correo([(nombre, xml, "application/xml")], **kw)


def preparar(m):
    """Primera vuelta con los buzones vacíos: el servicio toma nota y lo que llegue después es nuevo."""
    m.llegar(0, correo(), "invoice@ejemplo.mx", "INBOX")
    srv = m.servicio()
    srv.ciclo()
    return srv


def conocer(m, rfc=RFC_GAS):
    m.estado.d["emisores"][rfc] = {"nombre": "x", "estado": "conocido", "desde": "2026-01-01"}


def boton(m, srv, texto_aviso, accion="si", usuario=LALO):
    token = re.search(r"/fact_si ([0-9a-f]{8})", " ".join(c for _, c in texto_aviso[1])).group(1)
    srv.procesar_boton({"data": f"/fact_{accion} {token}", "id": "cb1", "chat_id": -100, "user_id": int(usuario),
                        "message": {"message_id": 77, "text": texto_aviso[0]}})
    return token


def test_primera_vuelta_solo_toma_nota(mundo):
    mundo.llegar(5, con_factura(cfdi()))
    mundo.servicio().ciclo()
    assert mundo.nc.llamadas == [] and mundo.avisos.enviados == []
    assert mundo.estado.d["buzones"]["invoice@ejemplo.mx|INBOX"]["ultimo_uid"] == 5


def test_emisor_conocido_se_guarda_directo(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    carpeta = f"{EMPRESA}/Recibidas/2026"
    assert mundo.nc.archivos(carpeta) == ["2026-11-15 Gas Mexico 1160.00 (6f1b2c3d).pdf",
                                          "2026-11-15 Gas Mexico 1160.00 (6f1b2c3d).xml", "Facturas recibidas 2026.xlsx"]
    assert mundo.nc.descargar(carpeta, "2026-11-15 Gas Mexico 1160.00 (6f1b2c3d).xml") == cfdi()   # el XML tal cual
    assert mundo.avisos.enviados == []
    reg = mundo.estado.d["facturas"][f"{UUID1}|empresa|recibida"]
    assert reg["estado"] == "guardada" and reg["sat_resultado"] == "vigente"


def test_emisor_nuevo_espera_tu_respuesta(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "FERRETERIA EL NUEVO SA DE CV"))))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Por revisar")) == 2
    assert mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026") == []
    texto, botones = mundo.avisos.enviados[0]
    assert texto.startswith("🧾 Factura de un emisor nuevo para Empresa Ejemplo")
    assert "Ferreteria el Nuevo" in texto and RFC_NUEVO in texto and "$1,160.00" in texto and "vigente" in texto
    assert [b[0] for b in botones] == ["✅ Es mía", "🚫 No la reconozco"]
    boton(mundo, srv, mundo.avisos.enviados[0], "si")
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3          # xml, pdf y la tabla
    assert mundo.nc.archivos(f"{EMPRESA}/Por revisar") == []
    assert mundo.estado.d["emisores"][RFC_NUEVO]["estado"] == "conocido"
    assert mundo.avisos.respuestas[-1] == ("cb1", "Listo")
    assert "✅ Es tuya" in mundo.avisos.ediciones[-1][2] and mundo.avisos.ediciones[-1][1] == 77
    # la siguiente de ese emisor entra directo
    mundo.llegar(2, con_factura(cfdi(uuid=UUID2, emisor=(RFC_NUEVO, "FERRETERIA EL NUEVO SA DE CV"))))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 5 and len(mundo.avisos.enviados) == 1


def test_boton_de_otro_usuario_no_hace_nada(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    boton(mundo, srv, mundo.avisos.enviados[0], "si", usuario="111")
    assert len(mundo.nc.archivos(f"{EMPRESA}/Por revisar")) == 2
    assert "no está habilitado" in mundo.avisos.respuestas[-1][1] and mundo.avisos.ediciones == []
    assert mundo.estado.d["solicitudes"]


def test_rechazo_y_vuelve_a_preguntar(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    boton(mundo, srv, mundo.avisos.enviados[0], "no")
    assert len(mundo.nc.archivos(f"{EMPRESA}/Por revisar/No reconocidas")) == 2
    assert mundo.estado.d["emisores"][RFC_NUEVO]["estado"] == "no_reconocido"
    assert "🚫 No la reconociste" in mundo.avisos.ediciones[-1][2]
    assert "Facturas recibidas 2026.xlsx" not in mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")
    mundo.llegar(2, con_factura(cfdi(uuid=UUID2, emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    assert "marcaste como no reconocido" in mundo.avisos.enviados[-1][0]


def test_dos_facturas_del_mismo_emisor_nuevo_un_solo_aviso(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    mundo.llegar(2, con_factura(cfdi(uuid=UUID2, emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1 and len(mundo.nc.archivos(f"{EMPRESA}/Por revisar")) == 4
    boton(mundo, srv, mundo.avisos.enviados[0], "si")
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 5


def test_aprobar_moviendo_el_archivo_a_mano(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    for n in mundo.nc.archivos(f"{EMPRESA}/Por revisar"):
        mundo.nc.mover(f"{EMPRESA}/Por revisar", n, f"{EMPRESA}/Recibidas/2026")
    srv.ciclo()
    assert mundo.estado.d["solicitudes"] == {} and mundo.estado.d["emisores"][RFC_NUEVO]["estado"] == "conocido"
    assert "Facturas recibidas 2026.xlsx" in mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")


def test_borrar_de_por_revisar_cuenta_como_rechazo(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    mundo.nc.carpetas[f"{EMPRESA}/Por revisar"].clear()
    srv.ciclo()
    assert mundo.estado.d["emisores"][RFC_NUEVO]["estado"] == "no_reconocido"
    assert mundo.estado.d["facturas"][f"{UUID1}|empresa|recibida"]["estado"] == "rechazada"


def test_recordatorio_una_vez_a_los_3_dias(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    srv._ahora = mundo.ahora + timedelta(days=2)
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1
    srv._ahora = mundo.ahora + timedelta(days=3)
    srv.ciclo()
    srv._ahora = mundo.ahora + timedelta(days=4)
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 2 and mundo.avisos.enviados[1][0].startswith("🔁 Sigue esperando")
    assert mundo.avisos.enviados[1][1]   # con botones


def test_sat_no_la_encuentra_y_avisa_que_puede_ser_falsa(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.sat.respuestas[UUID1] = EstadoSat("no_encontrado", estado="No Encontrado")
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    assert mundo.nc.llamadas == [] and f"{UUID1}|empresa|recibida" in mundo.estado.d["sin_confirmar"]
    for horas in (1, 25, 49):
        srv._ahora = mundo.ahora + timedelta(hours=horas)
        srv.ciclo()
    assert mundo.avisos.enviados == []
    srv._ahora = mundo.ahora + timedelta(days=3, hours=1)
    srv.ciclo()
    assert "no aparece en el SAT" in mundo.avisos.enviados[-1][0] and "Puede ser falsa" in mundo.avisos.enviados[-1][0]
    assert mundo.estado.d["sin_confirmar"] == {} and mundo.nc.llamadas == []
    assert list((mundo.estado.carpeta and __import__("pathlib").Path(mundo.estado.carpeta, "pendientes")).glob("*")) == []


def test_sat_la_encuentra_despues(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.sat.respuestas[UUID1] = [EstadoSat("no_encontrado"), EstadoSat("vigente", estado="Vigente")]
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    srv._ahora = mundo.ahora + timedelta(minutes=30)
    srv.ciclo()
    assert mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026") == []          # antes de una hora no vuelve a preguntar
    srv._ahora = mundo.ahora + timedelta(hours=1)
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3 and mundo.avisos.enviados == []


def test_sat_sin_respuesta_varios_dias_pregunta(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.sat.respuestas[UUID1] = EstadoSat("error", detalle="sin conexión")
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    srv._ahora = mundo.ahora + timedelta(days=3, hours=1)
    srv.ciclo()
    assert "no pude confirmar con el SAT" in mundo.avisos.enviados[-1][0]
    assert len(mundo.nc.archivos(f"{EMPRESA}/Por revisar")) == 2


def test_cancelada_al_llegar(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.sat.respuestas[UUID1] = EstadoSat("cancelado", estado="Cancelado")
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3
    assert "ya cancelada" in mundo.avisos.enviados[-1][0]


def test_emisor_en_lista_69b_se_queda_en_revision(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.sat.respuestas[UUID1] = EstadoSat("vigente", estado="Vigente", efos=True)
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    assert "69-B" in mundo.avisos.enviados[-1][0] and len(mundo.nc.archivos(f"{EMPRESA}/Por revisar")) == 2


def test_emitida_se_guarda_sin_preguntar(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_EMPRESA, "EMPRESA EJEMPLO SAS DE CV"),
                                     receptor=("XAXX010101000", "PUBLICO EN GENERAL"))))
    srv.ciclo()
    assert mundo.nc.archivos(f"{EMPRESA}/Emitidas/2026") == [
        "2026-11-15 Publico en General 1160.00 (6f1b2c3d).pdf", "2026-11-15 Publico en General 1160.00 (6f1b2c3d).xml",
        "Facturas emitidas 2026.xlsx"]
    assert mundo.avisos.enviados == []


def test_factura_entre_tus_rfc(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_EMPRESA, "EMPRESA"), receptor=(RFC_PERSONAL, "PERSONA"))))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Emitidas/2026")) == 3
    assert len(mundo.nc.archivos(f"{PERSONAL}/Recibidas/2026")) == 3 and mundo.avisos.enviados == []


def test_personal_va_a_su_carpeta(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(receptor=(RFC_PERSONAL, "PERSONA EJEMPLO"))))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{PERSONAL}/Por revisar")) == 2
    assert "para Personal" in mundo.avisos.enviados[0][0] and not mundo.nc.archivos(f"{EMPRESA}/Por revisar")


def test_ajena_se_ignora(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(receptor=("OTR010101AB1", "OTRA EMPRESA"))))
    srv.ciclo()
    assert mundo.nc.llamadas == [] and mundo.avisos.enviados == []


def test_misma_factura_en_dos_correos(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, con_factura(cfdi()))
    mundo.llegar(2, correo([("f.zip", zip_con([("otra.xml", cfdi())]), "application/zip")]))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3


def test_adjunto_peligroso_avisa_una_vez_sin_ligas(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, correo([("factura.pdf.exe", b"MZ", "application/octet-stream")], de="pagos@malo.example"))
    srv.ciclo()
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1
    texto = mundo.avisos.enviados[0][0]
    assert texto.startswith("⚠️ Correo sospechoso en invoice@") and "malo[.]example" in texto
    assert "factura[.]pdf[.]exe" in texto and "malo.example" not in texto


def test_xml_peligroso_avisa(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(antes='<?xml-stylesheet href="http://malo.example/x.xsl"?>')))
    srv.ciclo()
    assert "contenido peligroso" in mundo.avisos.enviados[0][0] and mundo.nc.llamadas == []


def test_por_importar(mundo):
    srv = preparar(mundo)
    zip_ml = zip_con([("a.xml", cfdi(emisor=(RFC_NUEVO, "MERCADO EJEMPLO"))),
                      ("b.xml", cfdi(uuid=UUID2, emisor=(RFC_NUEVO, "MERCADO EJEMPLO")))])
    mundo.nc.poner(f"{EMPRESA}/Por importar", "noviembre.zip", zip_ml)
    mundo.nc.poner(f"{EMPRESA}/Por importar", "notas.txt", b"hola")
    mundo.nc.poner(f"{EMPRESA}/Por importar", "subiendo.zip", zip_ml, modificado=mundo.ahora.timestamp())
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 5      # dos facturas, directo, y la tabla
    assert mundo.estado.d["emisores"][RFC_NUEVO]["estado"] == "conocido"
    assert mundo.nc.archivos(f"{EMPRESA}/Por importar/Importados/2026-12") == ["noviembre.zip"]
    assert mundo.nc.archivos(f"{EMPRESA}/Por importar/No reconocidos") == ["notas.txt"]
    assert mundo.nc.archivos(f"{EMPRESA}/Por importar") == ["subiendo.zip"]
    assert mundo.avisos.enviados == []


def test_historial_callado_con_resumen(mundo):
    mundo.llegar(1, con_factura(cfdi()))
    mundo.llegar(2, con_factura(cfdi(uuid=UUID2, emisor=(RFC_NUEVO, "NUEVO"))))
    mundo.llegar(3, correo([("x.exe", b"MZ", "application/octet-stream")]))
    srv = mundo.servicio()
    srv.ciclo(historial=True)
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 5
    assert len(mundo.avisos.enviados) == 1 and mundo.avisos.enviados[0][0].startswith("📚 Historial")
    assert "Empresa Ejemplo: 2 recibidas y 0 emitidas" in mundo.avisos.enviados[0][0]
    assert {mundo.estado.d["emisores"][r]["estado"] for r in (RFC_GAS, RFC_NUEVO)} == {"historial"}
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1   # la vuelta normal ya no repite nada


def test_revision_mensual_detecta_cancelacion(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    carpeta = f"{EMPRESA}/Recibidas/2026"
    pdf_antes = mundo.nc.descargar(carpeta, "2026-11-15 Gas Mexico 1160.00 (6f1b2c3d).pdf")
    mundo.sat.respuestas[UUID1] = EstadoSat("cancelado", estado="Cancelado")
    srv._ahora = mundo.ahora.replace(year=2027, month=1, day=5)
    srv.ciclo()
    assert "Se canceló en el SAT" in mundo.avisos.enviados[-1][0]
    assert mundo.estado.d["facturas"][f"{UUID1}|empresa|recibida"]["sat_resultado"] == "cancelado"
    assert mundo.nc.descargar(carpeta, "2026-11-15 Gas Mexico 1160.00 (6f1b2c3d).pdf") != pdf_antes
    n = len(mundo.sat.consultas)
    srv.ciclo()
    assert len(mundo.sat.consultas) == n   # una vez al mes


def test_simular_no_escribe(mundo, tmp_path):
    mundo.llegar(0, correo())
    srv = mundo.servicio(simular=True)
    srv.ciclo()
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    assert mundo.nc.llamadas == [] and not (tmp_path / "estado.json").exists()


def test_nextcloud_falla_y_reintenta_el_correo(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    original = mundo.nc.subir
    fallas = {"n": 1}

    def subir(*a, **k):
        if fallas["n"]:
            fallas["n"] -= 1
            raise RuntimeError("Nextcloud no responde")
        return original(*a, **k)

    mundo.nc.subir = subir
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    assert mundo.estado.d["buzones"]["invoice@ejemplo.mx|INBOX"]["ultimo_uid"] == 0
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3


def test_avisos_sin_ligas_ni_formato(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "www.malo.example/promo &lt;b&gt;GRATIS&lt;/b&gt;"))))
    srv.ciclo()
    texto = mundo.avisos.enviados[0][0]
    assert "malo.example" not in texto and "<b>" not in texto and "/promo" not in texto


def test_boton_de_prueba(mundo):
    srv = mundo.servicio(simular=True)
    srv.procesar_boton({"data": "/fact_prueba 00000000", "id": "c", "chat_id": 1, "user_id": int(LALO),
                        "message": {"message_id": 5, "text": "🔔 prueba"}})
    assert mundo.avisos.respuestas == [("c", "Los botones funcionan ✅")]
    assert mundo.avisos.ediciones[-1][2].endswith("✅ Botón probado.")


def test_otros_botones_no_le_tocan(mundo):
    srv = mundo.servicio()
    srv.procesar_boton({"data": "/update_all", "id": "c", "user_id": int(LALO)})
    assert mundo.avisos.respuestas == []


def test_historial_con_buzon_caido_lo_dice(mundo):
    mundo.llegar(1, con_factura(cfdi()))
    mundo.buzones["admin@ejemplo.mx"] = None   # el buzón falla al listar sus carpetas
    srv = mundo.servicio()
    srv.ciclo(historial=True)
    assert "No pude leer: admin@" in mundo.avisos.enviados[-1][0]


# ---------------------------------------------------------------- 0.1.1: la carpeta del dueño nunca se crea sola
def test_sin_la_carpeta_del_duenio_no_crea_nada_y_avisa(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    compartida = mundo.nc.quitar(EMPRESA)       # p. ej. la carpeta compartida no se renombró
    mundo.nc.carpetas["Facturas"] = {}
    mundo.llegar(1, con_factura(cfdi()))
    assert srv.ciclo() is False
    assert EMPRESA not in mundo.nc.carpetas and mundo.nc.llamadas == []
    assert mundo.estado.d["buzones"]["invoice@ejemplo.mx|INBOX"]["ultimo_uid"] == 0   # el correo espera
    texto = mundo.avisos.enviados[0][0]
    assert texto.startswith("⚠️ Facturas: no encuentro en Nextcloud «Empresa - Facturas» (Empresa Ejemplo)")
    assert "ve: «Facturas», «Personal - Facturas»." in texto and "No guardo nada" in texto
    srv._ahora = mundo.ahora + timedelta(hours=2)
    assert srv.ciclo() is False and len(mundo.avisos.enviados) == 1               # un aviso al día
    mundo.nc.carpetas.update(compartida)        # ya está otra vez
    srv._ahora = mundo.ahora + timedelta(hours=3)
    assert srv.ciclo() is True
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3
    assert mundo.avisos.enviados[-1][0].startswith("✅ Facturas: ya encuentro las carpetas")


def test_simular_sin_la_carpeta_solo_lo_dice(mundo):
    mundo.nc.quitar(PERSONAL)
    mundo.llegar(0, correo())
    srv = mundo.servicio(simular=True)
    assert srv.ciclo() is True
    assert mundo.avisos.enviados == [] and PERSONAL not in mundo.nc.carpetas


def test_historial_espera_a_que_este_la_carpeta(mundo):
    mundo.llegar(1, con_factura(cfdi()))
    compartida = mundo.nc.quitar(EMPRESA)
    srv = mundo.servicio()
    assert srv.ciclo(historial=True) is False
    assert not any(t.startswith("📚") for t in mundo.avisos.textos)
    mundo.nc.carpetas.update(compartida)
    assert srv.ciclo(historial=True) is True
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3 and mundo.avisos.textos[-1].startswith("📚")


def test_boton_sin_la_carpeta_se_puede_volver_a_apretar(mundo):
    srv = preparar(mundo)
    mundo.llegar(1, con_factura(cfdi(emisor=(RFC_NUEVO, "NUEVO"))))
    srv.ciclo()
    aviso = mundo.avisos.enviados[0]
    compartida = mundo.nc.quitar(EMPRESA)
    boton(mundo, srv, aviso, "si")
    assert "No pude hacerlo ahora" in mundo.avisos.respuestas[-1][1] and mundo.avisos.ediciones == []
    assert len(mundo.estado.d["solicitudes"]) == 1
    assert mundo.estado.d["facturas"][f"{UUID1}|empresa|recibida"]["estado"] == "por_revisar"
    mundo.nc.carpetas.update(compartida)
    boton(mundo, srv, aviso, "si")
    assert mundo.avisos.respuestas[-1] == ("cb1", "Listo")
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3 and mundo.estado.d["solicitudes"] == {}


def test_sat_confirma_pero_nextcloud_falla_no_se_pierde(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.sat.respuestas[UUID1] = [EstadoSat("no_encontrado"), EstadoSat("vigente", estado="Vigente")]
    mundo.llegar(1, con_factura(cfdi()))
    srv.ciclo()
    original = mundo.nc.subir

    def subir(*a, **k):
        raise RuntimeError("Nextcloud no responde")

    mundo.nc.subir = subir
    srv._ahora = mundo.ahora + timedelta(hours=1)
    srv.ciclo()
    assert f"{UUID1}|empresa|recibida" in mundo.estado.d["sin_confirmar"]
    assert list(__import__("pathlib").Path(mundo.estado.carpeta, "pendientes").glob("*.xml"))
    mundo.nc.subir = original
    srv._ahora = mundo.ahora + timedelta(hours=2)
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3 and mundo.estado.d["sin_confirmar"] == {}


def test_nextcloud_caido_espera_y_avisa_si_sigue(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    mundo.nc.caido = RuntimeError("Connection refused")
    mundo.llegar(1, con_factura(cfdi()))
    assert srv.ciclo() is False and mundo.avisos.enviados == []
    assert mundo.estado.d["buzones"]["invoice@ejemplo.mx|INBOX"]["ultimo_uid"] == 0
    srv._ahora = mundo.ahora + timedelta(hours=13)          # 1 de la mañana: fuera de horario
    srv.ciclo()
    assert mundo.avisos.enviados == []
    srv._ahora = mundo.ahora + timedelta(hours=22)          # 10 de la mañana
    srv.ciclo()
    assert mundo.avisos.textos[-1].startswith("⚠️ Facturas: Nextcloud no responde desde hace más de 12 horas")
    mundo.nc.caido = None
    srv._ahora = mundo.ahora + timedelta(hours=23)
    assert srv.ciclo() is True
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3
    assert mundo.avisos.textos[-1] == "✅ Facturas: Nextcloud ya responde; sigo normal."


def test_contrasena_de_nextcloud_rechazada_avisa_de_inmediato(mundo):
    from facturas.nextcloud import AccesoNegado
    srv = preparar(mundo)
    mundo.nc.caido = AccesoNegado("Nextcloud rechazó usuario o contraseña (401)")
    assert srv.ciclo() is False
    assert "rechazó la contraseña" in mundo.avisos.textos[-1] and "nc_clave" in mundo.avisos.textos[-1]


def test_buzon_caido_avisa_a_las_12_horas_y_cuando_se_arregla(mundo):
    srv = preparar(mundo)
    mundo.buzones["admin@ejemplo.mx"] = None   # el buzón falla al listar sus carpetas
    for horas in (0, 6, 12):                   # 12:00, 18:00 y medianoche
        srv._ahora = mundo.ahora + timedelta(hours=horas)
        srv.ciclo()
    assert mundo.avisos.enviados == []
    srv._ahora = mundo.ahora + timedelta(hours=22)
    srv.ciclo()
    srv._ahora = mundo.ahora + timedelta(hours=23)
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1
    assert mundo.avisos.textos[0].startswith("⚠️ Facturas: no he podido revisar el buzón admin@ desde hace más de 12")
    mundo.buzones["admin@ejemplo.mx"] = {}
    srv._ahora = mundo.ahora + timedelta(hours=24)
    srv.ciclo()
    assert mundo.avisos.textos[-1] == "✅ Facturas: el buzón admin@ ya funciona."
    assert mundo.estado.d["meta"]["problemas"] == {}


def test_problemas_viejos_se_olvidan(mundo):
    srv = preparar(mundo)
    mundo.estado.d["meta"]["problemas"] = {"carpeta|x@y|Vieja": {"desde": "2026-10-01T10:00:00-06:00",
                                                                 "avisado": "2026-10-02", "visto": "2026-11-01T10:00:00-06:00"}}
    srv.ciclo()
    assert mundo.estado.d["meta"]["problemas"] == {}


def test_factura_en_zip_con_contrasena_del_rfc(mundo):   # Telcel: la clave del ZIP es tu RFC
    srv = preparar(mundo)
    conocer(mundo)
    mundo.llegar(1, correo([("factura.zip", zip_cifrado([("F.xml", cfdi())], RFC_EMPRESA), "application/zip")]))
    mundo.llegar(2, correo([("otra.zip", zip_cifrado([("G.xml", cfdi(uuid=UUID2, receptor=(RFC_PERSONAL, "PERSONA")))],
                                                     RFC_PERSONAL.lower(), aes=True), "application/zip")]))
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3
    assert len(mundo.nc.archivos(f"{PERSONAL}/Recibidas/2026")) == 3


def test_zip_que_no_abre_avisa_una_vez_por_carpeta(mundo):
    srv = preparar(mundo)
    conocer(mundo)
    cerrado = correo([("banco.zip", zip_cifrado([("F.xml", cfdi())], "clave-del-banco-99"), "application/zip")])
    mundo.llegar(1, cerrado)
    mundo.llegar(2, cerrado)
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1
    texto = mundo.avisos.textos[0]
    assert texto.startswith("🔒 Facturas: a invoice@ «INBOX» llegó una factura en un ZIP con contraseña")
    mundo.llegar(3, cerrado)
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1 and mundo.nc.llamadas == []


def test_historial_cuenta_los_zip_que_no_abren(mundo):
    cerrado = correo([("banco.zip", zip_cifrado([("F.xml", cfdi())], "clave-del-banco-99"), "application/zip")])
    mundo.llegar(1, cerrado, "admin@ejemplo.mx", "Bancos/BBVA")
    mundo.llegar(2, cerrado, "admin@ejemplo.mx", "Bancos/BBVA")
    mundo.llegar(3, con_factura(cfdi(uuid=UUID2)))
    srv = mundo.servicio()
    srv.ciclo(historial=True)
    assert len(mundo.avisos.enviados) == 1
    resumen = mundo.avisos.textos[0]
    assert "🔒 Facturas en ZIP con contraseña que no abrieron con tus RFC: admin@ «Bancos/BBVA» (2)" in resumen
    mundo.llegar(4, cerrado, "admin@ejemplo.mx", "Bancos/BBVA")
    srv.ciclo()
    assert len(mundo.avisos.enviados) == 1   # ya lo dijo el resumen


def test_zip_con_rfc_sin_homoclave(mundo):   # BBVA: el XML del estado de cuenta, con AES y el RFC sin homoclave
    mundo.llegar(0, correo(), "admin@ejemplo.mx", "Bancos/BBVA")
    srv = preparar(mundo)
    conocer(mundo)
    zip_bbva = zip_cifrado([("F.xml", cfdi())], RFC_EMPRESA[:-3], aes=True)
    mundo.llegar(1, correo([("estado.zip", zip_bbva, "application/zip")]), "admin@ejemplo.mx", "Bancos/BBVA")
    srv.ciclo()
    assert len(mundo.nc.archivos(f"{EMPRESA}/Recibidas/2026")) == 3 and mundo.avisos.enviados == []


def test_claves_zip(mundo):
    claves = mundo.servicio()._claves_zip()
    assert claves[:4] == [RFC_EMPRESA, RFC_EMPRESA.lower(), RFC_EMPRESA[:-3], RFC_EMPRESA[:-3].lower()]
    assert RFC_PERSONAL[:-3] in claves and len(claves) == len(set(claves)) == 8


def test_historial_otra_vez_dice_nada_nuevo_y_cuenta_las_ajenas(mundo):
    mundo.llegar(1, con_factura(cfdi()))
    mundo.llegar(2, con_factura(cfdi(uuid=UUID2, receptor=("XAXX010101000", "PUBLICO EN GENERAL"))))
    srv = mundo.servicio()
    srv.ciclo(historial=True)
    primero = mundo.avisos.textos[-1]
    assert "Empresa Ejemplo: 1 recibidas y 0 emitidas." in primero
    assert "1 no venían a nombre de tus RFC, entre ellas 1 a público en general (XAXX010101000): no las guardé." in primero
    srv.ciclo(historial=True)
    segundo = mundo.avisos.textos[-1]
    assert "Nada nuevo: lo de ese periodo ya estaba guardado." in segundo and "No encontré" not in segundo
