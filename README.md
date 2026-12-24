# Add-ons de Lalo para Home Assistant

Repositorio de add-ons para Home Assistant OS. Para usarlo: **Ajustes → Add-ons → Tienda de add-ons → ⋮ → Repositorios**, pegar `https://github.com/eduardocortesaldana/ha-addons` y agregar. Los add-ons aparecen al final de la tienda.

| Add-on | Qué hace |
|---|---|
| [Estados de cuenta](estados_cuenta/) | Lee el correo del banco en solo lectura, guarda cada estado de cuenta en Nextcloud (una copia sin contraseña, nombrada por mes) y avisa por Telegram a través de Home Assistant. Con Hey, baja el estado desde la liga del correo con un navegador dentro del add-on. Si no está el estado del mes anterior, lo recuerda. |
| [Facturas](facturas/) | Lee en solo lectura los buzones de la empresa, guarda en Nextcloud las facturas (CFDI) por RFC y por año, con un PDF propio generado del XML y una tabla de Excel; confirma cada una en el SAT, pregunta por Telegram antes de aceptar la primera factura de un emisor nuevo y avisa de correos con adjuntos peligrosos. |
| [Facturador de gasolina](facturador_gasolina/) | Factura los tickets de gasolina: le mandas la foto del ticket a un bot de Telegram propio, lee el código (QR, código de barras o con visión), entra al portal de la gasolinera (por ahora Grupo GAL), revisa RFC y total y da «Enviar». Empieza en modo prueba y no factura dos veces el mismo ticket. |
| [Impresión](impresion/) | Imprime en la impresora de la casa lo que le mandas por Telegram (a tu chat con el bot de Home Assistant) o dejas en la carpeta «Imprimir» de Nextcloud, desde donde estés. PDF, JPG y PNG; cada archivo recibe una tarjeta con botones (color, doble cara, copias, papel, orientación, páginas) y se imprime al apretar «Imprimir». Lo que llega con `directo` en el nombre (las etiquetas de Ventas Mercado Libre) se imprime sin tarjeta. Avisa si la impresora se atora. Convierte con un CUPS que lleva adentro, sin abrir puertos. |
| [Ventas Mercado Libre](ventas_ml/) | Avisa cada venta nueva de Mercado Libre por su propio bot de Telegram, con productos, comprador y fecha límite de despacho, y un botón para imprimir su etiqueta: la baja de Mercado Libre solo al apretarlo, la deja en la carpeta «Imprimir» de Nextcloud para Impresión y en el mismo mensaje dice cómo va (imprimiendo, impresa, sin papel). Avisa si una venta se cancela. Sin puertos abiertos: le pregunta a Mercado Libre cada 2 minutos. |

Las imágenes se construyen en el propio equipo al instalar (solo `amd64`). Ninguna contraseña ni configuración personal vive en este repositorio: todo se captura en las opciones de cada add-on.
