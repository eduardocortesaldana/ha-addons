# Cambios

## 0.4.1

- **Ya no dice «✅ Impreso» si la impresora se quedó trabada.** Cuando la impresora tiene un error que no es de papel, tapa o tinta (la Brother dice `other-error`: algo en su pantalla), el add-on avisa «⏳ … está esperando: la impresora tiene un error (revisa su pantalla)». Y si CUPS da el trabajo por terminado mientras la impresora sigue con el error, o el trabajo termina con razones de error, la tarjeta dice «⚠️ No sé si salió …» en lugar de «✅ Impreso». Lo de Nextcloud pasa a `No impresos` para volver a mandarlo fácil, y un archivo `directo` avisa `fallo`. (El 29 dic la Brother llevaba horas trabada, CUPS se rindió a los 10 min y la tarjeta dijo «✅ Impreso» sin que saliera nada.)

## 0.4.0

- **Sin tarjeta con `directo`:** un archivo de Nextcloud con `directo` entre los corchetes se imprime en cuanto aparece, sin tarjeta y sin mensajes. Cómo va (imprimiendo, esperando, impreso, falló…) sale como evento `impresion_aviso` de Home Assistant, sin el nombre del archivo. Lo usa Ventas Mercado Libre 0.2.0 cuando aprietas «🖨️ Imprimir» en su chat.
- Un archivo de Nextcloud que no se puede preparar cuando no hay chat de Telegram ya no se reintenta para siempre: pasa a `No impresos`.

## 0.3.0

- **Orientación en la tarjeta:** un botón cambia entre automática (como hasta ahora: lo acostado se gira para llenar la hoja), vertical (todo derecho, como se ve) y horizontal (todo acostado, girado a la izquierda). También se puede escribir `horizontal` o `vertical` en el comentario.
- En horizontal, la doble cara voltea por el lado corto de la hoja, que es como se pasan las páginas de un documento acostado.
- Ya no queda en el registro un aviso cuando Telegram no acepta dibujar la tarjeta igual que ya estaba (por ejemplo, al apretar «Páginas» dos veces).

## 0.2.1

- Arreglo: los botones de la tarjeta no la cambiaban. Home Assistant contesta el número del mensaje enviado dentro de `{"chats": [...]}` y el add-on lo buscaba en otro lado, así que no sabía qué mensaje editar. Las tarjetas que llegaron con la 0.2.0 no se pueden editar: manda el archivo otra vez.

## 0.2.0

- **Tarjeta con botones:** cada archivo que llega (por Telegram o a la carpeta de Nextcloud) recibe una tarjeta que dice cómo va a salir y deja cambiar color, caras, copias, papel, páginas y calidad. Nada se imprime hasta apretar «Imprimir». Las páginas se escriben después de apretar «Páginas».
- El comentario del archivo (o los corchetes del nombre) solo deja las opciones ya marcadas en la tarjeta.
- Los mensajes van sin sonido (pensado para el chat privado con el bot, donde llegan las alertas fuertes).
- Las preguntas que dejó la 0.1.0 se pueden seguir contestando.

## 0.1.0

- Primera versión. Imprime en la impresora de la casa lo que llega a un chat o tema de Telegram (a través de Home Assistant) o a la carpeta «Imprimir» de Nextcloud: PDF, JPG y PNG.
- Entiende en el comentario del archivo (o entre corchetes en el nombre, en Nextcloud) «bn», «doble cara», «2 copias», «págs 1-3», «papel oficio» y «calidad alta».
- Pregunta antes de imprimir más de 20 páginas, avisa si la impresora se atora (sin papel, tapa abierta, apagada) y cancela lo que no sale en 30 minutos.
- En blanco y negro, el add-on pasa el PDF a gris antes de mandarlo, para que a la impresora le llegue gris de verdad. Las fotos van como una hoja PDF ajustada a la página.
- Empieza en modo simulación: contesta qué imprimiría, sin imprimir.
