# Estados de cuenta

Revisa cada 10 minutos las carpetas de tus buzones (por IMAP, en solo lectura: no marca nada como leído ni mueve correos).

- **BBVA:** cuando llega el estado de cuenta, abre el PDF con su contraseña, guarda en Nextcloud una copia sin contraseña con el nombre `AAAA-MM BBVA.pdf` y te avisa por Telegram a través de Home Assistant. También renombra los PDF que subas a mano a esa carpeta.
- **Hey (desde 1.1.0, opcional):** el correo de Hey no trae el PDF, trae una liga a su portal. El add-on comprueba que Gmail verificó el correo como del banco, que trae el nombre del titular y que la liga va a `miecu.hey.inc`; entonces abre la liga con un navegador sin cabeza que vive dentro del add-on, llena los dos datos de identidad, descarga el PDF (y el XML, si el portal lo da) y lo guarda en Nextcloud como `AAAA-MM Hey Empresa.pdf`. Si el servidor del banco falla, insiste tres veces y, si no, lo vuelve a intentar una vez al día durante unos días antes de pedirte que lo bajes de la app.
- Del día que le digas en adelante, te recuerda cada pocos días si falta el estado del mes anterior de cualquier cuenta.

Los avisos son solo texto (banco, mes y nombre del archivo); el PDF nunca sale por Telegram, y los datos de identidad nunca aparecen en el registro ni en los diagnósticos.

## Antes de instalar

1. **Contraseña de aplicación del buzón.** En Titan: ajustes de seguridad de la cuenta, con la verificación en dos pasos activa, y «Enable Titan on other apps» en el engrane del correo web. En Gmail: Cuenta de Google → Seguridad → Contraseñas de aplicaciones.
2. **Usuario de Nextcloud para el servicio** (recomendado): crea un usuario aparte (por ejemplo `servicio`), compártele solo la carpeta de los estados de cuenta con permiso de editar, y genera una contraseña de aplicación para ese usuario (Ajustes personales → Seguridad). Así la llave del servicio no abre tus demás archivos. En el usuario que recibe la carpeta compartida, la carpeta aparece en su raíz con el mismo nombre: eso es lo que va en `nc_carpeta`.
3. **Contraseña de los PDF de BBVA**, la que te pide el PDF que llega por correo.
4. **Para Hey:** una contraseña de aplicación de Gmail solo para el add-on (Cuenta de Google → Seguridad → Contraseñas de aplicaciones), las carpetas (etiquetas) de Gmail donde caen los correos «Estado de Cuenta» de cada cuenta, y los dos datos que pide el portal por cuenta (los mismos que escribes a mano cuando bajas un estado). Si las dos cuentas guardan en carpetas que se llaman igual (`.../Hey`), compártele a `servicio` las carpetas padre y, entrando como `servicio`, renómbralas en su raíz (por ejemplo `Empresa - Estados de cuenta` y `Personal - Estados de cuenta`); eso solo cambia cómo las ve él.

## Opciones

| Opción | Qué es |
|---|---|
| `modo` | `simular`: muestra qué haría, sin guardar ni avisar, y no recuerda nada entre reinicios (y no abre el portal de Hey). `normal`: trabaja de verdad. `probar-correo`, `probar-avisos`, `probar-hey` y `huella`: pruebas de un solo uso (ver abajo). |
| `imap_servidor`, `imap_puerto`, `imap_usuario`, `imap_clave` | El buzón. Puerto 993 con TLS. |
| `imap_carpeta` | La carpeta del buzón donde caen los estados. `INBOX` es la bandeja; las subcarpetas van con `/`, por ejemplo `Bancos/BBVA/Estados de Cuenta`. |
| `nc_url` | Nextcloud, por ejemplo `https://nube.midominio.com` o `https://192.168.0.183:8099`. |
| `nc_usuario`, `nc_clave` | El usuario del servicio y su contraseña de aplicación. |
| `nc_huella_sha256` | Solo si Nextcloud usa un **certificado propio (autofirmado)**: su huella SHA-256, que se saca con `modo = huella`. Si Nextcloud tiene un certificado válido (por ejemplo de Let's Encrypt), **déjala vacía**: el add-on lo verifica como un navegador y no hay que tocar nada cuando el certificado se renueve. |
| `nc_carpeta` | Carpeta de Nextcloud donde se guardan los estados, vista desde `nc_usuario`. |
| `bbva_nombre`, `bbva_archivo` | Cómo se llama el banco en los avisos y cómo se nombra cada archivo (`{anio}` y `{mes}` se sustituyen). |
| `bbva_pdf_clave` | Contraseña de los PDF que manda BBVA. |
| `bbva_remitente` | Dominio o dirección del banco (`bbva.mx` cubre cualquier `@bbva.mx`). |
| `avisos_servicio` | El servicio de Home Assistant que manda el aviso. Con la integración de Telegram actual es `telegram_bot.send_message`. |
| `avisos_entidad` | La entidad del chat de Telegram, por ejemplo `notify.casa_ha` (se ve en Ajustes → Dispositivos → Telegram). Vacío manda al chat por defecto del bot. |
| `avisos_tema` | Si el grupo tiene temas, el número del tema donde caen los avisos. `0` manda al general. |
| `recordatorio_desde_dia`, `recordatorio_cada_dias` | Desde qué día del mes recordar que falta el estado, y cada cuántos días. |
| `empezar_de_cero` | Un solo uso: olvida en qué correo iba y avisa solo de lo que llegue desde ahora. Se regresa a `false` sola. |
| `releer_todo` | Un solo uso: procesa todos los correos de la carpeta. Lo que ya está en Nextcloud no se repite ni se avisa. Se regresa a `false` sola. |

### Hey

| Opción | Qué es |
|---|---|
| `hey_activo` | `false` apaga todo lo de Hey (el add-on sigue solo con BBVA). |
| `gmail_usuario`, `gmail_clave` | La cuenta de Gmail y su contraseña de aplicación. Solo lectura. |
| `hey_remitente` | Dominio del que llegan los correos de estado de cuenta (`hey.inc`). Gmail además debe haber verificado el correo (DKIM, SPF o DMARC) a favor de `hey.inc`, `heybanco.com` o `banregio.com`. |
| `hey_empresa_titular`, `hey_personal_titular` | El nombre tal como viene en el correo («Hey, NOMBRE»). Una cuenta se activa cuando tiene titular. |
| `hey_empresa_cuenta`, `hey_empresa_dato2` (y `hey_personal_…`) | Los dos datos que pide el portal. Van ocultos, como las contraseñas. |
| `hey_empresa_carpeta_correo`, `hey_personal_carpeta_correo` | La carpeta (etiqueta) de Gmail de cada cuenta, por ejemplo `Bancos/Hey Empresa/Estados de cuenta`. |
| `hey_empresa_nc_carpeta`, `hey_personal_nc_carpeta` | Carpeta de Nextcloud de cada cuenta, vista desde `nc_usuario`. |
| `hey_empresa_archivo`, `hey_personal_archivo` | Nombre de cada archivo, con `{anio}` y `{mes}`. El XML lleva el mismo nombre con `.xml`. |
| `hey_xml` | Marcar «Descargar XML» en el portal y guardar el XML cuando venga. |
| `hey_recordatorio_desde_dia`, `hey_recordatorio_cada_dias` | El recordatorio de Hey (Hey manda el correo entre el día 1 y el 7, a veces hasta el 15). |
| `hey_dias_reintento` | Si el banco no entrega el archivo, cuántos días seguir intentando (una vez al día, en el horario de los recordatorios) antes de pedirte que lo bajes de la app. |
| `hey_fotos_diagnostico` | Cuando una descarga falla, el add-on deja un diagnóstico de texto (sin datos) en la carpeta de configuración, en `diagnosticos/`. Con `true` deja también una captura, con los campos del formulario vacíos. |
| `hey_tarjeta_activo`, `hey_tarjeta_nombre`, `hey_tarjeta_nc_carpeta`, `hey_tarjeta_archivo` | La tarjeta de crédito de Hey no manda estado por correo: esta ficha recuerda cada mes que falta y renombra por mes lo que subas a mano a su carpeta (desde la app de Hey). |
| `hey_tarjeta_pdf_periodo` | Vacía: usa la regla incorporada, que lee el recuadro «Periodo: 26-oct-2026 al 25-nov-2026» y nombra el archivo con el mes del corte (`2026-11 Hey Tarjeta.pdf`). `-` apaga el renombrado. También acepta una expresión regular propia con los grupos `(?P<anio>…)` y `(?P<mes>…)` (el mes en número o en letras). |

## Cómo ponerlo en marcha

1. Instala el add-on y llena las opciones. Si tu Nextcloud tiene un certificado válido (Let's Encrypt u otro), deja `nc_huella_sha256` vacía y pasa al punto 2. Si usa un certificado propio (autofirmado), déjalo en `modo = huella`, inícialo y abre su registro: muestra la huella del certificado. Cópiala en `nc_huella_sha256`. El add-on se detiene solo.
2. `modo = probar-correo` e inicia: el registro muestra los correos del banco de los últimos 60 días y qué haría con cada uno («guardaría el PDF» es la señal de que abre los PDF y reconoce el mes). Después sigue solo en simulación.
3. `modo = probar-avisos` y reinicia: debe llegar un mensaje de prueba por Telegram. Después sigue en simulación.
4. Déjalo en simulación un rato y revisa el registro: cada vuelta dice qué haría.
5. `modo = normal` y reinicia. El registro dice `Buzón "principal" (...) listo: aviso de los correos que lleguen desde ahora`. Desde ese momento trabaja de verdad.

Las pruebas de un solo uso regresan `modo` a `simular` por sí solas, para que un reinicio no las repita.

### Hey, paso a paso

1. Con el add-on ya trabajando para BBVA, llena las opciones de Hey con `hey_activo = true` y `modo = probar-correo`; inicia. El registro lista los correos de Hey de 60 días y dice, de cada uno, «ya está en Nextcloud», «lo bajaría del portal (Gmail verificó …)» o por qué no lo abriría.
2. `modo = probar-hey` y reinicia: baja **de verdad** el estado más reciente de cada cuenta (aunque ya lo tengas) a una subcarpeta `Prueba add-on` dentro de la carpeta de esa cuenta, y avisa por Telegram. Revisa el PDF y borra la subcarpeta.
3. `modo = normal` y reinicia. Para que repase los correos viejos una vez (lo que ya está en Nextcloud se salta), activa también `releer_todo`.

## Cosas a saber

- Cambiar `imap_carpeta` hace que el add-on empiece de cero en la carpeta nueva: avisa de lo que llegue desde ahí, no de lo viejo. (Titan pone el mismo identificador en todas sus carpetas, así que el add-on guarda también el nombre de la carpeta para notarlo.)
- `releer_todo` sirve para probar de punta a punta sin esperar al banco: mueve un estado fuera de la carpeta de Nextcloud, activa `releer_todo`, reinicia, y el add-on lo vuelve a guardar y avisa.
- Si Nextcloud o Home Assistant no responden en una vuelta, lo reintenta en la siguiente; los avisos pendientes se guardan.
- Si el banco manda el mismo correo dos veces, avisa una sola vez (desde 1.1.3), y si el portal ya falló ese día con ese mes, la copia repetida no lo vuelve a intentar: queda para el reintento del día siguiente.
- La memoria del add-on (`/data/estado.json`) y sus opciones entran en los respaldos de Home Assistant. El `bancos.yml` que genera queda en la carpeta de configuración del add-on, solo para consulta.
- El registro no muestra contraseñas, ni los datos de identidad de Hey, ni el token de las ligas.
- El navegador de Hey corre sin cabeza, como usuario sin privilegios, con un perfil nuevo y vacío en cada descarga; solo abre la liga del correo (`https://miecu.hey.inc`). La imagen del add-on pesa más por él (unos 600–700 MB) y la primera construcción tarda 5–10 minutos.
- Si el registro dice «No confío en el certificado de Nextcloud», el certificado es propio: saca su huella con `modo = huella`. Si dice «no coincide con la huella fijada», el certificado cambió: saca la huella nueva, o deja `nc_huella_sha256` vacía si ya es un certificado válido.
