# Cambios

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
