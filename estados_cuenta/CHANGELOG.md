# Cambios

## 1.1.3

- Si el banco manda el mismo correo dos veces, el aviso (⚠️ o 📬) sale una sola vez por vuelta; un aviso distinto del mismo mes sí sale.
- Si el portal ya falló hoy con ese mes, una copia repetida del correo no lo vuelve a intentar ni gasta un día de reintentos; el reintento del día siguiente usa la copia más nueva.

## 1.1.2

- `probar-hey` elige el correo más reciente por fecha (y periodo), no por el orden en que Gmail le puso la etiqueta.

## 1.1.1

- Tarjeta de crédito Hey: regla incorporada para leer el periodo del PDF («Periodo: 26-oct-2026 al 25-nov-2026»); el archivo se nombra con el mes del corte (`2026-11 Hey Tarjeta.pdf`). Con `hey_tarjeta_pdf_periodo` vacía se usa esa regla; `-` apaga el renombrado.
- Las reglas de periodo aceptan el mes en letras (`nov`, `noviembre`, `sept`) además de en número.

## 1.1.0

- **Hey:** descarga los estados de cuenta desde la liga del correo con un navegador sin cabeza dentro del add-on (Chromium headless shell, Playwright). Solo abre ligas de correos que Gmail verificó como del banco (DKIM, SPF o DMARC de hey.inc, heybanco.com o banregio.com), que traen el nombre del titular y que van a `https://miecu.hey.inc`. Guarda el PDF y el XML. Si el banco responde 5xx insiste tres veces y, si no, reintenta una vez al día (`hey_dias_reintento`) antes de pedir que se baje de la app. Fichas para empresa y personal, y una ficha de recordatorio para la tarjeta de crédito (que no llega por correo).
- Modo de prueba `probar-hey`: baja el estado más reciente de cada cuenta a una subcarpeta `Prueba add-on`.
- `probar-correo` explica también los correos de Hey.
- Diagnósticos de texto (sin datos) en la carpeta de configuración, en `diagnosticos/`; captura opcional con los campos vacíos.
- Las carpetas sin regla de PDF ya no se intentan renombrar.
- Mapeo `app_config` en vez de `addon_config` (mismo `/config`; quita el aviso del Supervisor).

## 1.0.4

- `nc_huella_sha256` ya es opcional: con un certificado válido (por ejemplo de Let's Encrypt) se deja vacía y el add-on verifica el certificado como un navegador, así que las renovaciones no lo detienen. La huella sigue sirviendo para certificados propios (autofirmados).
- Mensajes claros cuando el certificado no es de confianza o no coincide con la huella.

## 1.0.3

- Corrige 1.0.2: con `avisos.datos` se perdía la lista de bancos («No hay bancos activos»).

## 1.0.2

- Avisos con `telegram_bot.send_message` (el `notify.telegram` de antes ya no existe en Home Assistant 2026.11): opciones `avisos_entidad` y `avisos_tema`.

## 1.0.1

- `modo = huella` solo necesita `nc_url`: sirve antes de llenar las contraseñas.

## 1.0.0

- Primera versión como add-on. Mismo servicio que corría en el VPS, con las contraseñas como opciones del add-on, avisos por el proxy del Supervisor y modos de prueba (`huella`, `probar-correo`, `probar-avisos`, `simular`).
- Guarda la carpeta que lee cada buzón y empieza de cero si cambia (Titan pone el mismo UIDVALIDITY en todas sus carpetas).
- Opciones de un solo uso `empezar_de_cero` y `releer_todo`.
