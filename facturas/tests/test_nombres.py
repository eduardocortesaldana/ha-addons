from muestras import RFC_GAS, UUID3, cfdi

from facturas import cfdi as C
from facturas import nombres


def test_nombre_corto_quita_razon_social():
    assert nombres.nombre_corto("GAS MEXICO, S.A. DE C.V.") == "Gas Mexico"
    assert nombres.nombre_corto("NUEVA WAL MART DE MEXICO S DE RL DE CV") == "Nueva Wal Mart de Mexico"
    assert nombres.nombre_corto("Ferretería Ñandú SAPI de CV") == "Ferretería Ñandú"
    assert nombres.nombre_corto("", RFC_GAS) == RFC_GAS


def test_nombre_corto_no_deja_rutas_ligas_ni_formulas():
    for malo in ("../../etc/passwd", "http://malo.example/x", '=HYPERLINK("x")', "a\\b:c*d?e|f<g>h\"i"):
        n = nombres.nombre_corto(malo)
        assert not set(n) & set('/\\:*?"<>|.=()'), (malo, n)


def test_desarmar():
    assert nombres.desarmar("alguien@sitio.com") == "alguien@sitio[.]com"
    assert "://" not in nombres.desarmar("http://malo.example/x") and "/" not in nombres.desarmar("a/b")


def test_base_archivo():
    f = C.leer(cfdi())
    assert nombres.base_archivo(f, "recibida") == "2026-11-15 Gas Mexico 1160.00 (6f1b2c3d)"
    assert nombres.base_archivo(f, "emitida").startswith("2026-11-15 Empresa Ejemplo 1160.00")
    p = C.leer(cfdi(uuid=UUID3, tipo="P", subtotal="0", total="0", iva=None, moneda="XXX", metodo=None, forma=None,
                    uso="CP01", pagos=[(UUID3, "500.00")]))
    assert nombres.base_archivo(p, "recibida") == "2026-11-15 Gas Mexico Pago 500.00 (8b3c4d5e)"
    usd = C.leer(cfdi(moneda="USD"))
    assert nombres.base_archivo(usd, "recibida").endswith("1160.00 USD (6f1b2c3d)")
