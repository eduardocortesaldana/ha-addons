"""Hey en el add-on: verificación del correo, descarga por el portal, reintentos y fichas."""
from datetime import timedelta

import yaml

from conftest import LIGA, OPCIONES_HEY, LectorFalso, correo_hey
from estados import addon, correo
from estados.portal_hey import Falla, LigaCaducada

AUTH_VIEJO = ("mx.google.com; spf=pass (google.com: domain of noreply@heybanco.com designates 189.204.226.141 "
              "as permitted sender) smtp.mailfrom=noreply@heybanco.com; dmarc=fail (p=NONE sp=NONE dis=NONE) "
              "header.from=hey.inc")
DOMINIOS = ("hey.inc", "heybanco.com", "banregio.com")


# ---------------------------------------------------------------- correo
def test_verificacion_de_gmail():
    assert correo.verificado_por(correo_hey(), DOMINIOS)
    assert correo.verificado_por(correo_hey(auth=AUTH_VIEJO), DOMINIOS)          # 2022-2024: solo SPF
    assert "SPF de heybanco.com" in correo.verificacion_vista(correo_hey(auth=AUTH_VIEJO))
    malo = "mx.google.com; dkim=pass header.i=@malo.com; spf=pass (x) smtp.mailfrom=a@heybanco.com.evil.net"
    assert not correo.verificado_por(correo_hey(auth=malo), DOMINIOS)
    assert not correo.verificado_por(correo_hey(auth=None), DOMINIOS)
    assert not correo.verificado_por(correo_hey(auth="otro.servidor; dkim=pass header.i=@hey.inc"), DOMINIOS)
    assert not correo.verificado_por(correo_hey(auth="mx.google.com; dkim=fail header.i=@hey.inc; spf=softfail "
                                                     "smtp.mailfrom=a@hey.inc"), DOMINIOS)


def test_titular_y_liga():
    m = correo_hey()
    assert correo.titular_en(m, "empresa ejemplo  s.a. de c.v.")
    assert correo.titular_en(m, "EMPRESA EJEMPLO SA DE CV")                       # sin puntos
    assert correo.titular_en(correo_hey(titular="JOSÉ PÉREZ"), "Jose Perez")     # sin acentos
    assert not correo.titular_en(m, "PERSONA EJEMPLO")
    assert not correo.titular_en(correo_hey(titular="EMPRESA EJEMPLOS SA"), "EMPRESA EJEMPLO SA")  # palabra completa
    liga, otros = correo.liga_al_portal(m, "miecu.hey.inc")
    assert liga == LIGA and otros == []
    viejo = correo_hey(liga="https://miecu.banregio.com/#/abc", extra_html='<a href="https://www.facebook.com/x">f</a>')
    liga, otros = correo.liga_al_portal(viejo, "miecu.hey.inc")
    assert liga is None and otros == ["miecu.banregio.com", "www.facebook.com"]
    # liga con rastreo de Amazon: se abre el destino real
    rastreada = "https://abcd.r.mx-central-1.awstrack.me/L0/https:%2F%2Fmiecu.hey.inc%2F%23%2FTOKEN%3Fhey=1/1/0100/x"
    liga, _ = correo.liga_al_portal(correo_hey(liga=rastreada), "miecu.hey.inc")
    assert liga == "https://miecu.hey.inc/#/TOKEN?hey=1"
    # http (sin s) o un host parecido no cuentan
    assert correo.liga_al_portal(correo_hey(liga="http://miecu.hey.inc/#/x"), "miecu.hey.inc")[0] is None
    assert correo.liga_al_portal(correo_hey(liga="https://miecu.hey.inc.evil.net/#/x"), "miecu.hey.inc")[0] is None


def test_periodo_del_asunto(cfg):
    b = next(x for x in cfg.bancos if x.id == "hey_empresa")
    assert correo.coincide(b, correo_hey("[10/2026]"), cfg.zona) == (2026, 10)
    assert correo.coincide(b, correo_hey("(02/2024)"), cfg.zona) == (2024, 2)
    assert correo.coincide(b, correo_hey("[13/2026]"), cfg.zona) is None
    assert correo.coincide(b, correo_hey(de="alertas@heybanco.com"), cfg.zona) is None   # otro remitente


# ---------------------------------------------------------------- fichas generadas por el add-on
def test_fichas_del_addon(cfg):
    ids = {b.id for b in cfg.bancos}
    assert ids == {"bbva", "hey_empresa", "hey_personal", "hey_tarjeta"}
    e = next(b for b in cfg.bancos if b.id == "hey_empresa")
    assert e.portal.host == "miecu.hey.inc" and e.portal.cuenta == "123456789012" and e.portal.dato2 == "55555"
    assert e.correo.titular == "EMPRESA EJEMPLO S.A. DE C.V." and e.correo.autenticado == DOMINIOS
    assert e.correo.buzon == "gmail_empresa" and cfg.buzones["gmail_empresa"].carpeta == "Bancos/Hey Empresa/Estados de cuenta"
    assert e.nombre_para(2026, 10) == "2026-10 Hey Empresa.pdf" and e.recordatorio.desde_dia == 10
    t = next(b for b in cfg.bancos if b.id == "hey_tarjeta")
    assert t.correo is None and t.portal is None and t.pdf_periodo is not None and t.recordatorio.desde_dia == 10
    # sin hey_activo no hay nada de Hey ni de Gmail
    sin = addon.armar_bancos_yml({**OPCIONES_HEY, "hey_activo": False, "hey_tarjeta_activo": False})
    assert set(sin["bancos"]) == {"bbva"} and set(sin["buzones"]) == {"principal"}
    texto = yaml.safe_dump(addon.armar_bancos_yml(OPCIONES_HEY))
    assert not any(s in texto for s in ("clave-gmail", "123456789012", "55555", "210987654321", "01/01/1990"))


def test_opciones_obligatorias(monkeypatch, tmp_path):
    ruta = tmp_path / "options.json"
    monkeypatch.setattr(addon, "OPCIONES", ruta)
    import json
    ruta.write_text(json.dumps({**OPCIONES_HEY, "hey_empresa_cuenta": ""}), encoding="utf-8")
    try:
        addon.leer_opciones()
        raise AssertionError("debió faltar hey_empresa_cuenta")
    except SystemExit as e:
        assert "hey_empresa_cuenta" in str(e.code)
    ruta.write_text(json.dumps({**OPCIONES_HEY, "hey_activo": False, "hey_tarjeta_activo": False,
                                "gmail_clave": "", "hey_empresa_cuenta": ""}), encoding="utf-8")
    assert addon.leer_opciones()["hey_activo"] is False


# ---------------------------------------------------------------- el servicio
def test_descarga_y_guarda(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {5: correo_hey("[10/2026]")}
    mundo.portal = [[("estado.pdf", b"%PDF-1.4 x", "PDF"), ("estado.xml", b"<xml/>", "XML")]]
    srv = mundo.servicio()
    srv.ciclo()                       # primera vuelta: solo toma nota de dónde va el buzón
    assert mundo.llamadas == []
    LectorFalso.BUZONES["gmail_empresa"][6] = correo_hey("[10/2026]")
    srv.ciclo()
    assert mundo.llamadas == [(LIGA, "123456789012", "55555")]
    carpeta = mundo.nc.carpetas["Empresa - Estados de cuenta/Hey"]
    assert set(carpeta) == {"2026-10 Hey Empresa.pdf", "2026-10 Hey Empresa.xml"}
    assert mundo.avisos.enviados[-1].startswith("✅ Hey Empresa: llegó tu estado de octubre 2026")
    assert "(con su XML)" in mundo.avisos.enviados[-1]
    assert "123456789012" not in " ".join(mundo.avisos.enviados)
    assert mundo.estado.d["avisos"]["hey_empresa|2026-10"] == "2026-11-02"
    assert mundo.estado.d["portal_pendientes"] == {}


def test_ya_esta_no_abre_el_portal(mundo):
    mundo.nc.subir("Empresa - Estados de cuenta/Hey", "2026-10 Hey Empresa.pdf", b"%PDF-1.4")
    LectorFalso.BUZONES["gmail_empresa"] = {1: correo_hey("[10/2026]")}
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    assert mundo.llamadas == [] and mundo.avisos.enviados == []


def test_correo_dudoso_no_abre_el_portal(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {
        1: correo_hey("[08/2026]", auth="mx.google.com; dkim=pass header.i=@malo.com"),
        2: correo_hey("[09/2026]", liga="https://miecu.banregio.com/#/x"),
        3: correo_hey("[07/2026]", titular="OTRA EMPRESA"),
    }
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    assert mundo.llamadas == []
    textos = " | ".join(mundo.avisos.enviados)
    assert "Gmail no lo verificó como del banco" in textos and "no trae liga a miecu.hey.inc" in textos
    assert "julio 2026" not in textos          # el de otra cuenta (otro titular) solo se ignora, sin aviso
    assert len(mundo.avisos.enviados) == 2 and all(t.startswith("⚠️ Hey Empresa") for t in mundo.avisos.enviados)


def test_simular_no_abre_el_portal(mundo):
    LectorFalso.BUZONES["gmail_personal"] = {1: correo_hey("[10/2026]", titular="PERSONA EJEMPLO")}
    srv = mundo.servicio(simular=True)
    srv.releer = True
    srv.ciclo()
    assert mundo.llamadas == [] and mundo.avisos.enviados == []
    assert mundo.nc.carpetas["Personal - Estados de cuenta/Hey"] == {}


def test_reintentos_del_portal(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {9: correo_hey("[10/2026]")}
    falla = Falla("di clic en descargar pero no llegó ningún archivo (el portal avisó: alert «Datos incorrectos»; "
                  "el servidor respondió: GET miecu.hey.inc/api/[…] → 504 text/html; 3 intentos)")
    mundo.portal = [falla, falla, [("estado.pdf", b"%PDF-1.4 ok", "PDF")]]
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()                                   # día 1: falla → se encola
    assert len(mundo.llamadas) == 1
    pend = mundo.estado.d["portal_pendientes"]["hey_empresa|2026-10"]
    assert pend["uid"] == 9 and pend["buzon"] == "gmail_empresa" and pend["intentos"] == 1
    assert mundo.avisos.enviados[-1].startswith("📬 Hey Empresa: ya salió tu estado de octubre 2026, pero no pude")
    assert "error 504" in mundo.avisos.enviados[-1] and "hasta 2 días más" in mundo.avisos.enviados[-1]
    assert "[…]" not in mundo.avisos.enviados[-1]
    srv.ciclo()                                   # misma fecha: no insiste
    assert len(mundo.llamadas) == 1
    mundo.ahora += timedelta(days=1)
    mundo.servicio().ciclo()                      # día 2: falla otra vez, sin aviso nuevo
    assert len(mundo.llamadas) == 2 and len(mundo.avisos.enviados) == 1
    assert mundo.estado.d["portal_pendientes"]["hey_empresa|2026-10"]["intentos"] == 2
    mundo.ahora += timedelta(days=1)
    mundo.servicio().ciclo()                      # día 3: el banco responde
    assert len(mundo.llamadas) == 3
    assert "2026-10 Hey Empresa.pdf" in mundo.nc.carpetas["Empresa - Estados de cuenta/Hey"]
    assert mundo.avisos.enviados[-1].startswith("✅ Hey Empresa")
    assert mundo.estado.d["portal_pendientes"] == {}


def test_se_rinde_despues_de_los_dias(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {9: correo_hey("[10/2026]")}
    mundo.portal = [Falla("x 504"), Falla("x 504"), Falla("x 504")]
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    for _ in range(2):
        mundo.ahora += timedelta(days=1)
        mundo.servicio().ciclo()
    assert len(mundo.llamadas) == 3 and mundo.estado.d["portal_pendientes"] == {}
    assert mundo.avisos.enviados[-1].startswith("📬 Hey Empresa: llevo 3 intentos")
    assert "Bájalo de la app" in mundo.avisos.enviados[-1]


def test_reintento_fuera_de_horario_y_subido_a_mano(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {9: correo_hey("[10/2026]")}
    mundo.portal = [Falla("x 504")]
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    mundo.ahora = mundo.ahora.replace(hour=23) + timedelta(days=1)   # fuera del horario de recordatorios
    mundo.servicio().ciclo()
    assert len(mundo.llamadas) == 1
    mundo.nc.subir("Empresa - Estados de cuenta/Hey", "2026-10 Hey Empresa.pdf", b"%PDF")   # alguien lo subió a mano
    mundo.ahora = mundo.ahora.replace(hour=12)
    mundo.servicio().ciclo()
    assert len(mundo.llamadas) == 1 and mundo.estado.d["portal_pendientes"] == {}


def test_liga_caducada(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {9: correo_hey("[10/2026]")}
    mundo.portal = [LigaCaducada("la página dice que la liga ya no sirve")]
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    assert mundo.estado.d["portal_pendientes"] == {}
    assert "la liga del correo ya no sirve" in mundo.avisos.enviados[-1]


def test_tarjeta_recordatorio_y_renombrado(mundo):
    from pdf_simple import TARJETA_HEY, pdf_con_texto
    carpeta = "Personal - Estados de cuenta/Hey Tarjeta"
    mundo.nc.subir(carpeta, "lo que bajé de la app.pdf", pdf_con_texto(TARJETA_HEY))
    mundo.nc.subir(carpeta, "otra cosa.pdf", b"%PDF-1.4 sin periodo")
    mundo.ahora = mundo.ahora.replace(day=12, hour=12)
    srv = mundo.servicio()
    srv.ciclo()
    assert set(mundo.nc.carpetas[carpeta]) == {"2026-11 Hey Tarjeta.pdf", "otra cosa.pdf"}   # corte 25-nov
    assert any(t == "✅ Hey Tarjeta de crédito: guardé «2026-11 Hey Tarjeta.pdf»." for t in mundo.avisos.enviados)
    assert any(t.startswith("⚠️ Hey Tarjeta de crédito: no pude leer el periodo de «otra cosa.pdf»")
               for t in mundo.avisos.enviados)
    recordatorios = [t for t in mundo.avisos.enviados if t.startswith("⏰ Hey Tarjeta de crédito")]
    assert len(recordatorios) == 1 and "octubre 2026" in recordatorios[0] and "Bájalo de la app" in recordatorios[0]


def test_tarjeta_sin_renombrar_con_guion():
    fichas = addon.armar_bancos_yml({**OPCIONES_HEY, "hey_tarjeta_pdf_periodo": "-"})["bancos"]
    assert "pdf" not in fichas["hey_tarjeta"]
    assert addon.armar_bancos_yml(OPCIONES_HEY)["bancos"]["hey_tarjeta"]["pdf"]["periodo"] == addon.REGLA_PDF_HEY_TARJETA


def test_periodo_bbva_numerico_sigue_igual(cfg):
    from pdf_simple import pdf_con_texto
    from estados import pdf
    b = next(x for x in cfg.bancos if x.id == "bbva")
    texto = pdf.a_texto(pdf_con_texto([(50, 700, "BBVA Maestra PyME"),
                                       (50, 680, "Periodo DEL 01/10/2026 AL 31/10/2026")]))
    assert pdf.periodo(b, texto) == (2026, 10)

def test_probar_correo_explica(mundo, capsys):
    LectorFalso.BUZONES["gmail_empresa"] = {1: correo_hey("[10/2026]"), 2: correo_hey("[09/2026]", auth=None)}
    mundo.nc.subir("Empresa - Estados de cuenta/Hey", "2026-09 Hey Empresa.pdf", b"%PDF")
    mundo.servicio().probar_correo(60)
    salida = capsys.readouterr().out
    assert "lo bajaría del portal (Gmail verificó firma DKIM de hey.inc" in salida
    assert "ya está en Nextcloud, no haría nada" in salida
    assert mundo.llamadas == []


def test_probar_hey_baja_a_la_carpeta_de_prueba(mundo, capsys):
    LectorFalso.BUZONES["gmail_empresa"] = {1: correo_hey("[09/2026]", fecha="Sat, 3 Oct 2026 10:00:00 -0600"),
                                            2: correo_hey("[10/2026]")}
    LectorFalso.BUZONES["gmail_personal"] = {}
    mundo.nc.subir("Empresa - Estados de cuenta/Hey", "2026-10 Hey Empresa.pdf", b"%PDF")
    mundo.servicio().probar_hey()
    assert mundo.llamadas == [(LIGA, "123456789012", "55555")]        # el más reciente, aunque ya esté
    assert "2026-10 Hey Empresa.pdf" in mundo.nc.carpetas["Empresa - Estados de cuenta/Hey/Prueba add-on"]
    assert "No hay correos" in capsys.readouterr().out               # la personal no tenía correos
    assert mundo.estado.d["portal_pendientes"] == {}


def test_datos_de_identidad_nunca_salen(mundo, caplog):
    """Aunque un error del navegador trajera los datos, ni el registro ni el aviso los muestran."""
    LectorFalso.BUZONES["gmail_personal"] = {3: correo_hey("[10/2026]", titular="PERSONA EJEMPLO")}
    mundo.portal = [Falla('locator.fill: Timeout; - fill("210987654321") - fill("01/01/1990") en '
                          'https://miecu.hey.inc/#/TOKENDEPRUEBALARGOTOKENDEPRUEBALARGO%3D')]
    srv = mundo.servicio()
    srv.releer = True
    with caplog.at_level("INFO"):
        srv.ciclo()
    todo = caplog.text + " ".join(mundo.avisos.enviados)
    for secreto in ("210987654321", "01/01/1990", "TOKENDEPRUEBALARGO"):
        assert secreto not in todo
    assert "📬 Hey Personal" in mundo.avisos.enviados[-1]


def test_bbva_sigue_igual(mundo):
    """Regresión: un correo de BBVA sin PDF (o que no se pudo abrir) sigue avisando para bajarlo a mano."""
    import email as _email
    import email.policy as _policy
    raw = ("From: Atencion <clientes@bbva.mx>\r\nTo: admin@ejemplo.com\r\nDate: Mon, 2 Nov 2026 09:00:00 -0600\r\n"
           "Subject: Atención a Clientes BBVA\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
           "Hola, te compartimos el estado de cuenta de tu cuenta.\r\n").encode()
    LectorFalso.BUZONES["principal"] = {1: _email.message_from_bytes(raw, policy=_policy.default)}
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    assert mundo.llamadas == []
    assert any(t.startswith("📬 BBVA Maestra PyME: ya salió tu estado de cuenta de octubre 2026") for t in mundo.avisos.enviados)


def test_titular_de_otra_cuenta_en_probar_hey(mundo, capsys):
    LectorFalso.BUZONES["gmail_empresa"] = {1: correo_hey("[10/2026]"), 2: correo_hey("[10/2026]", titular="PERSONA EJEMPLO")}
    LectorFalso.BUZONES["gmail_personal"] = {}
    mundo.servicio().probar_hey()
    assert len(mundo.llamadas) == 1                  # tomó el de la empresa aunque el más nuevo era de otra cuenta
    assert mundo.avisos.enviados[-1].endswith("(prueba).") and "Prueba add-on" in mundo.avisos.enviados[-1]


def test_recordatorio_mientras_reintenta(mundo):
    LectorFalso.BUZONES["gmail_empresa"] = {9: correo_hey("[10/2026]")}
    mundo.portal = [Falla("x 504"), Falla("x 504")]
    mundo.ahora = mundo.ahora.replace(day=10, hour=12)
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    rec = [t for t in mundo.avisos.enviados if t.startswith("⏰ Hey Empresa")]
    assert len(rec) == 1 and "lo sigo intentando bajar del portal" in rec[0]


def test_probar_hey_elige_por_fecha_no_por_uid(mundo):
    """En una etiqueta de Gmail aplicada de golpe, el correo más nuevo puede tener el UID más bajo."""
    LectorFalso.BUZONES["gmail_empresa"] = {1: correo_hey("[10/2026]"),
                                            2: correo_hey("[09/2026]", fecha="Sat, 3 Oct 2026 10:00:00 -0600")}
    LectorFalso.BUZONES["gmail_personal"] = {}
    mundo.servicio().probar_hey()
    assert "2026-10 Hey Empresa.pdf" in mundo.nc.carpetas["Empresa - Estados de cuenta/Hey/Prueba add-on"]


# ---------------------------------------------------------------- correos repetidos (1.1.3)
def test_correo_repetido_avisa_una_vez(mundo, caplog):
    """Hey mandó dos veces el correo de julio 2022 (portal viejo): un solo ⚠️ por vuelta."""
    viejo = "https://miecu.banregio.com/#/x"
    LectorFalso.BUZONES["gmail_empresa"] = {1: correo_hey("[07/2022]", liga=viejo),
                                            2: correo_hey("[07/2022]", liga=viejo)}
    srv = mundo.servicio()
    srv.releer = True
    with caplog.at_level("INFO"):
        srv.ciclo()
    assert len(mundo.avisos.enviados) == 1 and mundo.avisos.enviados[0].startswith("⚠️ Hey Empresa")
    assert "ya salió en esta vuelta" in caplog.text
    srv.releer = True
    srv.ciclo()                                   # otra vuelta (releer otra vez): vuelve a avisar, una vez
    assert len(mundo.avisos.enviados) == 2


def test_aviso_distinto_del_mismo_mes_si_sale(mundo):
    """Solo se calla un aviso idéntico: un correo dudoso no tapa a otro con otro problema ni al bueno."""
    LectorFalso.BUZONES["gmail_empresa"] = {
        1: correo_hey("[10/2026]", auth="mx.google.com; dkim=pass header.i=@malo.com"),
        2: correo_hey("[10/2026]", liga="https://miecu.banregio.com/#/x"),
        3: correo_hey("[10/2026]"),
    }
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    textos = mundo.avisos.enviados
    assert len(textos) == 3 and textos[0].startswith("⚠️") and textos[1].startswith("⚠️")
    assert textos[2].startswith("✅ Hey Empresa: llegó tu estado de octubre 2026")
    assert len(mundo.llamadas) == 1


def test_correo_repetido_no_insiste_en_el_portal(mundo):
    """Si el portal ya falló hoy, la copia repetida no lo vuelve a intentar ni gasta un día de reintentos;
    el reintento de mañana usa la copia más nueva."""
    LectorFalso.BUZONES["gmail_empresa"] = {9: correo_hey("[10/2026]"), 10: correo_hey("[10/2026]")}
    mundo.portal = [Falla("x 504"), [("estado.pdf", b"%PDF-1.4 ok", "PDF")]]
    srv = mundo.servicio()
    srv.releer = True
    srv.ciclo()
    assert len(mundo.llamadas) == 1
    pend = mundo.estado.d["portal_pendientes"]["hey_empresa|2026-10"]
    assert pend["intentos"] == 1 and pend["uid"] == 10
    assert len(mundo.avisos.enviados) == 1 and mundo.avisos.enviados[0].startswith("📬 Hey Empresa: ya salió")
    mundo.ahora += timedelta(days=1)
    mundo.servicio().ciclo()                      # día 2: reintento con la copia 10
    assert len(mundo.llamadas) == 2 and mundo.avisos.enviados[-1].startswith("✅ Hey Empresa")
    assert mundo.estado.d["portal_pendientes"] == {}
