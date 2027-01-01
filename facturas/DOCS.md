# Facturas

Revisa cada 10 minutos tus buzones (por IMAP, en solo lectura: no marca nada como leído, no mueve ni borra correos) y guarda en Nextcloud las facturas electrónicas (CFDI) que lleguen, con una tabla de Excel por año. Avisa por Telegram, a través de Home Assistant, solo cuando hace falta que decidas algo o cuando algo está mal.

## Qué hace con cada factura

1. **Toma solo el XML**, adjunto o dentro de un ZIP. Si el ZIP trae contraseña, la intenta con tus RFC, completos y sin homoclave, en mayúsculas y en minúsculas (así mandan Telcel sus facturas y BBVA el XML de su estado de cuenta); si no abre, te avisa una vez por carpeta del correo para que la bajes y la dejes en `Por importar`. El PDF que manda el proveedor nunca se guarda: el add-on genera **su propio PDF** a partir del XML, así que nada de terceros llega a tu PC por Nextcloud. El original sigue en el correo.
2. **La reparte por los RFC del XML**, no por el buzón:
   - recibida por la empresa → `<carpeta de la empresa>/Recibidas/AAAA/`
   - emitida por la empresa → `<carpeta de la empresa>/Emitidas/AAAA/`
   - lo mismo con tu RFC personal, en su propia carpeta (si lo pones; si no, lo personal se ignora)
   - si no es de ninguno de tus RFC, la ignora.
3. **La confirma en el SAT** (servicio público de consulta, sin contraseñas): solo entra si el SAT la tiene con ese UUID, esos RFC y ese total. Una recién timbrada puede tardar en aparecer: la vuelve a consultar cada hora y, si a los días que digas sigue sin aparecer, te avisa que puede ser falsa y no la guarda.
4. **Emisor nuevo, primero te pregunta.** La primera factura de un RFC que nunca te ha facturado se queda en `Por revisar` (fuera de la carpeta del año y de la tabla) y te llega un aviso con dos botones: **✅ Es mía** (pasa a su carpeta del año y ese emisor queda como conocido) o **🚫 No la reconozco** (se queda en `Por revisar/No reconocidas`). Si no contestas, te lo recuerda una vez a los 3 días. También se aprueba moviendo tú los dos archivos de `Por revisar` a la carpeta del año; si los borras, cuenta como no reconocida. Lo mismo pasa con un emisor que esté en la lista del SAT de operaciones simuladas (69-B).
5. **Nombre del archivo:** `2026-11-15 Gas Mexico 1160.00 (6f1b2c3d).xml` y el `.pdf` igual: fecha, emisor (o cliente, en las emitidas), total y el principio del UUID. Una factura que llega dos veces (mismo UUID) se guarda una sola vez.
6. **Tabla por año** (`Facturas recibidas 2026.xlsx`, `Facturas emitidas 2026.xlsx`) en la carpeta del año, con hoja «Emisores» en las recibidas. La rehace el add-on cada vez que cambia algo: no la edites ahí.
7. **Una vez al mes** vuelve a consultar en el SAT las facturas del año (y las del año anterior hasta abril, que es cuando vence el plazo para cancelarlas) y te avisa si alguna se canceló; rehace su PDF con la marca «CANCELADA».

## Seguridad

- **Correos falsos:** el remitente de un correo se puede falsificar; un registro en el SAT, no. Por eso la defensa es la consulta al SAT y la pregunta por cada emisor nuevo, no el remitente.
- **El add-on no tiene IA:** no sigue instrucciones escritas en un correo; solo saca datos de un XML con formato fijo.
- **XML:** se lee con `defusedxml` (sin DTD, entidades ni referencias externas), con límite de tamaño, y se rechaza si trae hojas de estilo u otras instrucciones de procesamiento. Cada dato (UUID, RFC, importes, fecha) se valida antes de usarse.
- **ZIP:** se abre en memoria, con límite de tamaño y de número de archivos; de adentro solo se leen los `.xml`. Las únicas contraseñas que prueba son tus RFC (completos y sin homoclave), que no son secretos: van en cada factura. Los nombres de archivo que traen los correos nunca se usan para guardar nada.
- **Nombres, avisos y tabla:** el nombre del emisor se limpia (solo letras, números y espacios); los avisos van como texto plano, sin ligas que se puedan abrir; en la tabla todo se escribe como texto, nunca como fórmula.
- **Adjuntos peligrosos:** si a un buzón llega un programa, script, acceso directo, imagen de disco, página web o documento con macros (suelto o dentro de un ZIP), te avisa una vez: «correo sospechoso, no lo abras».
- **Permisos mínimos:** el código no tiene funciones para mandar, mover ni borrar correos, ni para borrar archivos en Nextcloud; corre como usuario sin privilegios, separado del add-on de estados de cuenta, con sus propias contraseñas.
- **Botones:** solo valen si los aprieta un usuario de Telegram que esté en `avisos_usuarios`.

## Antes de instalar

1. **Contraseñas de aplicación de Titan**, una por buzón y solo para este add-on (por ejemplo `ha-facturas`): en el correo web de Titan, engrane → Preferencias → Seguridad, con la verificación en dos pasos activa y «Enable Titan on other apps» encendido.
2. **Usuario de Nextcloud `facturas`** (como `servicio` para los estados de cuenta): créalo, y como tú (`eduardo`) crea y compártele con permiso de editar `Whole Ca/Facturas` (y `Personal/Facturas` si vas a usar tu RFC personal). Como `facturas`, en una ventana privada, renombra las carpetas recibidas a `Whole Ca - Facturas` y `Personal - Facturas` (solo cambia cómo las ve él; si no, la segunda aparecería como `Facturas (2)`). Luego genérale una contraseña de aplicación (Ajustes personales → Seguridad).
3. **Tu ID de Telegram** para los botones (el número de tu chat privado con el bot).

## Opciones

| Opción | Qué es |
|---|---|
| `modo` | `simular`: muestra qué haría, sin guardar ni avisar. `normal`: trabaja de verdad. `probar-facturas` y `probar-avisos`: pruebas de un solo uso (ver abajo). |
| `imap_servidor`, `imap_puerto` | El servidor de correo (Titan: `imap.titan.email`, 993). |
| `buzones` | Lista de buzones: `usuario`, `clave` (la contraseña de aplicación) y `carpetas`: `*` revisa todas menos enviados, papelera, spam y borradores; o una lista separada por comas, por ejemplo `INBOX, Facturas, Proveedores/VDE`. |
| `nc_url`, `nc_usuario`, `nc_clave` | Nextcloud, el usuario `facturas` y su contraseña de aplicación. |
| `nc_huella_sha256` | Solo con un certificado propio (autofirmado). Con Let's Encrypt, vacía. |
| `empresa_nombre`, `empresa_rfc`, `empresa_nc_carpeta` | Cómo se llama la empresa en los avisos, su RFC y su carpeta de facturas como la ve `facturas` (`Whole Ca - Facturas`). |
| `personal_nombre`, `personal_rfc`, `personal_nc_carpeta` | Lo mismo para tus facturas personales. Sin RFC, lo personal se ignora. Lo personal nunca se mezcla con la empresa. |
| `avisos_servicio`, `avisos_entidad`, `avisos_tema` | Como en el add-on de estados de cuenta: `telegram_bot.send_message`, la entidad del chat (`notify.casa_ha`) y el número del tema del grupo (`0` = general). |
| `avisos_usuarios` | IDs de Telegram que pueden apretar los botones, separados por coma. Vacío: no salen botones y se aprueba moviendo los archivos. |
| `consultar_sat` | Consultar cada factura en el SAT (recomendado). |
| `sat_dias_no_encontrada` | Cuántos días esperar a que una factura aparezca en el SAT antes de avisar que puede ser falsa. |
| `adjuntos_peligrosos` | Avisar de correos con adjuntos peligrosos. |
| `emisores_no_reconocidos` | RFC (separados por coma) cuyas facturas siempre se quedan en `Por revisar`. |
| `historial` | Un solo uso: revisa todos los correos desde `historial_desde`, sin un aviso por factura (los emisores que encuentre quedan como «del historial»), y al final manda un resumen. Se regresa a `false` sola. |
| `historial_desde` | Fecha `AAAA-MM-DD` desde la que el historial revisa los correos. |
| `revisar_cada_min`, `zona_horaria` | Cada cuántos minutos revisa, y la zona para las fechas. |
| `eventos_ha` | Avisarle a Home Assistant de cada factura guardada con el evento `facturas_guardada` (abajo), para tus automatizaciones. Prendido si no se pone. |

## Carpetas en Nextcloud

La carpeta de cada dueño (por ejemplo `Whole Ca - Facturas`) **nunca la crea el add-on**: si no la encuentra (se dejó de compartir con el usuario del add-on o cambió de nombre), no guarda nada, te avisa una vez al día con las carpetas que sí ve ese usuario, y espera. Los correos se quedan en el buzón; cuando la carpeta vuelve a estar, sigue donde se quedó.

Dentro de ella, el add-on crea:

- `Recibidas/AAAA/` y `Emitidas/AAAA/`: el XML, el PDF propio y la tabla del año.
- `Por revisar/`: lo que espera tu respuesta; `Por revisar/No reconocidas/`: lo que dijiste que no es tuyo.
- `Por importar/`: deja aquí XML o ZIP que bajes de Mercado Libre o del portal del SAT. Se importan solos (a los 2 minutos de subirlos, para no tomar un archivo a medias) sin preguntar por el emisor, porque los pusiste tú; el SAT se consulta igual. El archivo pasa a `Por importar/Importados/AAAA-MM/`, o a `Por importar/No reconocidos/` si no traía facturas.

## Cómo ponerlo en marcha

1. Instala el add-on, llena las opciones y déjalo en `modo = simular`. Al arrancar, el registro dice si encuentra en Nextcloud la carpeta de cada dueño (`Nextcloud: encuentro «Whole Ca - Facturas»`).
2. `modo = probar-avisos`: manda un aviso de prueba con un botón; apriétalo y debe contestar «Los botones funcionan ✅».
3. `modo = probar-facturas`: el registro muestra, para cada XML de los correos de 60 días, de quién es, qué dice el SAT y qué haría. No guarda nada.
4. `historial = true` en `simular` y, si todo se ve bien, en `normal`: guarda lo de los buzones desde `historial_desde` y manda un resumen. Revisa la hoja «Emisores» de cada año.
5. `modo = normal`: desde ahí, cada 10 minutos.

La primera vez que el add-on ve una carpeta solo toma nota de dónde va; lo anterior entra con el historial.

## Avisos que puede mandar

- 🧾 Factura de un emisor nuevo (con botones), y un recordatorio a los 3 días.
- ⚠️ Una factura que no aparece en el SAT después de los días configurados (puede ser falsa).
- ⚠️ Una factura que llegó ya cancelada, o que se canceló después (revisión mensual).
- ⚠️ Un emisor en la lista del SAT de operaciones simuladas (69-B).
- ⚠️ Un XML de factura que no se pudo leer, o con contenido peligroso.
- ⚠️ Un correo con un adjunto peligroso.
- 🔒 Una factura en un ZIP con contraseña que no abrió con tus RFC (una vez por carpeta del correo).
- ⚠️ No encuentro en Nextcloud la carpeta de un dueño (no guardo nada hasta que esté).
- ⚠️ Nextcloud rechazó la contraseña (de inmediato), o Nextcloud, un buzón o una carpeta del correo fallan desde hace más de 12 horas (en horario). Y ✅ cuando se arregla.
- 📚 El resumen del historial.

Nunca manda un aviso por cada factura normal, ni el PDF ni el XML por Telegram.

## Evento para Home Assistant: `facturas_guardada`

Cada factura que queda guardada en su carpeta del año (directo, con ✅ o movida a mano desde `Por revisar`) dispara en Home Assistant el evento `facturas_guardada`, para que una automatización haga algo con ella; por ejemplo, cruzar la factura del agua con su pago. No manda nada a Telegram. En `simular` no se dispara. Si Home Assistant no contesta, se reintenta en la siguiente vuelta (se guardan hasta 200).

Lo que trae (los textos vienen del XML: son datos, no órdenes):

| Campo | Qué es |
|---|---|
| `uuid`, `serie`, `folio`, `fecha` | Los de la factura (`fecha` como `AAAA-MM-DDTHH:MM:SS`). |
| `tipo` | `I` ingreso, `E` egreso, `P` pago… |
| `duenio`, `lado` | `empresa` o `personal`; `recibida` o `emitida`. |
| `emisor_rfc`, `emisor_nombre`, `receptor_rfc`, `receptor_nombre` | Quién la emite y a quién. |
| `subtotal`, `iva`, `total`, `moneda` | Números, con dos decimales. |
| `metodo`, `forma` | Método (`PUE`, `PPD`) y forma de pago (`03`…). |
| `sat` | `vigente`, `cancelado` o vacío si no se consultó. |
| `archivo`, `carpeta` | Nombre (sin `.xml`/`.pdf`) y carpeta dentro de la del dueño, por ejemplo `Recibidas/2027`. |
| `conceptos` | Hasta 20: `descripcion`, `cantidad`, `unidad`, `importe`. Vacío si se aprobó después desde `Por revisar`. |
| `historial` | `true` si vino del historial. |

Ejemplo de disparador:

```yaml
triggers:
  - trigger: event
    event_type: facturas_guardada
    event_data:
      emisor_rfc: XAXX010101000   # el RFC del emisor que te interesa
```
