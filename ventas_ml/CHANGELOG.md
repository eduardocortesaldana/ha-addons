# Cambios

## 0.1.0

- Primera versión. Cada 2 minutos revisa tus ventas recientes en Mercado Libre y avisa por Telegram (a través de Home Assistant) cada venta pagada: productos, cantidad, SKU, comprador, total y fecha límite de despacho.
- En cuanto Mercado Libre libera la etiqueta, la deja en PDF en la carpeta «Imprimir» de Nextcloud con `[horizontal doble cara]` en el nombre, para que el add-on Impresión mande su tarjeta ya marcada.
- Un carrito con varios productos es un solo aviso y una sola etiqueta. Avisa si una venta ya avisada se cancela. No manda la etiqueta si ya la imprimiste desde Mercado Libre, si es de Full o si la venta no lleva envío de Mercado Libre.
- Autorización con tu cuenta de Mercado Libre (OAuth con PKCE): te manda la liga por Telegram y basta pegar la dirección de regreso en `ml_autorizacion`. El token se renueva solo.
- Modos `simular` (como viene: no manda nada ni baja etiquetas), `normal` y `probar` (manda a Telegram tus últimas ventas y cómo ve Nextcloud, y regresa sola a `simular`).
- Avisa si Mercado Libre o Nextcloud fallan más de media hora, y cuando se arreglan.
