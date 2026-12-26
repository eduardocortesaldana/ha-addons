# Cambios

## 0.4.3

- **Las etiquetas salen en blanco y negro.** Si `etiqueta_opciones` no dice de qué color, el add-on le agrega `bn` para Impresión; para que salgan a color hay que pedirlo (`color`). La hoja de prueba sale igual que las etiquetas.
- Una etiqueta se imprime como digan las opciones de ahora y no como eran cuando llegó la venta: al reimprimir una de antes también sale en blanco y negro.

## 0.4.2

- **El aviso de la venta ya dice hasta cuándo se despacha.** En la práctica el envío llega sin ese día: hay que pedírselo aparte a Mercado Libre. Ahora el add-on lo pide a los plazos del envío (`/shipments/…/lead_time`) y, si tampoco viene ahí, a su plazo máximo de despacho (`/shipments/…/sla`).
- Si Mercado Libre todavía no lo dice cuando sale el aviso, le vuelve a preguntar cada 30 minutos y pone «Despacha a más tardar» en el mismo mensaje, sin sonar otra vez. También lo pone en los avisos que salieron sin él, mientras el paquete siga en tus manos.
- El recordatorio de la mañana y `/despachos` usan ese mismo día. Un paquete del que Mercado Libre no dice para cuándo es ya no pasa en silencio: sale aparte, como «Sin fecha de despacho», para que lo revises allá.
- El registro dice de dónde salió el día de cada envío («Envío …: se despacha a más tardar el …, según sus plazos»).

## 0.4.1

- **Kits de Mercado Libre** (los que armas con «Vender en kit»): un kit no tiene stock propio, Mercado Libre lo calcula del de sus productos. Sus piezas ya no se suman otra vez a lo que ofreces, y lo que usa sale de las publicaciones de sus productos. En `/piezas` salen marcados con 🧩.
- La venta de un kit llega como sus productos sueltos (así la manda Mercado Libre): el aviso ahora dice de qué kit son. Cada producto descuenta sus piezas, como antes.
- Dos publicaciones del mismo producto (dos condiciones de venta) comparten stock en Mercado Libre: sus piezas se cuentan una sola vez.

## 0.4.0

- **Piezas en físico:** para las piezas que comparten varias publicaciones (el filtro suelto, el kit de 3, el kit de 6). Le dices al bot cuántas tienes (`/piezas polipropileno 40`) y con cada venta descuenta las que usa esa publicación; si la venta se cancela antes de salir, las regresa. Lo que usa cada publicación sale de su título («Kit 3 Filtros Polipropileno» usa 3) y se corrige con `/receta`.
- Avisa cuando una pieza baja a `pieza_minima` (como viene, 10) o se acaba, cuando una publicación sigue a la venta y ya no alcanzan las piezas para surtirla, y cuando tus publicaciones ofrecen más piezas de las que tienes. Solo avisa: no cambia el stock de tus publicaciones.
- Comandos nuevos: `/piezas` (la cuenta y qué usa cada publicación; con algo después la cambia: `+50` al llegar mercancía, `-2` por una venta por fuera, `min 15`, `borrar`) y `/receta`.
- Opción nueva `pieza_minima`. Sin piezas dadas de alta, todo sigue como en la 0.3.0.

## 0.3.0

- **Recordatorio de despacho:** cada mañana, a la hora de `recordatorio_hora` (como viene, 8:00), te dice qué paquetes despachas ese día, cuáles van atrasados y cuáles siguen, con cómo va la etiqueta de cada uno. Solo llega si hay algo para hoy o atrasado. Cuenta también las ventas de antes de instalar el add-on.
- **Aviso de stock:** avisa cuando a una publicación le quedan `stock_minimo` piezas o menos (como viene, 5) y cuando se agota. Revisa después de cada venta y cada hora. Necesita que la app de Mercado Libre tenga «Publicación y sincronización» en Lectura; sin ese permiso lo dice una vez y lo demás sigue igual.
- Comandos nuevos: `/despachos`, `/stock` y `/autorizar` (una liga para autorizar otra vez, por ejemplo después de cambiar los permisos de la app).
- «Impresa desde Mercado Libre» se reconoce también por la fecha de primera impresión del envío y por más estados del envío.

## 0.2.0

- **Bot propio:** los avisos llegan por un bot de Telegram solo para este add-on («Ventas ML», el que creas con BotFather), ya no por el bot de Home Assistant. Va en la nueva opción `telegram_token`; `telegram_chat` es tu chat con ese bot.
- **Botón «🖨️ Imprimir etiqueta» en el aviso:** la etiqueta se baja de Mercado Libre hasta que lo aprietas, así que mientras tanto en Mercado Libre sigue saliendo «Imprimir etiqueta». Al apretarlo, se deja en «Imprimir» con `directo` en el nombre y Impresión 0.4.0 la imprime sin su tarjeta.
- **Cómo va, en el mismo mensaje:** imprimiendo, impresa, si a la impresora le falta papel o si no salió, con los avisos que manda Impresión. Botones para reimprimir o volver a intentar.
- Si Mercado Libre retiene la etiqueta, el aviso dice qué día la libera; cuando sale, el botón aparece en el aviso (o en un mensaje nuevo si ya pasó más de una hora, con la fecha de despacho).
- Si ya la imprimiste desde Mercado Libre, el aviso lo dice y deja reimprimirla aquí. Al cancelarse la venta, el botón desaparece.
- Comandos del bot: `/ultimas` (tus últimas ventas, cómo va cada etiqueta y su fecha de despacho) y `/ayuda`.
- `probar` ofrece una hoja de prueba de dos páginas que sale por el mismo camino que las etiquetas.
- Necesita Impresión 0.4.0 o más nueva.

## 0.1.0

- Primera versión. Cada 2 minutos revisa tus ventas recientes en Mercado Libre y avisa por Telegram (a través de Home Assistant) cada venta pagada: productos, cantidad, SKU, comprador, total y fecha límite de despacho.
- En cuanto Mercado Libre libera la etiqueta, la deja en PDF en la carpeta «Imprimir» de Nextcloud con `[horizontal doble cara]` en el nombre, para que el add-on Impresión mande su tarjeta ya marcada.
- Un carrito con varios productos es un solo aviso y una sola etiqueta. Avisa si una venta ya avisada se cancela. No manda la etiqueta si ya la imprimiste desde Mercado Libre, si es de Full o si la venta no lleva envío de Mercado Libre.
- Autorización con tu cuenta de Mercado Libre (OAuth con PKCE): te manda la liga por Telegram y basta pegar la dirección de regreso en `ml_autorizacion`. El token se renueva solo.
- Modos `simular` (como viene: no manda nada ni baja etiquetas), `normal` y `probar` (manda a Telegram tus últimas ventas y cómo ve Nextcloud, y regresa sola a `simular`).
- Avisa si Mercado Libre o Nextcloud fallan más de media hora, y cuando se arreglan.
