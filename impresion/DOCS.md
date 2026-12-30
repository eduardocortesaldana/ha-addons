# Impresión

Imprime en la impresora de la casa (la Brother MFC-T910DW) lo que le mandas por Telegram o lo que dejas en la carpeta «Imprimir» de Nextcloud, desde donde estés. Por Telegram funciona con datos y sin VPN; por Nextcloud, con la VPN prendida (o en casa).

El add-on no expone nada: no abre puertos ni tiene página. Recibe por Home Assistant (la integración de Telegram) y por Nextcloud, convierte cada archivo con un CUPS que lleva adentro y se lo manda a la impresora por la red de la casa.

## Cómo se usa

### Por Telegram

Comparte el PDF o la foto a tu chat con el bot (o al chat que pongas en `telegram_chats`). El bot te contesta con una **tarjeta** que dice cómo va a salir y trae botones para cambiarlo:

```
📄 «Contrato» · PDF de 3 páginas
Va a salir: 3 págs · color · una cara · papel carta
[🎨 Color ✓]  [⚫ Blanco y negro]
[📄 Una cara ✓]  [📑 Doble cara]
[➖]  [1 copia]  [➕]
[Carta ✓]  [Oficio]  [A4]
[🔄 Orientación: automática]
[🔢 Páginas: todas]  [✨ Calidad alta]
[🖨️ Imprimir]  [✖️ Cancelar]
```

- Cada botón cambia la tarjeta al momento. **Nada se imprime hasta que aprietas «Imprimir».**
- **Páginas:** aprieta el botón y escríbele las que quieres, por ejemplo `1-3,5` o `2 a 4` (o `todas`).
- **Papel oficio o A4:** la tarjeta te recuerda ponerlo en la bandeja.
- **Orientación:** cada toque cambia entre automática, vertical y horizontal.
  - **Automática** (como viene): cada página o foto acostada se gira para llenar la hoja.
  - **Vertical:** todo sale derecho, como se ve en la pantalla; una página acostada sale completa pero más chica, a lo ancho de la hoja.
  - **Horizontal:** todo sale acostado, girado un cuarto de vuelta (lo de arriba queda en la orilla izquierda de la hoja); una página parada sale más chica.
  - En horizontal, **a doble cara la vuelta es por el lado corto**, para que las hojas se pasen como un libro acostado (el botón lo dice: «📑 Doble cara (lado corto)»).
- Las fotos traen menos botones: salen completas en una hoja.
- La tarjeta avisa cuántas hojas va a usar y, si son más de 20 páginas, te lo marca para que lo revises.
- Si no aprietas nada en 24 horas, la tarjeta caduca y no se imprime.

Al apretar «Imprimir», la tarjeta cambia a **«🖨️ Imprimiendo…»** con un botón **Cancelar** y, cuando sale, a **«✅ Impreso»**. Si la impresora se atora (sin papel, tapa abierta, papel atorado, apagada, o con un error en su pantalla) te avisa y, si en 30 minutos no sale, lo cancela y te lo dice. Los mensajes van sin sonido.

**Atajo:** si en el comentario del archivo escribes lo que quieres, la tarjeta llega con eso ya marcado. Entiende `bn` (o `blanco y negro`), `color`, `doble cara` (y `borde corto`), `una cara`, `2 copias` (o `x2`), `págs 1-3,5`, `papel oficio`, `en A4`, `horizontal`, `vertical` y `calidad alta`. El comentario vale solo para el archivo que lo lleva.

### Por Nextcloud

Sube el archivo a la carpeta **«Imprimir»**. En unos 20 segundos te llega su tarjeta por Telegram (al primer chat de `telegram_chats`) y el archivo pasa a `Imprimir/En espera` mientras decides. Las opciones también pueden ir entre corchetes en el nombre: `Contrato [bn 2 copias].pdf`.

- `Imprimir/Impresos`: lo que se mandó a imprimir, con la fecha al principio del nombre.
- `Imprimir/No impresos`: lo que no se pudo imprimir o decidiste no imprimir.
- `Imprimir/En espera`: lo que espera que aprietes «Imprimir» en su tarjeta.

Lo de `Impresos` y `No impresos` no se borra solo: bórralo cuando quieras. Sin ningún chat de Telegram configurado, lo de la carpeta se imprime directo, con lo de siempre y lo de los corchetes.

#### Sin tarjeta: `directo`

Con la palabra `directo` entre los corchetes (`Etiqueta [horizontal doble cara directo].pdf`), el archivo no lleva tarjeta: se imprime en cuanto aparece, con lo de los corchetes. Es para otro add-on que ya te preguntó, como **Ventas Mercado Libre**, que lo usa cuando aprietas «🖨️ Imprimir» en su chat.

Un archivo `directo` no manda mensajes de Telegram. Cómo va sale como evento `impresion_aviso` de Home Assistant, con un número que identifica el archivo (los primeros 16 caracteres del SHA-256 de su nombre) y sin el nombre: `imprimiendo`, `esperando` (con el problema de la impresora, por ejemplo «no tiene papel»), `impreso`, `fallo`, `cancelado`, `rechazado` (no se pudo abrir, o tiene más páginas que `max_paginas`), `perdido` (se reinició el add-on) y, en `simular`, `simulado`. Ventas Mercado Libre lo escucha para decirte en su chat cómo va la etiqueta.

## Qué imprime

Solo **PDF, JPG y PNG**, de hasta 20 MB (Telegram no deja a los bots bajar archivos más grandes).

- Un Word o un Excel: guárdalo como PDF y mándalo.
- Fotos del iPhone: mándalas como foto, no como archivo; así Telegram las convierte a JPG (el formato HEIC no se imprime).
- Un PDF con contraseña para abrirlo no se puede imprimir: quítasela. Uno que se abre sin contraseña pero está «protegido» sí sale.
- Las fotos salen completas en la hoja, sin recortarse; si vienen acostadas, se giran para aprovecharla (salvo que escojas «vertical»).
- Con orientación vertical u horizontal, el add-on acomoda cada página en la hoja antes de mandarla: lo que en el PDF solo es una anotación (un campo llenado, un sello, una firma) queda dibujado en la página.
- En blanco y negro, el add-on pasa el archivo a gris antes de mandarlo y le pide a la impresora imprimir solo en negro.

## Seguridad

- **Solo te obedece a ti:** atiende únicamente lo que llega al chat o tema de `telegram_chats` y de los usuarios de `telegram_usuarios`; lo demás lo ignora. Los botones igual.
- **Sin puertos ni página:** CUPS vive dentro del add-on y solo escucha en su socket interno; no busca ni anuncia impresoras en la red.
- **Revisa cada archivo por su contenido**, no por su nombre: un «PDF» que por dentro es otra cosa no se imprime. Las imágenes gigantes (más de 100 megapixeles) y los PDF de más de 2,000 páginas se rechazan.
- **Sin IA:** el comentario se lee con reglas fijas.
- **No guarda documentos:** el archivo vive en el add-on solo mientras se manda a la impresora (Home Assistant lo deja un momento en `/media/impresion` y el add-on lo borra en cuanto lo revisa); CUPS borra su copia al terminar. En Telegram el archivo se queda en el chat, como cualquier mensaje.
- **Registro sin datos:** en el registro del add-on no aparecen nombres de archivo ni comentarios, solo números.
- **Nextcloud:** usuario propio con contraseña de aplicación; solo lista, baja y mueve dentro de «Imprimir». Nunca crea esa carpeta (si no la encuentra, avisa una vez al día y espera) y no tiene funciones para borrar.
- Corre como un usuario sin privilegios.

## Antes de instalar

1. **Dónde mandar los archivos.** Recomendado: tu chat privado con el bot (pon tu número de chat en `telegram_chats`): solo tú ves lo que mandas. También sirve un tema de un grupo donde el bot sea administrador (pega la liga del tema); lo que mandes ahí lo ven todos los del grupo.
2. **Tu ID de Telegram** en `telegram_usuarios` (el número de tu chat privado con el bot).
3. **Nextcloud (opcional):** crea el usuario `impresion`. Como tú, crea la carpeta `Imprimir` y compártesela con permiso de editar. Luego, como `impresion`, genera una contraseña de aplicación (Ajustes personales → Seguridad).
4. **La impresora prendida la primera vez** que arranque el add-on: CUPS le pregunta qué sabe hacer (tamaños, color, doble cara) y guarda esa descripción. Después ya puede arrancar aunque esté apagada.

## Opciones

| Opción | Qué es |
|---|---|
| `modo` | `simular` (como viene): contesta «🧪 Simulación: imprimiría…» sin imprimir ni mover archivos. `normal`: imprime. `probar`: manda a Telegram cómo ve la impresora, la cola y Nextcloud, sin imprimir, y regresa sola a `simular`. |
| `impresora` | La dirección IPP de la impresora: `ipp://192.168.0.68/ipp/print`. |
| `telegram_chats` | Dónde se reciben archivos: el número del chat, o `chat/tema` para un tema de un grupo, o la liga del tema (`https://t.me/c/…/…`). Separados por coma. El primero recibe los avisos de Nextcloud. Vacío = sin Telegram. |
| `telegram_usuarios` | IDs de Telegram que pueden imprimir y apretar los botones, separados por coma. Vacío = nadie. |
| `nc_url`, `nc_usuario`, `nc_clave` | Nextcloud, el usuario `impresion` y su contraseña de aplicación. Sin `nc_url`, no usa Nextcloud. |
| `nc_huella_sha256` | Solo con un certificado propio (autofirmado). Con Let's Encrypt, vacía. |
| `nc_carpeta` | La carpeta compartida, como la ve el usuario del add-on (`Imprimir`). |
| `papel`, `color`, `doble_cara` | Lo de siempre: el papel de la bandeja, color o `bn`, y si imprime por los dos lados. Cada archivo lo puede cambiar. |
| `max_paginas` | Arriba de cuántas páginas (contando copias) la tarjeta te lo marca para que lo revises. |
| `max_mb` | Tamaño máximo de un archivo (20 MB como mucho, por Telegram). |
| `espera_max_min` | Si la impresora no saca un trabajo en este tiempo (apagada, sin papel), lo cancela y avisa. |
| `revisar_cada_seg` | Cada cuántos segundos revisa la carpeta de Nextcloud. |
| `zona_horaria` | Para la fecha que se le pone al nombre en `Impresos`. |

## Si algo falla

- **«la impresora no responde y todavía no la conozco»:** la primera vez tiene que estar prendida. Préndela y vuelve a mandar el archivo.
- **«⏳ … está esperando: la impresora no responde»:** está apagada o sin red. Si la prendes antes de 30 minutos, sale sola.
- **«⏳ … está esperando: la impresora tiene un error (revisa su pantalla)»:** la impresora muestra un error que no dice por IPP. Quítalo en la impresora (o apágala y préndela); si se quita antes de 30 minutos, sale sola.
- **«⚠️ No sé si salió …»:** el envío terminó con la impresora todavía en error. Revisa si salió; si no, vuelve a mandarlo (lo de Nextcloud quedó en `No impresos`: regrésalo a la carpeta).
- **No contesta nada en Telegram:** revisa que el chat o tema esté en `telegram_chats` y tu ID en `telegram_usuarios`. Con un archivo mandado a un chat que no está en la lista, el registro dice «Llegó un archivo al chat …, tema …»: esos números son los que van en `telegram_chats`.
- **Lo de Nextcloud no se mueve:** revisa que la carpeta siga compartida con permiso de editar. Si no la encuentra, avisa una vez al día.
