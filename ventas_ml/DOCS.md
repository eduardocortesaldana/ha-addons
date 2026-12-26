# Ventas Mercado Libre

Te avisa cada venta nueva de Mercado Libre por su propio bot de Telegram («Ventas ML»), con un botón **🖨️ Imprimir etiqueta**. Al apretarlo, el add-on baja la etiqueta de Mercado Libre y la deja en la carpeta «Imprimir» de Nextcloud. Ahí el add-on **Impresión** la imprime sin mandarte su tarjeta, y en el mismo mensaje del bot ves cómo va: imprimiendo, impresa o si a la impresora le falta papel.

Además, cada mañana te recuerda qué paquetes tienes que despachar ese día y te avisa cuando a una publicación le queda poco stock. Y si varias publicaciones salen de las mismas piezas (el filtro suelto, el kit de 3 y el kit de 6), lleva la cuenta de las piezas que tienes en físico.

El add-on no expone nada: no abre puertos ni tiene página. Cada 2 minutos le pregunta a Mercado Libre por tus ventas recientes (no usa notificaciones de Mercado Libre, que necesitarían una dirección pública). A Telegram también le pregunta qué apretaste, y escucha a Impresión por Home Assistant.

## Qué te llega

Cuando entra una venta pagada:

```
🛒 Venta nueva en Mercado Libre
• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco × 1 (SKU PRKPP2.5X10X5-3PK)
Comprador: Ana Ruiz
Total: $159.00
Despacha a más tardar: mar 22 dic
Venta #2000000000000001

🏷️ Etiqueta lista para imprimir.
[🖨️ Imprimir etiqueta]
```

Al apretar el botón, el renglón de abajo cambia solo:

- `📨 La mandé a la impresora a las 18:35. En Mercado Libre ya cuenta como impresa.`
- `🖨️ Imprimiendo (2 págs · color · doble cara (vuelta por el lado corto) · horizontal)…`
- `✅ Impresa a las 18:36.` con un botón **🔁 Reimprimir**.
- Si algo sale mal: `⏳ No sale: la impresora no tiene papel.`, `❌ No se imprimió: …` (con **🔁 Volver a intentar**) o `⚠️ Impresión no me ha dicho nada…` si Impresión no contesta en 3 minutos.

Otros casos:

- **Mercado Libre todavía no libera la etiqueta** (por ejemplo, la retiene hasta el día de despacho): el aviso lo dice, con el día en que la libera si Mercado Libre lo sabe. Cuando sale, el botón aparece en el mismo aviso; si ya pasó más de una hora, te llega en un mensaje nuevo (sin sonido) para que lo veas.
- **Si ya la imprimiste desde Mercado Libre**, el mensaje lo dice y queda un botón **🔁 Reimprimir aquí**.
- **Un carrito** (varios productos con un solo envío) es un solo aviso y una sola etiqueta.
- **Si la venta se cancela**, te llega «❌ Se canceló una venta de Mercado Libre» y el botón desaparece del aviso. Si ya la habías mandado a imprimir, te lo dice para que la tires.
- Una venta de **Full** o sin envío de Mercado Libre trae su aviso, pero no botón.
- El aviso de venta nueva (y el de cancelada) suena; lo demás llega sin sonido. Con `sonido` apagado, todo llega sin sonido.

La primera vez que trabaja solo toma nota de las ventas que ya había (sin avisar): avisa de las que lleguen después.

### Lo que ves en Mercado Libre

Mercado Libre no sabe si una etiqueta salió en papel: la cuenta como impresa en cuanto alguien la baja. Por eso el add-on **no la baja hasta que aprietas el botón**: mientras tanto, en Mercado Libre la venta sigue con «Imprimir etiqueta», igual que siempre. Al apretarlo cambia a «Reimprimir», como si la hubieras impreso desde su página.

### La fecha de despacho

«Despacha a más tardar» es el día en que tienes que dejar el paquete en la agencia (o en que pasa la colecta). El envío casi nunca lo trae, así que el add-on se lo pregunta a Mercado Libre en tres lugares, por orden: el envío (`lead_time.estimated_handling_limit`), sus plazos (`/shipments/…/lead_time`) y su plazo máximo de despacho (`/shipments/…/sla`). Si viene sin hora, el aviso pone solo el día.

Si Mercado Libre todavía no lo dice cuando sale el aviso, el add-on le vuelve a preguntar cada 30 minutos y lo pone en el mismo mensaje, sin sonar otra vez. Cuando Mercado Libre retiene una etiqueta (`buffered`) y no dice más, la fecha que trae es el día en que la libera, que es el día de despacho.

### El recordatorio de despacho

Cada mañana, a la hora de `recordatorio_hora` (como viene, las 8:00), te llega lo que sigue en tus manos:

```
📦 Hoy despachas 2 paquetes
• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x… × 1 · Ana Ruiz · falta imprimir su etiqueta
• Filtro Carbon Activado × 2 · José Peña · etiqueta impresa

⚠️ Atrasados: 1
• Sal en grano 25 kg × 1 · Luis Mora · era para el vie 18 dic · etiqueta impresa

Después: 1 para el mié 23 dic.
```

- Solo llega si hay algo para hoy, atrasado o sin fecha. Suena como el aviso de venta.
- Si Mercado Libre no dice para cuándo es un paquete, sale aparte («❓ Sin fecha de despacho»), con su renglón, para que lo revises allá.
- Cuenta todas tus ventas pagadas de los últimos 20 días, también las de antes de instalar el add-on. Lo que ya dejaste en la agencia (o ya recogió la colecta) no aparece.
- «Hoy» es el día límite que da Mercado Libre: tienes todo ese día para despachar y al día siguiente lo marca como demorado.
- Si el add-on arranca más de 6 horas después de la hora, ese día ya no lo manda. Con `recordatorio_hora` vacío, no hay recordatorio.
- `/despachos` te dice lo mismo cuando quieras.

### El aviso de stock

Después de cada venta, y además cada hora, el add-on revisa cuántas piezas le quedan a cada publicación activa:

- `📉 Quedan 5 piezas de: Kit 3 Filtros…` cuando una baja a `stock_minimo` (como viene, 5). Es un solo aviso: no repite con cada pieza que se vende después.
- `⛔ Se agotó: …` cuando llega a cero (Mercado Libre la pausa).
- La primera vez te manda de una vez la lista de las que ya están en ese número o menos.
- Si una publicación tiene variantes, avisa por cada variante. Una publicación que pausaste tú no cuenta.
- Cada publicación lleva su propio stock en Mercado Libre: vender un pack no le descuenta piezas a la publicación suelta.
- `/stock` te manda la lista completa, de la que menos tiene a la que más.

Para esto la app de Mercado Libre necesita un permiso más: **«Publicación y sincronización» en Lectura** (ver «La app en Mercado Libre»). Sin él, el bot te lo dice una vez y todo lo demás sigue funcionando. Con `stock_minimo` en 0, no revisa el stock.

### Las piezas en físico

Mercado Libre lleva el stock de cada publicación por separado, aunque salgan del mismo anaquel: si vendes un kit de 6 filtros, a la publicación del filtro suelto no le descuenta nada. El add-on puede llevar esa cuenta por **pieza** y avisarte cuando tus publicaciones ofrecen más de lo que tienes. **Solo avisa:** no cambia el stock de tus publicaciones.

**Para empezar**, dile al bot cuántas tienes de cada pieza:

```
/piezas polipropileno 40
/piezas carbon 20
/piezas sal 16
```

- El nombre de la pieza es la palabra con la que sale en el título de tus publicaciones (sin importar mayúsculas, acentos ni plurales). De ahí sale qué usa cada publicación, su **receta**: «Kit 3 Filtros Polipropileno» usa 3 de polipropileno; «Filtro Polipropileno + Filtro Carbón Activado» usa 1 de cada una; un título sin «kit 3», «pack de 6» o «3 piezas» usa 1. Las medidas (10 pulgadas, 5 micras, 2.5x10, 20 kg) no cuentan como cantidad.
- Al dar de alta una pieza, el bot te dice cuántas publicaciones la usan. Si dice que ninguna, el nombre no salió en los títulos.
- Di las que tienes **para vender**: sin contar las de ventas que ya te avisó y todavía no despachas.

Con `/piezas` ves la cuenta y qué entendió de cada publicación:

```
Piezas en físico:
• carbon: 20 (tus publicaciones ofrecen 21 ⚠️)
• polipropileno: 40 (tus publicaciones ofrecen 59 ⚠️)
Te aviso cuando de una queden 10 o menos.

Qué usa cada publicación:
1. Filtro Carbón Activado Block 2.5x10 — 1 carbon · ofrece 6
2. Filtro Polipropileno 5 Micras 2.5x10 — 1 polipropileno · ofrece 20
3. Kit 3 Filtros Carbón Activado Block — 3 carbon · ofrece 3
4. Kit 3 Filtros Polipropileno 5 Micras — 3 polipropileno · ofrece 7
5. Kit 6 Filtros Polipropileno 5 Micras — 6 polipropileno · ofrece 3
6. Kit Filtro PP + Carbón Activado — 1 carbon ❓ · ofrece 6
```

- «Tus publicaciones ofrecen» suma lo que le queda a cada publicación por lo que usa (7 kits de 3 son 21 piezas). Con ⚠️, ofrecen más de lo que tienes.
- «alcanza para N ⚠️» sale cuando una publicación ofrece más ventas de las que cubren tus piezas.
- ❓ es que no reconoció una parte del título (arriba, «PP»): revisa que no le falte una pieza. «no sé qué usa» es que el título no nombra ninguna de tus piezas.
- Para corregir una, usa su número de la lista: `/receta 6 1 polipropileno + 1 carbon`. Con `/receta 6 nada` esa publicación no descuenta piezas, y con `/receta 6 auto` vuelve a lo que diga su título.
- 🧩 es un **kit de Mercado Libre** (los que armas con «Vender en kit» a partir de otras publicaciones). No tiene stock propio: Mercado Libre lo calcula del de sus productos, así que sus piezas no se suman otra vez a lo que ofreces, y lo que usa sale de las publicaciones de esos productos. Cuando se vende, Mercado Libre manda la venta como sus productos sueltos; el aviso dice de qué kit son y cada uno descuenta sus piezas.
- Dos publicaciones del mismo producto (dos condiciones de venta) comparten stock en Mercado Libre: sus piezas se cuentan una sola vez.

**Lo que hace solo:**

- Con cada venta nueva descuenta sus piezas. Si la venta se cancela y el paquete no había salido, las regresa (el aviso de la cancelación lo dice). Si ya había salido, no: súmalas tú cuando vuelva.
- `📦 Quedan 10 de polipropileno en físico.` cuando una pieza baja a `pieza_minima` (como viene, 10), y `📦 Ya no queda…` cuando se acaba.
- `⛔ Ya no alcanza para: Kit 6 Filtros…` cuando una publicación sigue a la venta en Mercado Libre y ya no tienes piezas para surtir ni una: bájale el stock o páusala.
- `⚠️ Ofreces más polipropileno del que tienes: 59 en tus publicaciones y 40 en físico.` cuando pasa (por ejemplo, si le subes el stock a una publicación).
- Cada aviso llega una vez, hasta que se arregla y vuelve a pasar. Llegan sin sonido.

**Para mantener la cuenta:**

- `/piezas polipropileno +50` cuando llega mercancía; `/piezas polipropileno -2` si vendes por fuera de Mercado Libre, regalas una o sale defectuosa.
- `/piezas polipropileno 38` para poner el número que contaste.
- `/piezas polipropileno min 15` para que esa pieza avise con otro número (`min 0`: sin aviso para esa pieza).
- `/piezas polipropileno borrar` para dejar de llevarla.

No descuenta las ventas de antes de dar de alta la pieza, ni las devoluciones (súmalas a mano). En `simular` no descuenta ni avisa. Para ver tus publicaciones usa el mismo permiso que el aviso de stock; sin él, la cuenta sigue bajando con cada venta, pero no puede compararla con lo que ofreces.

### Comandos del bot

- `/ultimas`: tus últimas 5 ventas, cómo va cada etiqueta y su fecha de despacho.
- `/despachos`: los paquetes que tienes por despachar.
- `/stock`: cuántas piezas le quedan a cada publicación.
- `/piezas`: las piezas que tienes en físico y qué usa cada publicación. Con algo después cambia la cuenta: `/piezas polipropileno 40`, `+50`, `-2`, `min 15`, `borrar`.
- `/receta`: corrige qué piezas usa una publicación, con su número de `/piezas`.
- `/autorizar`: una liga para autorizar otra vez la app en Mercado Libre (por ejemplo, después de cambiarle permisos). Mientras no la uses, el add-on sigue con la autorización de ahora.
- `/ayuda`: qué hace el bot.

El bot solo atiende tu chat (el de `telegram_chat`); lo demás lo ignora.

## Antes de instalar

### 1. La app en Mercado Libre

Mercado Libre pide una «aplicación» para dejar que un programa lea tus ventas. Se crea una vez en el portal de desarrolladores (developers.mercadolibre.com.mx), **con la cuenta de la tienda**: la primera vez te pide **vincular** esa cuenta y luego aparece el formulario para crear la aplicación. Tiene que ser una app de Mercado Libre, no de Mercado Pago (desde el 30 de agosto de 2026 van separadas).

1. **Información básica:** nombre y nombre corto (el corto solo con letras, números y guiones), una descripción, propósito «Negocios», de 1 a 10 usuarios, uso previsto «Gestionar ventas», qué hará la app, una página pública que la presente (este repositorio sirve) y un logo PNG.
2. **Redirect URI:** una dirección `https://` tuya, por ejemplo `https://tu-dominio.com/ml`. No tiene que existir: solo sirve para que, al autorizar, el código aparezca en la barra del navegador. Pon la misma en `ml_redirect_uri`.
3. **Flujos OAuth:** Authorization Code y **Refresh Token** (sin Refresh Token, la autorización dura solo 6 horas). Client Credentials no hace falta.
4. **Requiere PKCE:** actívalo y deja `ml_pkce` encendido.
5. **Negocios:** Mercado Libre.
6. **Permisos:** «Venta y envíos de un producto» en **Lectura** y, para los avisos de stock y las piezas en físico, «Publicación y sincronización» en **Lectura**; lo demás, «Sin acceso» («Usuarios» viene fijo). Si agregas el de publicaciones después, entra a «Editar» en tu app, cámbialo y guarda; si el bot sigue sin ver tu stock, mándale `/autorizar`.
7. **Tópicos y notificaciones:** ninguno, y la dirección de notificaciones vacía. El add-on no los usa.
8. Acepta los términos y da **Solicitar validación**. Mercado Libre revisa la app: si la aprueba, aparece habilitada en el portal con su **App ID** (va en `ml_app_id`) y su **clave secreta** (va en `ml_clave_secreta`); si la rechaza, avisa por correo.

### 2. El bot de Telegram

El add-on tiene su propio bot, aparte del de Home Assistant, así que las ventas llegan a un chat solo para ellas:

1. En Telegram, abre **@BotFather** y mándale `/newbot`.
2. Nombre: `Ventas ML`. Usuario: uno que termine en `bot`, por ejemplo `tutienda_ventas_ml_bot`.
3. BotFather te contesta con el **token** del bot: va en `telegram_token`. No se lo pases a nadie: con él se puede usar el bot.
4. Abre el chat con tu bot y aprieta **Iniciar** (si no, el bot no te puede escribir).
5. En `telegram_chat` va tu número de usuario de Telegram. Si no lo sabes, déjalo vacío, arranca el add-on y escríbele `/start` al bot: te contesta el número.

Ese token úsalo solo en este add-on: si otro programa lee los mensajes del mismo bot, se pelean por ellos (el registro lo dice).

### 3. Nextcloud

Como con Impresión, un usuario solo para este add-on:

1. Crea el usuario `ventas` (o el nombre que quieras).
2. Como tú, comparte con él la carpeta **«Imprimir»** (la misma que revisa Impresión) con permiso de editar.
3. Como `ventas`, genera una contraseña de aplicación (Ajustes personales → Seguridad).

Sin Nextcloud (`nc_url` vacío), el add-on solo avisa las ventas.

### 4. Impresión 0.4.0 o más nueva

Las etiquetas llegan a «Imprimir» con `directo` entre los corchetes. Impresión las imprime sin tarjeta desde la versión 0.4.0 y avisa cómo van con eventos de Home Assistant. Con una versión anterior te mandaría su tarjeta, y el bot no sabría cómo terminó.

## La primera vez

1. Instala el add-on, llena las opciones y arráncalo en **`simular`** (como viene).
2. Te llega por Telegram la **liga para autorizar** (también queda en el registro). Ábrela, entra con la cuenta de la tienda y acepta. Mercado Libre te manda a tu dirección de redirección: **copia la dirección completa** de la barra (aunque la página no abra).
3. Pégala en `ml_autorizacion`, guarda y **reinicia el add-on enseguida** (el código caduca en minutos). Te llega «✅ Ventas Mercado Libre quedó conectado a la cuenta …» y la opción se vacía sola.
4. Pon `modo` = **`probar`** y reinicia: te manda tus últimas ventas con el estado de cada envío, si ve la carpeta de Nextcloud y si Telegram funciona. Además te ofrece una **hoja de prueba**: aprieta su botón y sale una hoja de dos páginas por el mismo camino que las etiquetas (no toca nada en Mercado Libre). Regresa solo a `simular`.
5. En `simular` escribe en el registro qué avisaría, sin mandar avisos ni bajar etiquetas. Cuando lo veas bien, pon **`normal`** y reinicia.

Si algún día Mercado Libre deja de aceptar la autorización (la revocaste, cambió la clave o pasó mucho tiempo sin usarse), te llega otra liga: repite los pasos 2 y 3.

## Opciones

| Opción | Qué es |
|---|---|
| `modo` | `simular` (como viene): revisa tus ventas y escribe en el registro qué avisaría, sin mandar avisos ni bajar etiquetas. `normal`: trabaja. `probar`: manda a Telegram tus últimas ventas, cómo ve Nextcloud y la hoja de prueba, y regresa sola a `simular`. |
| `ml_app_id`, `ml_clave_secreta` | El App ID y la clave secreta de tu app en Mercado Libre. |
| `ml_redirect_uri` | La dirección `https://` de redirección, igual que en la app. |
| `ml_pkce` | Encendido si la app tiene PKCE (recomendado). |
| `ml_autorizacion` | Solo para autorizar: pega aquí la dirección a la que te mandó Mercado Libre y reinicia. Se vacía sola. |
| `telegram_token` | El token del bot «Ventas ML», de BotFather. |
| `telegram_chat` | Tu número de usuario de Telegram (tu chat con el bot), o `chat/tema` para un tema de un grupo donde esté el bot. Vacío = los avisos solo quedan en el registro, y el bot contesta tu número a `/start`. |
| `sonido` | Si el aviso de venta nueva y el de cancelada suenan. |
| `nc_url`, `nc_usuario`, `nc_clave` | Nextcloud, el usuario del add-on y su contraseña de aplicación. Sin `nc_url`, no hay botón para imprimir. |
| `nc_huella_sha256` | Solo con un certificado propio (autofirmado). Con Let's Encrypt, vacía. |
| `nc_carpeta` | La carpeta compartida, como la ve el usuario del add-on (`Imprimir`). El add-on nunca la crea. |
| `etiqueta_opciones` | Cómo se imprime la etiqueta: va entre corchetes en el nombre del archivo, para Impresión. Como viene: `horizontal doble cara`. Sale en blanco y negro aunque no lo diga (el add-on le agrega `bn`); para que salga a color, agrégale `color`. El add-on también le agrega `directo`. |
| `revisar_cada_min` | Cada cuántos minutos le pregunta a Mercado Libre. |
| `recordatorio_hora` | A qué hora llega el recordatorio de despacho (`08:00`). Vacío = sin recordatorio. |
| `stock_minimo` | Avisa cuando a una publicación le quedan estas piezas o menos (`5`). `0` = sin avisos de stock. |
| `pieza_minima` | Para las piezas en físico (las das de alta con `/piezas`): avisa cuando de una te quedan estas o menos (`10`). `0` = sin ese aviso. Cada pieza puede tener su propio número. |
| `zona_horaria` | Para la fecha de despacho, la hora del recordatorio y las horas de los avisos. |

## Si algo falla

- **No llega nada después de autorizar:** pon `probar` y reinicia; el mensaje dice qué ve de Mercado Libre, de Nextcloud y si Telegram funciona.
- **«Telegram no acepta el token del bot»** en el registro: revisa `telegram_token` (cópialo otra vez del chat con BotFather).
- **«Otro programa está leyendo los mensajes de este bot»:** ese token está en otro lado (otro add-on o un programa tuyo). Usa un bot solo para este add-on.
- **«no pude usar lo que pegaste en ml_autorizacion»:** el código caducó o ya se usó, o pegaste la dirección de una liga anterior. Te llega una liga nueva: úsala y reinicia enseguida.
- **«Mercado Libre no me dio la etiqueta»:** Mercado Libre no la entregó en ese momento. Aprieta otra vez en un rato o imprímela desde Mercado Libre.
- **«No pude dejarla en Nextcloud»:** el mensaje dice por qué (la carpeta se dejó de compartir, la contraseña de aplicación cambió o Nextcloud no contestó). Arréglalo y aprieta **Volver a intentar**.
- **«Impresión no me ha dicho nada»:** revisa que Impresión esté prendido, en `normal` y en la versión 0.4.0 o más nueva. El archivo sigue en «Imprimir»: Impresión lo imprime en cuanto vuelva.
- **«Me acabo de reiniciar: si todavía la quieres, apriétalo otra vez»:** apretaste un botón mientras el add-on estaba apagado o arrancando; por si acaso no imprime algo que pediste hace rato.
- **«no he podido revisar tus ventas»:** avisa si lleva más de media hora fallando, y avisa también cuando se arregla.
- **«no puedo avisarte del stock»:** a la app le falta el permiso «Publicación y sincronización» en Lectura. Dáselo en el portal (tu app → «Editar»), mándale `/stock` al bot y, si sigue igual, `/autorizar`. Si no quieres avisos de stock, pon `stock_minimo` en 0.
- **La cuenta de una pieza no cuadra:** ponle el número que contaste (`/piezas polipropileno 38`) y revisa con `/piezas` que cada publicación use lo que debe. Lo que más la mueve: ventas por fuera de Mercado Libre, devoluciones y una receta mal entendida.
- **Una publicación sale con «no sé qué usa» o con ❓:** su título no nombra la pieza como tú la llamaste (por ejemplo, dice «PP» y la pieza es «polipropileno»). Dile qué usa con `/receta`.
- **No llegó el recordatorio:** solo llega si hay paquetes para hoy, atrasados o sin fecha; pregúntale `/despachos`. El registro dice cada mañana si lo mandó o si no había nada.
- **Un aviso salió sin «Despacha a más tardar»:** Mercado Libre todavía no decía el día. El add-on le vuelve a preguntar cada 30 minutos y lo pone en el mismo mensaje; con `/despachos` lo ves al momento. El registro dice de dónde lo sacó («Envío …: se despacha a más tardar el …») o que Mercado Libre no lo dice.

## Seguridad

- **Solo lee:** del lado de Mercado Libre consulta tu usuario, tus ventas, sus envíos, tus publicaciones (para el stock y las piezas) y la etiqueta, y la etiqueta solo cuando aprietas el botón. No cambia nada en tu cuenta (Mercado Libre solo anota que la etiqueta se descargó): la cuenta de las piezas en físico vive en el add-on y no toca el stock de tus publicaciones. En `simular` no baja etiquetas.
- **Sin puertos ni página.** Los tokens de Mercado Libre y del bot se guardan en el add-on (`/data` y sus opciones) y entran en los respaldos de Home Assistant, como tus otras contraseñas. El token del bot nunca sale en el registro.
- **El bot solo te atiende a ti:** botones y comandos de cualquier otro chat se ignoran.
- **Nextcloud:** usuario propio con contraseña de aplicación; solo ve si existe «Imprimir» y deja ahí la etiqueta. No crea carpetas, no borra y no sobrescribe.
- **Los avisos de Impresión no llevan nombres:** cada etiqueta se reconoce por un número sacado de su nombre.
- **Registro sin datos:** en el registro del add-on van números de orden y de envío, nunca nombres (salvo en `simular`, que escribe el aviso completo que mandaría).
- Corre como un usuario sin privilegios.
