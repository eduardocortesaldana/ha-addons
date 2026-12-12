# Add-ons de Lalo para Home Assistant

Repositorio de add-ons para Home Assistant OS. Para usarlo: **Ajustes → Add-ons → Tienda de add-ons → ⋮ → Repositorios**, pegar `https://github.com/eduardocortesaldana/ha-addons` y agregar. Los add-ons aparecen al final de la tienda.

| Add-on | Qué hace |
|---|---|
| [Estados de cuenta](estados_cuenta/) | Lee el correo del banco en solo lectura, guarda cada estado de cuenta en Nextcloud (una copia sin contraseña, nombrada por mes) y avisa por Telegram a través de Home Assistant. Con Hey, baja el estado desde la liga del correo con un navegador dentro del add-on. Si no está el estado del mes anterior, lo recuerda. |
| [Facturas](facturas/) | Lee en solo lectura los buzones de la empresa, guarda en Nextcloud las facturas (CFDI) por RFC y por año, con un PDF propio generado del XML y una tabla de Excel; confirma cada una en el SAT, pregunta por Telegram antes de aceptar la primera factura de un emisor nuevo y avisa de correos con adjuntos peligrosos. |
| [Facturador de gasolina](facturador_gasolina/) | Factura los tickets de gasolina: le mandas la foto del ticket a un bot de Telegram propio, lee el código (QR, código de barras o con visión), entra al portal de la gasolinera (por ahora Grupo GAL), revisa RFC y total y da «Enviar». Empieza en modo prueba y no factura dos veces el mismo ticket. |

Las imágenes se construyen en el propio equipo al instalar (solo `amd64`). Ninguna contraseña ni configuración personal vive en este repositorio: todo se captura en las opciones de cada add-on.
