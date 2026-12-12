# Cambios

## 0.1.0

- Primera versión. Imprime en la impresora de la casa lo que llega a un chat o tema de Telegram (a través de Home Assistant) o a la carpeta «Imprimir» de Nextcloud: PDF, JPG y PNG.
- Entiende en el comentario del archivo (o entre corchetes en el nombre, en Nextcloud) «bn», «doble cara», «2 copias», «págs 1-3», «papel oficio» y «calidad alta».
- Pregunta antes de imprimir más de 20 páginas, avisa si la impresora se atora (sin papel, tapa abierta, apagada) y cancela lo que no sale en 30 minutos.
- En blanco y negro, el add-on pasa el PDF a gris antes de mandarlo, para que a la impresora le llegue gris de verdad. Las fotos van como una hoja PDF ajustada a la página.
- Empieza en modo simulación: contesta qué imprimiría, sin imprimir.
