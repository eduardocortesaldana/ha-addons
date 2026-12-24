"""Las piezas en físico que comparten varias publicaciones: qué usa cada publicación según su título, la cuenta que
baja con cada venta, los avisos y los comandos /piezas y /receta. Con piezas falsas."""
import logging

import pytest
from conftest import envio, escribir, orden, publicacion

from ventas import piezas, textos
from ventas.estado import Estado
from ventas.mercadolibre import ErrorMl
from ventas.servicio import PERMISO_STOCK, SIN_PIEZAS

PP = "Filtro Polipropileno 5 Micras Purikor 2.5x10"
KIT = "Kit 3 Filtros Polipropileno 5 Micras Purikor"
KIT6 = "Kit 6 Filtros Polipropileno 5 Micras Purikor"
CARBON = "Filtro Carbón Activado Block Purikor 2.5x10"
DUO = "Kit Purikor Filtro Polipropileno + Filtro Carbón Activado"
SAL = "Sal en grano 25 kg"
PUBLICACIONES = {"pp": ("MLM1001", PP), "kit": ("MLM1002", KIT), "sal": ("MLM1003", SAL), "kit6": ("MLM1006", KIT6),
                 "carbon": ("MLM1007", CARBON), "duo": ("MLM1008", DUO)}
CLAVES = ["polipropileno", "carbon", "plisado", "sal"]
VER = "Con /piezas ves para cuánto alcanza en cada publicación."


# ------------------------------------------------------------------ la receta que sale del título
@pytest.mark.parametrize("titulo, receta", [
    (PP, {"polipropileno": 1}),
    (KIT, {"polipropileno": 3}),
    ("Pack De 6 Filtros Polipropileno 2.5 X 10 5 Micras", {"polipropileno": 6}),
    ("Paquete Con 3 Filtros De Polipropileno", {"polipropileno": 3}),
    ("Juego De 4 Cartuchos Polipropileno 5 Micras", {"polipropileno": 4}),
    ("Filtro Polipropileno 5 Micras 3 Piezas", {"polipropileno": 3}),
    ("Filtro Polipropileno 6 Pack", {"polipropileno": 6}),
    ("FILTRO CARBÓN ACTIVADO BLOCK 2.5X10", {"carbon": 1}),
    ("Cartuchos Plisados 5 Micras Lavables", {"plisado": 1}),
    (DUO, {"polipropileno": 1, "carbon": 1}),
    ("Kit 2 Filtros Polipropileno + Carbón Activado", {"polipropileno": 1, "carbon": 1}),
    ("Kit 2 Filtros: Polipropileno Y Carbón Activado", {"polipropileno": 1, "carbon": 1}),
    ("Kit 6 Filtros Polipropileno Y Carbón", {"polipropileno": 3, "carbon": 3}),
    ("Kit 3 Filtros Polipropileno + 2 Filtros Carbón", {"polipropileno": 3, "carbon": 2}),
    ("3 Filtros Polipropileno Y 2 Cartuchos Carbón", {"polipropileno": 3, "carbon": 2}),
    ("Polipropileno 3 Piezas Y Carbón 2 Piezas", {"polipropileno": 3, "carbon": 2}),
    ("Kit 3 Polipropileno + Carbón", {"polipropileno": 3, "carbon": 1}),
    ("Sal Pellets 20 Kg Para Suavizador", {"sal": 1}),
    # una medida no es una cantidad
    ("Kit 10 Pulgadas Filtro Polipropileno", {"polipropileno": 1}),
    ("Filtro Polipropileno 2.5 X 10 Filtros De Agua", {"polipropileno": 1}),
    ("Filtro Polipropileno Kit 2.5x10", {"polipropileno": 1}),
    # la misma pieza dos veces en el título cuenta una
    ("Filtro Polipropileno Sedimentos Cartucho Polipropileno", {"polipropileno": 1}),
    ("Portafiltro 10 Pulgadas Transparente", {}),
    ("", {}),
    (None, {}),
])
def test_receta_del_titulo(titulo, receta):
    assert piezas.receta_del_titulo(titulo, CLAVES) == receta


def test_entre_dos_nombres_gana_el_mas_largo():
    claves = ["plisado", "plisado 5 micras", "carbon", "carbon block"]
    assert piezas.receta_del_titulo("Filtro Plisado 5 Micras", claves) == {"plisado 5 micras": 1}
    assert piezas.receta_del_titulo("Kit 3 Filtros Plisados 5 Micras", claves) == {"plisado 5 micras": 3}
    assert piezas.receta_del_titulo("Filtro Plisado 1 Micra", claves) == {"plisado": 1}
    assert piezas.receta_del_titulo("Filtro Carbon Block", claves) == {"carbon block": 1}
    assert piezas.receta_del_titulo("Filtro Carbón Granular", claves) == {"carbon": 1}


def test_lo_que_no_reconoce_del_titulo():
    assert piezas.sin_reconocer("Kit Purikor PP + Carbón Activado", CLAVES) == ["Kit Purikor PP"]
    assert piezas.sin_reconocer(DUO, CLAVES) == []
    assert piezas.sin_reconocer("Portafiltro + Llave", CLAVES) == []      # no nombra ninguna: «no sé qué usa»
    assert piezas.sin_reconocer(PP, CLAVES) == []


# ------------------------------------------------------------------ lo que se escribe en el bot
@pytest.mark.parametrize("texto, leido", [
    ("polipropileno 40", ("polipropileno", "polipropileno", "fijar", 40)),
    ("Polipropileno  +50", ("polipropileno", "polipropileno", "sumar", 50)),
    ("polipropileno -2", ("polipropileno", "polipropileno", "sumar", -2)),
    ("polipropileno - 2", ("polipropileno", "polipropileno", "sumar", -2)),
    ("polipropileno –2", ("polipropileno", "polipropileno", "sumar", -2)),     # la raya que pone el teléfono
    ("Carbón Activado 20", ("carbon activado", "carbón activado", "fijar", 20)),
    ("plisado 5 micras 30", ("plisado 5 micras", "plisado 5 micras", "fijar", 30)),
    ("polipropileno min 15", ("polipropileno", "polipropileno", "minimo", 15)),
    ("polipropileno mínimo 0", ("polipropileno", "polipropileno", "minimo", 0)),
    ("sal borrar", ("sal", "sal", "borrar", 0)),
    ("40 polipropileno", ("polipropileno", "polipropileno", "fijar", 40)),
    ("+50 polipropileno", ("polipropileno", "polipropileno", "sumar", 50)),
])
def test_leer_pieza(texto, leido):
    assert piezas.leer_pieza(texto) == leido


@pytest.mark.parametrize("texto, error", [
    ("polipropileno", "No entendí"), ("", "No entendí"), ("polipropileno 1234567", "No entendí"),
    ("5 40", "va con letras"), ("min 3", "«min» no sirve como nombre"), ("nada 3", "no sirve como nombre"),
    ("a min 5", "va con letras"),
    ("una pieza con demasiadas palabras 5", "va con letras"),
])
def test_leer_pieza_mal_escrita(texto, error):
    with pytest.raises(piezas.ErrorPiezas, match=error):
        piezas.leer_pieza(texto)


def test_leer_receta():
    llevo = {"polipropileno": {"nombre": "polipropileno"}, "carbon": {"nombre": "carbón"}}
    assert piezas.leer_receta("6 polipropileno", llevo) == {"polipropileno": 6}
    assert piezas.leer_receta("1 Polipropileno + 2 carbón", llevo) == {"polipropileno": 1, "carbon": 2}
    assert piezas.leer_receta("polipropileno+carbones", llevo) == {"polipropileno": 1, "carbon": 1}
    assert piezas.leer_receta("2 x polipropilenos", llevo) == {"polipropileno": 2}
    with pytest.raises(piezas.ErrorPiezas, match="No llevo ninguna pieza «plisado». Las que llevo: carbón, polipro"):
        piezas.leer_receta("3 plisado", llevo)
    for mala, error in (("0 carbon", "de 1 en adelante"), ("6", "No entendí"), ("1 carbon +", "No entendí")):
        with pytest.raises(piezas.ErrorPiezas, match=error):
            piezas.leer_receta(mala, llevo)


def test_cuentas():
    llevo = {"polipropileno": {"nombre": "polipropileno", "cantidad": 13}, "carbon": {"nombre": "carbón",
                                                                                      "cantidad": 2},
             "sal": {"nombre": "sal", "cantidad": -1}}
    assert piezas.alcanza({"polipropileno": 6}, llevo) == 2
    assert piezas.alcanza({"polipropileno": 1, "carbon": 1}, llevo) == 2
    assert piezas.alcanza({"sal": 1}, llevo) == 0 and piezas.alcanza({}, llevo) is None
    assert piezas.dicha({"polipropileno": 1, "carbon": 2}, llevo) == "1 polipropileno + 2 carbón"
    assert piezas.quedan(llevo["polipropileno"]) == "Quedan 13 de polipropileno"
    assert piezas.quedan({"nombre": "sal", "cantidad": 1}) == "Queda 1 de sal"
    assert piezas.quedan(llevo["sal"]) == "Ya no queda sal"


# ------------------------------------------------------------------ en el servicio
def preparar(m, simular=False, **cantidades):
    """Primera vuelta sin ventas y, si se piden, las piezas ya dadas de alta (polipropileno=40…)."""
    srv = m.servicio(simular=simular)
    assert srv.ciclo() is True
    for nombre, n in cantidades.items():
        escribir(m, srv, f"/piezas {nombre} {n}")
    srv.revisar_stock()                # lo que queda pendiente después de cambiar una pieza
    m.tg.enviados.clear()
    m.tg.mensajes.clear()
    return srv


def publicar(m, **cantidades):
    for clave, n in cantidades.items():
        numero, titulo = PUBLICACIONES[clave]
        m.ml.items[numero] = publicacion(numero, titulo, n)


def venta(m, numero, envio_id, que="kit", cantidad=1, estado_envio=None, **kw):
    item, titulo = PUBLICACIONES[que]
    m.ml.ordenes = [orden(numero, envio=envio_id, titulo=titulo, cantidad=cantidad, item=item, **kw)] + m.ml.ordenes
    m.ml.envios[envio_id] = estado_envio or envio()


def hay(m, nombre="polipropileno"):
    return m.estado.d["piezas"][nombre]["cantidad"]


def avisos(m):
    """Los avisos de las piezas (no los de ventas ni los del stock de cada publicación)."""
    return [t for t in m.tg.textos if t.startswith(("📦", "⛔ Ya no alcanza", "⚠️ Ofreces"))]


def test_sin_piezas_dice_como_empezar(mundo):
    srv = preparar(mundo)
    publicar(mundo, pp=20)
    escribir(mundo, srv, "/piezas")
    assert mundo.tg.textos == [SIN_PIEZAS] and mundo.ml.consultadas == []
    venta(mundo, 1, 501)
    srv.ciclo()
    assert mundo.estado.d["piezas"] == {} and "piezas" not in mundo.estado.d["envios"]["501"]


def test_alta_y_cambios_de_una_pieza(mundo):
    srv = preparar(mundo)
    conversacion = [
        ("/piezas Polipropileno 40", "polipropileno: 40 en físico. Te aviso cuando queden 10 o menos."),
        ("/piezas polipropileno +50", "polipropileno: 40 → 90 en físico. Te aviso cuando queden 10 o menos."),
        ("/pieza polipropileno -2", "polipropileno: 90 → 88 en físico. Te aviso cuando queden 10 o menos."),
        ("/piezas polipropileno min 15", "polipropileno: 88 en físico. Te aviso cuando queden 15 o menos."),
        ("/piezas 12 polipropileno", "polipropileno: 12 en físico. Ya son 15 o menos; te aviso cuando se acaben."),
        ("/piezas polipropileno -12", "polipropileno: 12 → 0 en físico."),
        ("/piezas polipropileno min 0", "polipropileno: 0 en físico. No te aviso cuando queden pocas."),
        ("/piezas carbon +5", "No llevo ninguna pieza «carbon». Para empezar a llevarla, dime cuántas tienes: "
                              "/piezas carbon 40"),
        ("/piezas polipropileno 9999999", "No entendí. Así se usa:\n" + piezas.EJEMPLOS),
        ("/piezas polipropileno -999999", "polipropileno: 0 → -999999 en físico."),
        ("/piezas polipropileno -1", "Ese número es demasiado grande."),
        ("/piezas polipropileno 0", "polipropileno: 0 en físico."),
    ]
    for escrito, respuesta in conversacion:
        escribir(mundo, srv, escrito)
        assert mundo.tg.textos[-1] == respuesta, escrito
    assert all(siempre for _, _, siempre, _ in mundo.tg.enviados)
    guardado = Estado(mundo.estado.ruta).d["piezas"]
    assert guardado == {"polipropileno": {"nombre": "polipropileno", "cantidad": 0, "minimo": 0, "nivel": "ok"}}
    escribir(mundo, srv, "/piezas polipropileno borrar")
    assert mundo.tg.textos[-1] == "Ya no llevo la cuenta de polipropileno."
    assert Estado(mundo.estado.ruta).d["piezas"] == {}


def test_al_dar_de_alta_una_pieza_dice_cuantas_publicaciones_la_usan(mundo):
    publicar(mundo, pp=20, kit=7, kit6=3, carbon=6, duo=6, sal=16)
    srv = preparar(mundo)
    corregir = "Con /piezas ves qué usa cada una y lo corriges si hace falta."
    for escrito, dicho in [
            ("/piezas polipropileno 100", "polipropileno: la usan 4 de tus publicaciones, que ofrecen 65."),
            ("/piezas carbon 4", "carbon: la usan 2 de tus publicaciones, que ofrecen 12: más de las 4 que tienes. ⚠️"),
            ("/piezas sal 16", "sal: la usa 1 de tus publicaciones, que ofrece 16."),
            ("/piezas pp 5", "⚠️ pp: ninguna de tus publicaciones la nombra en su título, así que ninguna venta la "
                             "descuenta. Ponle el nombre con el que sale en los títulos, o dime qué publicación la "
                             "usa con /receta.")]:
        escribir(mundo, srv, escrito)
        mundo.tg.enviados.clear()
        assert srv.revisar_stock() is not None           # no espera a la hora: lo revisa enseguida
        assert [(t, siempre) for t, _, siempre, _ in mundo.tg.enviados] == [(f"{dicho}\n{corregir}", True)], escrito
    assert mundo.estado.d["piezas"]["carbon"]["sobra"] is True      # ya lo dijo: no lo repite como aviso aparte
    assert "piezas_nuevas" not in mundo.estado.d["meta"]
    escribir(mundo, srv, "/piezas carbon 3")             # cambiar una que ya llevas no lo repite
    escribir(mundo, srv, "/piezas plisado 9")            # y si no se pueden ver las publicaciones, queda para después
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    mundo.tg.enviados.clear()
    assert srv.revisar_stock() is None and mundo.tg.enviados == []
    mundo.ml.caido = None
    mundo.avanzar(11)
    srv.revisar_stock()
    assert mundo.tg.textos[0].startswith("⚠️ plisado: ninguna de tus publicaciones")


def test_cada_venta_descuenta_sus_piezas_una_sola_vez(mundo, caplog):
    srv = preparar(mundo, polipropileno=40, carbon=20)
    venta(mundo, 1, 501, "kit", cantidad=2)
    venta(mundo, 2, 502, "duo")
    venta(mundo, 3, 503, "sal")                          # no usa ninguna pieza que se lleve
    with caplog.at_level(logging.INFO):
        srv.ciclo()
    assert (hay(mundo), hay(mundo, "carbon")) == (33, 19)
    envios = mundo.estado.d["envios"]
    assert envios["501"]["piezas"] == {"polipropileno": 6}
    assert envios["502"]["piezas"] == {"polipropileno": 1, "carbon": 1} and "piezas" not in envios["503"]
    assert avisos(mundo) == []                           # todavía hay de sobra: solo los avisos de las ventas
    assert "Venta del envío 501: descontadas 6 pieza(s) de 1 tipo(s)." in caplog.text
    srv.ciclo()
    mundo.avanzar(5)
    srv.ciclo()
    assert (hay(mundo), hay(mundo, "carbon")) == (33, 19)


def test_un_carrito_descuenta_las_piezas_de_todas_sus_ordenes(mundo):
    srv = preparar(mundo, polipropileno=40, carbon=20)
    venta(mundo, 1, 501, "kit6")
    venta(mundo, 2, 501, "carbon", cantidad=3)
    srv.ciclo()
    assert (hay(mundo), hay(mundo, "carbon")) == (34, 17)
    assert mundo.estado.d["envios"]["501"]["piezas"] == {"polipropileno": 6, "carbon": 3}


def test_las_ventas_de_antes_no_se_descuentan(mundo):
    venta(mundo, 1, 501, "kit")                          # ya estaba cuando se instaló
    srv = preparar(mundo, polipropileno=40)
    srv.ciclo()
    assert hay(mundo) == 40


def test_si_el_aviso_no_sale_no_descuenta_hasta_que_salga(mundo):
    srv = preparar(mundo, polipropileno=40)
    venta(mundo, 1, 501, "kit")
    mundo.tg.caido = True
    srv.ciclo()
    assert hay(mundo) == 40
    mundo.tg.caido = False
    srv.ciclo()
    srv.ciclo()
    assert hay(mundo) == 37


def test_avisa_cuando_una_pieza_queda_baja_y_cuando_se_acaba(mundo):
    srv = preparar(mundo, polipropileno=14)
    pasos = [("pp", 1, 13, None), ("kit", 1, 10, "📦 Quedan 10 de polipropileno en físico."), ("pp", 1, 9, None),
             ("kit", 2, 3, None), ("pp", 2, 1, None), ("pp", 1, 0, "📦 Ya no queda polipropileno en físico."),
             ("pp", 1, -1, None)]
    for i, (que, cantidad, queda, aviso) in enumerate(pasos, 1):
        mundo.tg.enviados.clear()
        venta(mundo, i, 500 + i, que, cantidad=cantidad)
        srv.ciclo()
        assert hay(mundo) == queda
        assert avisos(mundo) == ([f"{aviso}\n{VER}"] if aviso else []), i
    assert all(not sonido for t, sonido, _, _ in mundo.tg.enviados if not t.startswith("🛒"))
    escribir(mundo, srv, "/piezas polipropileno +50")    # llegó mercancía: vuelve a avisar cuando baje otra vez
    assert mundo.tg.textos[-1] == "polipropileno: -1 → 49 en físico. Te aviso cuando queden 10 o menos."
    mundo.tg.enviados.clear()
    venta(mundo, 20, 520, "kit6", cantidad=7)
    srv.ciclo()
    assert avisos(mundo) == [f"📦 Quedan 7 de polipropileno en físico.\n{VER}"]


def test_cada_pieza_con_su_minimo_y_sin_aviso(mundo):
    srv = preparar(mundo, polipropileno=14, carbon=14)
    escribir(mundo, srv, "/piezas polipropileno min 13")
    escribir(mundo, srv, "/piezas carbon min 0")
    mundo.tg.enviados.clear()
    venta(mundo, 1, 501, "duo")
    venta(mundo, 2, 502, "carbon", cantidad=13)
    srv.ciclo()
    assert (hay(mundo), hay(mundo, "carbon")) == (13, 0)
    assert avisos(mundo) == [f"📦 Quedan 13 de polipropileno en físico.\n{VER}"]
    escribir(mundo, srv, "/piezas")
    assert mundo.tg.textos[-1].split("\n")[:4] == [
        "Piezas en físico:", "• carbon: 0 (tus publicaciones ofrecen 0) · sin aviso",
        "• polipropileno: 13 (tus publicaciones ofrecen 0) · aviso con 13 o menos",
        "Te aviso cuando de una queden 10 o menos."]
    mundo.cfg.pieza_minima = 0                           # el aviso general apagado no apaga el de esa pieza
    escribir(mundo, srv, "/piezas plisado 3")
    assert mundo.tg.textos[-1].split("\n")[0] == "plisado: 3 en físico."
    escribir(mundo, srv, "/piezas")
    assert mundo.tg.textos[-1].split("\n")[:5] == [
        "Piezas en físico:", "• carbon: 0 (tus publicaciones ofrecen 0)", "• plisado: 3 (tus publicaciones ofrecen 0)",
        "• polipropileno: 13 (tus publicaciones ofrecen 0) · aviso con 13 o menos", ""]


def test_venta_cancelada_regresa_sus_piezas_si_no_habia_salido(mundo):
    srv = preparar(mundo, polipropileno=12)
    publicar(mundo, kit=5)
    venta(mundo, 1, 501, "kit")
    srv.ciclo()
    srv.revisar_stock()
    assert hay(mundo) == 9 and mundo.estado.d["piezas"]["polipropileno"]["nivel"] == "baja"
    mundo.ml.ordenes[0]["status"] = "cancelled"
    mundo.ml.envios[501] = envio(status="cancelled", substatus=None)
    mundo.tg.enviados.clear()
    srv.ciclo()
    (texto, _, _, _), = mundo.tg.enviados
    assert texto.startswith("❌ Se canceló una venta de Mercado Libre\n")
    assert texto.endswith("No la mandes ni imprimas su etiqueta.\n\n"
                          "Regresé sus piezas a lo que tienes en físico: 3 polipropileno.")
    assert hay(mundo) == 12 and mundo.estado.d["piezas"]["polipropileno"]["nivel"] == "ok"
    assert "piezas" not in mundo.estado.d["envios"]["501"]
    srv.ciclo()
    assert hay(mundo) == 12                              # una sola vez


def test_cancelada_cuando_el_paquete_ya_habia_salido_no_regresa_nada(mundo):
    srv = preparar(mundo, polipropileno=40)
    venta(mundo, 1, 501, "kit")
    venta(mundo, 2, 502, "kit6")
    srv.ciclo()
    for o in mundo.ml.ordenes:
        o["status"] = "cancelled"
    mundo.ml.envios[501] = envio(status="shipped", substatus=None)
    del mundo.ml.envios[502]                             # Mercado Libre no da ese envío ahora
    mundo.tg.enviados.clear()
    srv.ciclo()
    salio, = [t for t in mundo.tg.textos if "3 polipropileno" in t]
    assert salio.endswith("El paquete ya había salido, así que no regresé sus piezas (3 polipropileno). Cuando "
                          "vuelva, súmalas con /piezas.")
    no_supe, = [t for t in mundo.tg.textos if "6 polipropileno" in t]
    assert no_supe.endswith("No supe si el paquete ya había salido, así que no regresé sus piezas (6 polipropileno). "
                            "Si no salió, súmalas con /piezas.")
    assert hay(mundo) == 31


def test_comando_piezas_dice_que_usa_cada_publicacion(mundo):
    srv = preparar(mundo, polipropileno=40, carbón=4)
    publicar(mundo, pp=20, kit=7, kit6=3, carbon=6, duo=6, sal=16)
    mundo.ml.items["MLM1009"] = publicacion("MLM1009", "Kit Purikor PP + Carbón Activado Para Portafiltro", 2)
    mundo.ml.items["MLM1010"] = publicacion("MLM1010", "Portafiltro 10 pulgadas", 16,
                                            variantes=[(71, "Blanco", 9), (72, "Azul", 7)])
    escribir(mundo, srv, "/piezas")
    assert mundo.tg.textos[-1].split("\n") == [
        "Piezas en físico:",
        "• carbón: 4 (tus publicaciones ofrecen 14 ⚠️)",
        "• polipropileno: 40 (tus publicaciones ofrecen 65 ⚠️)",
        "Te aviso cuando de una queden 10 o menos.",
        "",
        "Qué usa cada publicación:",
        "1. Filtro Carbón Activado Block Purikor 2.5x10 — 1 carbón · ofrece 6, alcanza para 4 ⚠️",
        "2. Filtro Polipropileno 5 Micras Purikor 2.5x10 — 1 polipropileno · ofrece 20",
        "3. Kit 3 Filtros Polipropileno 5 Micras Purikor — 3 polipropileno · ofrece 7",
        "4. Kit 6 Filtros Polipropileno 5 Micras Purikor — 6 polipropileno · ofrece 3",
        "5. Kit Purikor Filtro Polipropileno + Filtro Carbón Activado — 1 polipropileno + 1 carbón · ofrece 6, "
        "alcanza para 4 ⚠️",
        "6. Kit Purikor PP + Carbón Activado Para Portafiltro — 1 carbón ❓ · ofrece 2",
        "7. Portafiltro 10 pulgadas — no sé qué usa · ofrece 16",
        "8. Sal en grano 25 kg — no sé qué usa · ofrece 16",
        "",
        "❓ No reconocí una parte de su título: revisa que no le falte una pieza.",
        "",
        "Cambiar lo que tienes: /piezas polipropileno 40 (o +50 cuando llegue mercancía, -2 si vendes por fuera).",
        "Corregir una publicación: /receta 3 2 polipropileno + 1 carbon (o /receta 3 nada).",
    ]


def test_con_muchas_publicaciones_la_lista_se_corta(mundo):
    srv = preparar(mundo, polipropileno=40)
    for i in range(45):
        mundo.ml.items[f"MLM30{i:02d}"] = publicacion(f"MLM30{i:02d}", f"Filtro Polipropileno Modelo {i:02d}", 1)
    escribir(mundo, srv, "/piezas")
    lineas = mundo.tg.textos[-1].split("\n")
    assert "40. Filtro Polipropileno Modelo 39 — 1 polipropileno · ofrece 1" in lineas
    assert "… y 5 publicaciones más, que no caben aquí." in lineas and len(mundo.tg.textos[-1]) < 4096
    assert len(mundo.estado.d["meta"]["lista_recetas"]) == 40
    escribir(mundo, srv, "/receta 41 nada")
    assert mundo.tg.textos[-1] == "Ese número no está en la lista de /piezas (va del 1 al 40)."


def test_receta_corregida_a_mano(mundo):
    srv = preparar(mundo, polipropileno=40, carbon=20)
    mundo.ml.items["MLM1009"] = publicacion("MLM1009", "Kit Purikor PP + Carbón Activado", 2)
    publicar(mundo, sal=16)
    escribir(mundo, srv, "/receta 1 1 polipropileno + 1 carbon")
    assert mundo.tg.textos[-1] == "Primero mándame /piezas para ver el número de cada publicación."
    escribir(mundo, srv, "/piezas")
    assert "1. Kit Purikor PP + Carbón Activado — 1 carbon ❓ · ofrece 2" in mundo.tg.textos[-1]
    conversacion = [
        ("/receta", "Así se usa, con el número que tiene la publicación en /piezas:\n" + piezas.EJEMPLOS_RECETA),
        ("/receta 9 1 carbon", "Ese número no está en la lista de /piezas (va del 1 al 2)."),
        ("/receta 1 2 plisado", "No llevo ninguna pieza «plisado». Las que llevo: carbon, polipropileno."),
        ("/receta 1 1 Polipropileno + 1 carbón",
         "Kit Purikor PP + Carbón Activado: ahora usa 1 polipropileno + 1 carbon."),
    ]
    for escrito, respuesta in conversacion:
        escribir(mundo, srv, escrito)
        assert mundo.tg.textos[-1] == respuesta, escrito
    assert Estado(mundo.estado.ruta).d["recetas"] == {"MLM1009": {"polipropileno": 1, "carbon": 1}}
    escribir(mundo, srv, "/piezas")
    assert "1. Kit Purikor PP + Carbón Activado — 1 polipropileno + 1 carbon · ofrece 2" in mundo.tg.textos[-1]
    assert "❓" not in mundo.tg.textos[-1]
    mundo.ml.ordenes = [orden(1, envio=501, titulo="Kit Purikor PP + Carbón Activado", cantidad=2, item="MLM1009")]
    mundo.ml.envios[501] = envio()
    srv.ciclo()
    assert (hay(mundo), hay(mundo, "carbon")) == (38, 18)
    escribir(mundo, srv, "/receta 1 nada")
    assert mundo.tg.textos[-1] == "Kit Purikor PP + Carbón Activado: ya no descuenta piezas."
    mundo.ml.ordenes.insert(0, orden(2, envio=502, titulo="Kit Purikor PP + Carbón Activado", item="MLM1009"))
    mundo.ml.envios[502] = envio()
    srv.ciclo()
    assert (hay(mundo), hay(mundo, "carbon")) == (38, 18)
    escribir(mundo, srv, "/piezas")
    assert "1. Kit Purikor PP + Carbón Activado — no descuenta piezas · ofrece 2" in mundo.tg.textos[-1]
    escribir(mundo, srv, "/receta 1 auto")
    assert mundo.tg.textos[-1] == "Kit Purikor PP + Carbón Activado: otra vez lo que dice su título, 1 carbon."
    escribir(mundo, srv, "/receta 2 auto")
    assert mundo.tg.textos[-1] == "Sal en grano 25 kg: otra vez lo que dice su título, y ahí no veo ninguna pieza."
    assert mundo.estado.d["recetas"] == {}


def test_avisa_cuando_las_publicaciones_ofrecen_mas_de_lo_que_hay(mundo):
    srv = preparar(mundo)
    publicar(mundo, pp=20, kit=7, kit6=3, sal=16)
    escribir(mundo, srv, "/piezas polipropileno 100")
    mundo.tg.enviados.clear()
    assert srv.revisar_stock() is not None and avisos(mundo) == []       # 59 ofrecidas, 100 en físico
    escribir(mundo, srv, "/piezas polipropileno 8")
    mundo.tg.enviados.clear()
    srv.revisar_stock()
    assert avisos(mundo) == ["⚠️ Ofreces más polipropileno del que tienes: 59 en tus publicaciones y 8 en físico.\n"
                             + VER]
    mundo.avanzar(61)
    srv.revisar_stock()
    assert len(avisos(mundo)) == 1                       # una vez, mientras siga igual
    escribir(mundo, srv, "/piezas polipropileno 60")
    srv.revisar_stock()
    publicar(mundo, pp=30)                               # le subiste el stock a una publicación
    mundo.tg.enviados.clear()
    mundo.avanzar(61)
    srv.revisar_stock()
    assert avisos(mundo) == ["⚠️ Ofreces más polipropileno del que tienes: 69 en tus publicaciones y 60 en físico.\n"
                             + VER]


def test_avisa_cuando_ya_no_alcanza_para_una_publicacion(mundo):
    srv = preparar(mundo)
    publicar(mundo, pp=20, kit=7, kit6=3, carbon=6, duo=6)
    escribir(mundo, srv, "/piezas polipropileno 8")
    escribir(mundo, srv, "/piezas carbon 20")
    srv.revisar_stock()
    mundo.tg.enviados.clear()
    venta(mundo, 1, 501, "kit")                          # quedan 5: ya no sale un kit de 6
    publicar(mundo, kit=6)
    srv.ciclo()
    srv.revisar_stock()
    assert avisos(mundo) == [
        "⛔ Ya no alcanza para: Kit 6 Filtros Polipropileno 5 Micras Purikor\nUsa 6 polipropileno y en físico hay 5 "
        "de polipropileno. Mercado Libre la sigue ofreciendo (3): bájale el stock o páusala."]
    mundo.avanzar(61)
    srv.revisar_stock()
    assert len(avisos(mundo)) == 1                       # una vez
    mundo.tg.enviados.clear()
    venta(mundo, 2, 502, "pp", cantidad=5)               # se acabó: ya no alcanza para ninguna
    publicar(mundo, pp=15, kit6=0)                       # y al kit de 6 ya le bajaste el stock
    srv.ciclo()
    srv.revisar_stock()
    acabo, no_alcanza = avisos(mundo)
    assert acabo == f"📦 Ya no queda polipropileno en físico.\n{VER}"
    assert no_alcanza.split("\n\n") == [
        "⛔ Ya no alcanza para: Filtro Polipropileno 5 Micras Purikor 2.5x10\n"
        "Usa 1 polipropileno y en físico hay 0 de polipropileno. Mercado Libre la sigue ofreciendo (15): bájale el "
        "stock o páusala.",
        "⛔ Ya no alcanza para: Kit 3 Filtros Polipropileno 5 Micras Purikor\n"
        "Usa 3 polipropileno y en físico hay 0 de polipropileno. Mercado Libre la sigue ofreciendo (6): bájale el "
        "stock o páusala.",
        "⛔ Ya no alcanza para: Kit Purikor Filtro Polipropileno + Filtro Carbón Activado\n"
        "Usa 1 polipropileno + 1 carbon y en físico hay 0 de polipropileno. Mercado Libre la sigue ofreciendo (6): "
        "bájale el stock o páusala.",
    ]
    assert mundo.estado.d["meta"]["no_alcanza"] == ["MLM1001", "MLM1002", "MLM1008"]
    escribir(mundo, srv, "/piezas polipropileno +100")   # llegó mercancía
    srv.revisar_stock()
    assert mundo.estado.d["meta"]["no_alcanza"] == []
    escribir(mundo, srv, "/piezas polipropileno 2")
    mundo.tg.enviados.clear()
    srv.revisar_stock()
    assert [t.split("\n")[0] for t in avisos(mundo)] == [
        "⛔ Ya no alcanza para: Kit 3 Filtros Polipropileno 5 Micras Purikor"]


def test_las_piezas_se_revisan_aunque_el_aviso_de_stock_este_apagado(mundo):
    mundo.cfg.stock_minimo = 0
    srv = preparar(mundo)
    publicar(mundo, kit=3)
    assert srv.revisar_stock() is None                   # sin piezas ni aviso de stock, ni pregunta
    assert mundo.ml.consultadas == []
    escribir(mundo, srv, "/piezas polipropileno 2")
    mundo.tg.enviados.clear()
    assert srv.revisar_stock() is not None
    assert [t.split("\n")[0] for t in mundo.tg.textos] == [
        "polipropileno: la usa 1 de tus publicaciones, que ofrece 9: más de las 2 que tienes. ⚠️",
        "⛔ Ya no alcanza para: Kit 3 Filtros Polipropileno 5 Micras Purikor"]
    assert mundo.estado.d["stock"] == {}                 # los avisos de stock de las publicaciones siguen apagados


def test_piezas_sin_poder_ver_las_publicaciones(mundo):
    srv = preparar(mundo, polipropileno=40)
    publicar(mundo, kit=3)
    mundo.ml.caido = ErrorMl("no contestó (ConnectionError)")
    escribir(mundo, srv, "/piezas")
    cabeza = ["Piezas en físico:", "• polipropileno: 40", "Te aviso cuando de una queden 10 o menos.", ""]
    assert mundo.tg.textos[-1].split("\n")[:5] == cabeza + ["No pude ver tus publicaciones ahora; intenta en un rato."]
    mundo.ml.caido, mundo.ml.sin_permiso = None, True
    escribir(mundo, srv, "/piezas")
    assert mundo.tg.textos[-1].split("\n")[:5] == cabeza + [PERMISO_STOCK.split("\n")[0]]
    assert PERMISO_STOCK in mundo.tg.textos[-1]
    mundo.ml.autorizado = False
    escribir(mundo, srv, "/piezas")
    assert mundo.tg.textos[-1].split("\n")[:5] == cabeza + [
        "No veo tus publicaciones: todavía falta autorizarme en Mercado Libre (busca la liga que te mandé)."]
    venta(mundo, 1, 501, "kit")                          # sin ver las publicaciones, la cuenta sigue bajando
    mundo.ml.autorizado, mundo.ml.sin_permiso = True, True
    srv.ciclo()
    assert hay(mundo) == 37


def test_en_simulacion_no_descuenta_ni_avisa(mundo):
    real = preparar(mundo, polipropileno=4)
    publicar(mundo, kit6=3)
    sim = mundo.servicio(simular=True)
    sim.ciclo()
    venta(mundo, 1, 501, "kit")
    mundo.tg.enviados.clear()
    sim.ciclo()
    assert sim.revisar_stock(forzar=True) is not None
    assert hay(mundo) == 4 and mundo.tg.enviados == []
    assert mundo.estado.d["meta"]["no_alcanza"] == [] and mundo.estado.d["piezas"]["polipropileno"]["sobra"] is False
    escribir(mundo, sim, "/piezas")                      # los comandos sí contestan
    assert "1. Kit 6 Filtros Polipropileno 5 Micras Purikor — 6 polipropileno · ofrece 3, alcanza para 0 ⚠️" in \
        mundo.tg.textos[-1]
    escribir(mundo, sim, "/piezas carbon 9")             # dar de alta una pieza también contesta
    mundo.tg.enviados.clear()
    sim.revisar_stock()
    assert mundo.tg.textos == ["⚠️ carbon: ninguna de tus publicaciones la nombra en su título, así que ninguna "
                               "venta la descuenta. Ponle el nombre con el que sale en los títulos, o dime qué "
                               "publicación la usa con /receta.\nCon /piezas ves qué usa cada una y lo corriges si "
                               "hace falta."]
    mundo.tg.simular = False                             # y la simulación no gastó los avisos del modo normal
    mundo.tg.enviados.clear()
    real.revisar_stock(forzar=True)
    assert [t.split("\n")[0] for t in avisos(mundo)] == [
        "⛔ Ya no alcanza para: Kit 6 Filtros Polipropileno 5 Micras Purikor"]
    assert "⚠️ Ofreces más polipropileno del que tienes: 18 en tus publicaciones y 4 en físico." in avisos(mundo)[0]


def test_ayuda_y_comandos_del_bot(mundo):
    from ventas.telegram import COMANDOS
    srv = preparar(mundo)
    escribir(mundo, srv, "/ayuda")
    for comando in ("/piezas", "/receta"):
        assert comando in mundo.tg.textos[-1]
    assert {"piezas", "receta"} <= {c["command"] for c in COMANDOS}
    assert all(len(c["description"]) <= 256 for c in COMANDOS)


# ------------------------------------------------------------------ kits de Mercado Libre y stock compartido
KIT_ML = "Kit Purikor: Filtro Polipropileno 5 Micras 2.5x10 + Filtro Carbón Activado 5 Micras 2.5x10"
KIT_CORTO = textos.limpiar(KIT_ML, 70)                   # como sale en los avisos


def renglon(texto, titulo):
    """El renglón de esa publicación en la respuesta de /piezas, sin su número."""
    encontrado, = [x.split(". ", 1)[1] for x in texto.split("\n") if f". {titulo} — " in x]
    return encontrado


def con_kit(m, pp=12, carbon=6, **otras):
    """Las publicaciones sueltas y un kit de Mercado Libre armado con una de polipropileno y una de carbón: su
    stock es el del producto que menos tiene."""
    publicar(m, pp=pp, carbon=carbon, **otras)
    m.ml.items["MLM1008"] = publicacion("MLM1008", KIT_ML, min(pp, carbon), kit=[("MLMU1001", 1), ("MLMU1007", 1)])


def test_componentes_de_un_kit():
    from ventas.servicio import _componentes
    assert _componentes(publicacion("MLM1001", PP, 12)) is None
    assert _componentes(publicacion("MLM1008", KIT_ML, 6, kit=[("MLMU1001", 1), ("MLMU1007", 2)])) == [
        ("MLMU1001", 1), ("MLMU1007", 2)]
    assert _componentes(publicacion("MLM1008", KIT_ML, 6, kit=[])) == []          # marcado como kit, sin su lista
    assert _componentes({"tags": ["bundle"], "bundle": {"type": "addon", "components": []}}) is None
    assert _componentes({"bundle": {"type": "kit", "components": [{"user_product_id": "MLMU1", "quantity": "x"},
                                                                  {"quantity": 2}, "roto"]}}) == [("MLMU1", 1)]


def test_un_kit_de_mercado_libre_no_suma_otra_vez_a_lo_que_ofreces(mundo):
    con_kit(mundo, pp=12, carbon=6, kit=4, kit6=2)
    srv = preparar(mundo)
    escribir(mundo, srv, "/piezas polipropileno 42")
    mundo.tg.enviados.clear()
    srv.revisar_stock()
    assert mundo.tg.textos == ["polipropileno: la usan 4 de tus publicaciones, que ofrecen 36.\n"
                               "Con /piezas ves qué usa cada una y lo corriges si hace falta."]
    escribir(mundo, srv, "/piezas carbon 34")
    escribir(mundo, srv, "/piezas")
    lineas = mundo.tg.textos[-1].split("\n")
    assert lineas[:3] == ["Piezas en físico:", "• carbon: 34 (tus publicaciones ofrecen 6)",
                          "• polipropileno: 42 (tus publicaciones ofrecen 36)"]
    assert renglon(mundo.tg.textos[-1], KIT_CORTO) == f"{KIT_CORTO} — 1 polipropileno + 1 carbon · ofrece 6 🧩"
    assert "🧩 Kit de Mercado Libre: su stock sale del de sus productos, así que no se suma otra vez a lo que " \
        "ofreces." in lineas
    assert len([x for x in lineas if x.endswith("🧩")]) == 1
    assert not [t for t in avisos(mundo) if t.startswith("⚠️ Ofreces")]


def test_lo_que_usa_un_kit_sale_de_sus_productos(mundo):
    publicar(mundo, pp=12, carbon=6, kit=4)
    mundo.ml.items["MLM1020"] = publicacion("MLM1020", "Kit Ahorro Purikor Para Purificador", 2,
                                            kit=[("MLMU1002", 2), ("MLMU1007", 1)])
    srv = preparar(mundo, polipropileno=42, carbon=34)
    escribir(mundo, srv, "/piezas")
    lineas = mundo.tg.textos[-1].split("\n")
    assert renglon(mundo.tg.textos[-1], "Kit Ahorro Purikor Para Purificador") == \
        "Kit Ahorro Purikor Para Purificador — 6 polipropileno + 1 carbon · ofrece 2 🧩"
    assert lineas[1:3] == ["• carbon: 34 (tus publicaciones ofrecen 6)",
                           "• polipropileno: 42 (tus publicaciones ofrecen 24)"]
    numero = next(i for i, d in enumerate(mundo.estado.d["meta"]["lista_recetas"], 1) if d[0] == "MLM1020")
    escribir(mundo, srv, f"/receta {numero} 1 carbon")   # corregida a mano, manda lo que tú digas
    escribir(mundo, srv, "/piezas")
    assert renglon(mundo.tg.textos[-1], "Kit Ahorro Purikor Para Purificador") == \
        "Kit Ahorro Purikor Para Purificador — 1 carbon · ofrece 2 🧩"


def test_kit_con_un_producto_sin_publicacion_o_sin_su_lista(mundo):
    con_kit(mundo, pp=12, carbon=6)
    mundo.ml.items["MLM1001"] = publicacion("MLM1001", PP, 12, status="paused")      # la pausaste tú
    srv = preparar(mundo, polipropileno=42, carbon=34)
    escribir(mundo, srv, "/piezas")
    lineas = mundo.tg.textos[-1].split("\n")
    # el polipropileno ya solo se ofrece por el kit, así que ahí sí cuenta; el carbón lo ofrece su publicación
    assert lineas[1:3] == ["• carbon: 34 (tus publicaciones ofrecen 6)",
                           "• polipropileno: 42 (tus publicaciones ofrecen 6)"]
    mundo.ml.items["MLM1001"] = publicacion("MLM1001", PP, 12)
    mundo.ml.items["MLM1008"] = publicacion("MLM1008", KIT_ML, 6, kit=[])            # kit sin su lista de productos
    escribir(mundo, srv, "/piezas")
    lineas = mundo.tg.textos[-1].split("\n")
    assert lineas[1:3] == ["• carbon: 34 (tus publicaciones ofrecen 6)",
                           "• polipropileno: 42 (tus publicaciones ofrecen 12)"]
    assert renglon(mundo.tg.textos[-1], KIT_CORTO) == f"{KIT_CORTO} — 1 polipropileno + 1 carbon · ofrece 6 🧩"


def test_dos_publicaciones_del_mismo_producto_ofrecen_las_mismas_piezas(mundo):
    publicar(mundo, pp=12, kit=4)
    mundo.ml.items["MLM1011"] = publicacion("MLM1011", PP, 12, producto="MLMU1001")  # otra condición de venta
    srv = preparar(mundo, polipropileno=42)
    escribir(mundo, srv, "/piezas")
    lineas = mundo.tg.textos[-1].split("\n")
    assert lineas[1] == "• polipropileno: 42 (tus publicaciones ofrecen 24)"
    assert len([x for x in lineas if x.endswith("— 1 polipropileno · ofrece 12")]) == 2


def test_la_venta_de_un_kit_llega_como_sus_productos_y_descuenta_cada_uno(mundo):
    con_kit(mundo, pp=12, carbon=6)
    srv = preparar(mundo, polipropileno=42, carbon=34)
    mundo.ml.ordenes = [orden(1, envio=501, titulo=PP, item="MLM1001", kit="MLM1008", total=70.0, sku="PP-1"),
                        orden(2, envio=501, titulo=CARBON, item="MLM1007", kit="MLM1008", total=78.0, sku="CB-1")]
    mundo.ml.envios[501] = envio()
    srv.ciclo()
    venta_nueva, = [t for t in mundo.tg.textos if t.startswith("🛒")]
    assert venta_nueva.split("\n")[:5] == [
        "🛒 Venta nueva en Mercado Libre",
        f"• {PP} × 1 (SKU PP-1)",
        f"• {CARBON} × 1 (SKU CB-1)",
        f"🧩 Van juntos, es el kit: {KIT_CORTO}",
        "Comprador: Ana Ruiz"]
    assert "Total: $148.00" in venta_nueva and "Ventas #1, #2" in venta_nueva
    assert (hay(mundo), hay(mundo, "carbon")) == (41, 33)
    assert mundo.estado.d["envios"]["501"]["piezas"] == {"polipropileno": 1, "carbon": 1}


def test_venta_de_un_kit_que_todavia_no_se_ha_visto_entre_las_publicaciones(mundo):
    mundo.cfg.stock_minimo = 0
    srv = preparar(mundo)
    mundo.ml.ordenes = [orden(1, envio=501, titulo=PP, item="MLM1001", kit="MLM1008"),
                        orden(2, envio=501, titulo=CARBON, item="MLM1007", kit="MLM1008")]
    mundo.ml.envios[501] = envio()
    srv.ciclo()
    assert "🧩 Van juntos: se vendieron como kit." in mundo.tg.textos[-1].split("\n")
