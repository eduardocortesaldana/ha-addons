# Cambios

## 0.1.6

- Cada factura que queda guardada dispara en Home Assistant el evento `facturas_guardada` (emisor, RFC, total, fecha, UUID, folio, conceptos y dónde quedó), para usarlo en automatizaciones; por ejemplo, cruzar la factura del agua con su pago y avisar si no llega. Opción nueva `eventos_ha` (prendida si no se pone). No manda nada a Telegram; en `simular` no se dispara; si Home Assistant no contesta, se reintenta en la siguiente vuelta.

## 0.1.5

- El resumen del historial dice «Nada nuevo» cuando todo ya estaba guardado (antes decía «No encontré facturas»), y cuenta las facturas que no venían a nombre de tus RFC, aparte las de público en general (XAXX010101000).

## 0.1.4

- Los ZIP con contraseña también se intentan con tu RFC sin homoclave, en mayúsculas y en minúsculas: así manda BBVA el XML (la factura) de su estado de cuenta.

## 0.1.3

- Un XML con contraseña dentro de un ZIP se intenta abrir con tus RFC, en mayúsculas y en minúsculas (así manda Telcel sus facturas). Abre el cifrado de siempre (ZipCrypto) y el AES de WinZip (con `pyzipper`).
- Si no abre, avisa una sola vez por carpeta del correo («bájala y déjala en «Por importar»»). En el historial no avisa: lo dice en el resumen, con cuántos correos de cada carpeta.

## 0.1.2

- El registro ya no se llena con los detalles internos de la letra de cada PDF (unos 45 renglones por factura).
- Al detenerlo, Home Assistant ya no lo marca como «error».

## 0.1.1

- La carpeta de cada dueño en Nextcloud (por ejemplo `Whole Ca - Facturas`) nunca se crea sola. Si no la encuentra (se dejó de compartir con el usuario del add-on o cambió de nombre), no guarda nada, te avisa (una vez al día, con las carpetas que sí ve ese usuario) y espera: los correos se quedan en el buzón y no se pierde nada. Antes la habría creado como carpeta privada del usuario del add-on, donde nadie ve las facturas.
- Avisa si Nextcloud rechaza la contraseña (de inmediato), y si Nextcloud, un buzón o una carpeta del correo fallan desde hace más de 12 horas (en horario, una vez al día). Cuando se arregla, avisa que ya está.
- Una factura que el SAT confirma justo cuando Nextcloud falla ya no se pierde: se reintenta a la hora.
- Si un botón ✅/🚫 no se pudo completar (Nextcloud no respondió), contesta «No pude hacerlo ahora» y se puede volver a apretar; antes esa pregunta se perdía.
- El historial espera a la primera vuelta que sí trabaja.
- `probar-facturas` dice también si encuentra las carpetas en Nextcloud.

## 0.1.0

Primera versión.

- Lee en solo lectura los buzones configurados (todas las carpetas o una lista) y toma los CFDI 4.0 y 3.3 que lleguen en XML, sueltos o dentro de un ZIP.
- Los reparte por RFC (empresa o personal, recibidas o emitidas) en Nextcloud, una carpeta por año, con el XML original, un PDF propio generado del XML y una tabla de Excel por año (con hoja «Emisores» en las recibidas).
- Confirma cada factura en el servicio público de consulta del SAT; reintenta cada hora las que todavía no aparecen y avisa si a los días configurados siguen sin aparecer. Una vez al mes vuelve a consultar las del año y avisa si alguna se canceló.
- La primera factura de un emisor nuevo (o de uno en la lista 69-B, o marcado como no reconocido) se queda en «Por revisar» y avisa por Telegram con botones ✅/🚫; también se aprueba moviendo los archivos a mano.
- Carpeta «Por importar» para XML o ZIP bajados de Mercado Libre o del SAT.
- Historial de un solo uso, sin un aviso por factura y con un resumen al final.
- Aviso de correos con adjuntos peligrosos.
- Lectura segura: defusedxml, límites de tamaño, ZIP en memoria, nombres limpios, tabla sin fórmulas, avisos en texto plano.
- Modos `simular`, `probar-facturas` y `probar-avisos`.
