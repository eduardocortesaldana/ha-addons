# Cambios

## 0.1.3

- GAL, con el flujo real del portal (FacturacionV40): después de iniciar sesión el ticket aparece en «Datos a facturar». El modo prueba se detiene antes de «Facturar» y dice tu RFC, el TOTAL IMPORTE del portal y a qué correo iría la factura.
- Modo real en GAL: «Facturar» abre «Para finalizar complete el siguiente formulario» y solo se da el «Aceptar» de esa ventana (btnFacturarFinProceso), con «Enviar Facturas» marcado. Si la ventana no sale, no da ningún «Aceptar» y avisa ⚠️.
- No factura si en la lista hay otros tickets (saldrían en la misma factura) o si el TOTAL IMPORTE no es el del ticket. Si el ticket no viene en la lista, escribe el código y da «Calcular».
- El texto de la página ya no incluye las opciones de las listas desplegables: en GAL una dice «06 Factura generada por los traslados previos» y se confundía con un mensaje de éxito.

## 0.1.2

- GAL: inicia sesión solo con el RFC, como el portal real (barra de arriba «ESCRIBE TU RFC» → «ACEPTAR», con «Recordarme»). Antes buscaba una caja de contraseña visible, no la encontraba y se atoraba en la primera pantalla («No llegué a la pantalla con el botón Enviar»).
- La contraseña de la cuenta es opcional.

## 0.1.1

- «Chats permitidos» se guarda como lista de textos (números): el formulario de Home Assistant mandaba una lista de enteros como un número suelto y no dejaba guardar («Invalid list for option 'telegram_chat_ids'»). Ahora cada chat es un renglón aparte en el formulario.

## 0.1.0

- La imagen instala `libatomic1`, que pide el node de Playwright 1.66.
- Primera versión: Grupo GAL.
- Recibe por Telegram la foto del ticket, el link del QR o el código escrito.
- Lee QR y códigos de barras; con API key de Anthropic, también el texto impreso (código, total y fecha).
- Revisa RFC y total antes de dar «Enviar» y no factura dos veces el mismo ticket.
- Modo prueba con capturas de cada paso para calibrar.
