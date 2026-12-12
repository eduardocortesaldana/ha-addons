# Cambios

## 0.1.1

- «Chats permitidos» se guarda como lista de textos (números): el formulario de Home Assistant mandaba una lista de enteros como un número suelto y no dejaba guardar («Invalid list for option 'telegram_chat_ids'»). Ahora cada chat es un renglón aparte en el formulario.

## 0.1.0

- La imagen instala `libatomic1`, que pide el node de Playwright 1.66.
- Primera versión: Grupo GAL.
- Recibe por Telegram la foto del ticket, el link del QR o el código escrito.
- Lee QR y códigos de barras; con API key de Anthropic, también el texto impreso (código, total y fecha).
- Revisa RFC y total antes de dar «Enviar» y no factura dos veces el mismo ticket.
- Modo prueba con capturas de cada paso para calibrar.
