# Impresión

Imprime en la impresora de la casa (la Brother MFC-T910DW) lo que le mandas por Telegram o lo que dejas en la carpeta «Imprimir» de Nextcloud, desde donde estés. Por Telegram funciona con datos y sin VPN; por Nextcloud, con la VPN prendida (o en casa).

El add-on no expone nada: no abre puertos ni tiene página. Recibe por Home Assistant (la integración de Telegram) y por Nextcloud, convierte cada archivo con un CUPS que lleva adentro y se lo manda a la impresora por la red de la casa.

## Cómo se usa

### Por Telegram

Comparte el PDF o la foto al tema «🖨️ Imprimir» del grupo (o al chat que pongas en `telegram_chats`). Si quieres algo distinto a lo de siempre, escríbelo en el comentario del archivo:

| Escribe | Qué hace |
|---|---|
| `bn` o `blanco y negro` | Sin color |
| `color` | A color (si lo de siempre es `bn`) |
| `doble cara` | Por los dos lados, volteando por el lado largo; `borde corto` para voltear por el lado corto |
| `una cara` | Por un solo lado (si lo de siempre es doble cara) |
| `2 copias`, `x2` o `dos copias` | Copias |
| `págs 1-3,5` o `páginas 2 a 4` | Solo esas páginas de un PDF |
| `papel oficio`, `en A4` | Otro papel (tiene que estar puesto en la bandeja) |
| `calidad alta` | Más lento y con más tinta |

Por ejemplo: «bn doble cara 2 copias». Lo que no entiende lo ignora, y la respuesta dice cómo va a quedar, así que puedes cancelar si no es lo que querías.

Te contesta **«🖨️ Imprimiendo…»** con un botón **Cancelar** y, cuando sale, lo cambia a **«✅ Impreso»**. Si se atora (sin papel, tapa abierta, papel atorado, apagada) te avisa con sonido y, si en 30 minutos no sale, lo cancela y te lo dice.

Si el archivo da más de 20 páginas (contando copias), primero pregunta, con botones **Sí** y **No**. Si no contestas en 24 horas, no lo imprime.

El comentario vale solo para el archivo que lo lleva: si mandas varias fotos juntas, las que no lo traen salen con lo de siempre.

### Por Nextcloud

Sube el archivo a la carpeta **«Imprimir»**. Las opciones van entre corchetes en el nombre: `Contrato [bn 2 copias].pdf`. En unos 20 segundos lo imprime y lo mueve:

- `Imprimir/Impresos`: lo que se mandó a imprimir, con la fecha al principio del nombre.
- `Imprimir/No impresos`: lo que no se pudo imprimir o decidiste no imprimir.
- `Imprimir/En espera`: lo que tiene muchas páginas y espera tu respuesta (la pregunta llega por Telegram).

Los avisos de Nextcloud llegan al primer chat de `telegram_chats`, con el nombre del archivo. Lo de `Impresos` y `No impresos` no se borra solo: bórralo cuando quieras.

## Qué imprime

Solo **PDF, JPG y PNG**, de hasta 20 MB (Telegram no deja a los bots bajar archivos más grandes).

- Un Word o un Excel: guárdalo como PDF y mándalo.
- Fotos del iPhone: mándalas como foto, no como archivo; así Telegram las convierte a JPG (el formato HEIC no se imprime).
- Un PDF con contraseña para abrirlo no se puede imprimir: quítasela. Uno que se abre sin contraseña pero está «protegido» sí sale.
- Las fotos salen completas en la hoja, sin recortarse; si vienen acostadas, se giran para aprovecharla.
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

1. **Dónde mandar los archivos.** Recomendado: un tema «🖨️ Imprimir» en el grupo Casa HA (el bot es administrador del grupo, así que ve lo que llega). En Telegram, mantén presionado el tema → **Copiar enlace**, y pega esa liga en `telegram_chats`. Ojo: lo que mandes al tema lo ven todos los del grupo. También sirve tu chat privado con el bot (pon tu número de chat).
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
| `max_paginas` | Arriba de cuántas páginas (contando copias) pregunta antes de imprimir. |
| `max_mb` | Tamaño máximo de un archivo (20 MB como mucho, por Telegram). |
| `espera_max_min` | Si la impresora no saca un trabajo en este tiempo (apagada, sin papel), lo cancela y avisa. |
| `revisar_cada_seg` | Cada cuántos segundos revisa la carpeta de Nextcloud. |
| `zona_horaria` | Para la fecha que se le pone al nombre en `Impresos`. |

## Si algo falla

- **«la impresora no responde y todavía no la conozco»:** la primera vez tiene que estar prendida. Préndela y vuelve a mandar el archivo.
- **«⏳ … está esperando: la impresora no responde»:** está apagada o sin red. Si la prendes antes de 30 minutos, sale sola.
- **No contesta nada en Telegram:** revisa que el chat o tema esté en `telegram_chats` y tu ID en `telegram_usuarios`. Con un archivo mandado a un chat que no está en la lista, el registro dice «Llegó un archivo al chat …, tema …»: esos números son los que van en `telegram_chats`.
- **Lo de Nextcloud no se mueve:** revisa que la carpeta siga compartida con permiso de editar. Si no la encuentra, avisa una vez al día.
