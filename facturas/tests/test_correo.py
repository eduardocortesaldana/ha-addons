from facturas import correo


def test_carpetas_de_lista():
    respuesta = [
        b'(\\HasNoChildren) "/" "INBOX"',
        b'(\\HasNoChildren \\Sent) "/" "Sent"',
        b'(\\HasChildren) "/" "Bancos"',
        b'(\\HasNoChildren) "/" "Bancos/BBVA/Estados de Cuenta"',
        b'(\\HasNoChildren) "/" "Telefon&AO0-a"',
        b'(\\HasNoChildren \\Trash) "/" "Trash"',
        b'(\\HasNoChildren \\Junk) "/" "Spam"',
        b'(\\HasNoChildren) "/" "Drafts"',
        b'(\\Noselect \\HasChildren) "/" "Archivo"',
        b'(\\HasNoChildren) "/" Facturas',
        (b'(\\HasNoChildren) "/" {18}', b'Proveedores "VDE"'),
        b'(\\HasNoChildren) "/" "Elementos enviados"',
    ]
    nombres = [n for _, n in correo.carpetas_de_lista(respuesta)]
    assert nombres == ["INBOX", "Bancos", "Bancos/BBVA/Estados de Cuenta", "Telefonía", "Facturas",
                       'Proveedores "VDE"']
    crudos = dict((n, c) for c, n in correo.carpetas_de_lista(respuesta))
    assert crudos["Telefonía"] == "Telefon&AO0-a"      # para abrirla se usa el nombre crudo


def test_utf7_imap():
    assert correo.utf7_imap("Telefon&AO0-a") == "Telefonía"
    assert correo.utf7_imap("A&-B") == "A&B"
    assert correo.utf7_imap("Sin cambios") == "Sin cambios"


def test_separador_punto():
    nombres = [n for _, n in correo.carpetas_de_lista([b'(\\HasNoChildren) "." "INBOX.Facturas"'])]
    assert nombres == ["INBOX/Facturas"]
