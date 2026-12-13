# Cambios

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
