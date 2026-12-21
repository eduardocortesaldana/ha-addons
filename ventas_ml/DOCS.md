# Ventas Mercado Libre

Te avisa por Telegram cada venta nueva de Mercado Libre y deja su etiqueta de envío en la carpeta «Imprimir» de Nextcloud. Ahí la recoge el add-on **Impresión**, que te manda su tarjeta: aprietas «🖨️ Imprimir» y sale en la impresora de la casa.

El add-on no expone nada: no abre puertos ni tiene página. Cada 2 minutos le pregunta a Mercado Libre por tus ventas recientes (no usa notificaciones de Mercado Libre, que necesitarían una dirección pública), avisa por la integración de Telegram de Home Assistant y deja la etiqueta en Nextcloud.

## Qué te llega

Cuando entra una venta pagada:

```
🛒 Venta nueva en Mercado Libre
• Kit 3 Filtros Polipropileno 5 Micras Purikor 2.5x10 Blanco × 1 (SKU PRKPP2.5X10X5-3PK)
Comprador: Ana Ruiz
Total: $159.00
Despacha a más tardar: mar 22 dic
Venta #2000000000000001

🏷️ Su etiqueta te llega aquí, con su tarjeta para imprimirla, en cuanto Mercado Libre la libere.
```

- **La etiqueta:** en cuanto Mercado Libre la libera, el add-on la baja en PDF y la deja en «Imprimir» con un nombre como `ML Kit 3 Filtros Polipropileno 5 x1 - Ana Ruiz - 40000000001 [horizontal doble cara].pdf`. En unos 20 segundos te llega la tarjeta de Impresión ya marcada en **horizontal y doble cara** (lo de los corchetes): revisa y aprieta «Imprimir». Al imprimirse, Impresión la pasa a `Imprimir/Impresos` con la fecha.
- Algunas etiquetas Mercado Libre las libera hasta el día de despacho: el aviso llega al vender y la tarjeta cuando la etiqueta ya existe.
- **Un carrito** (varios productos con un solo envío) es un solo aviso y una sola etiqueta.
- **Si la venta se cancela** después del aviso, te llega «❌ Se canceló una venta de Mercado Libre». Si ya te había mandado la etiqueta, te lo dice para que no la imprimas (o la tires).
- **Si ya la imprimiste desde Mercado Libre** antes de que el add-on la bajara, no la vuelve a mandar.
- Una venta de **Full** o sin envío de Mercado Libre trae su aviso, pero no etiqueta.
- El aviso de venta nueva (y el de cancelada) suena; lo demás llega sin sonido. Con `sonido` apagado, todo llega sin sonido.

La primera vez que trabaja solo toma nota de las ventas que ya había (sin avisar ni mandar etiquetas): avisa de las que lleguen después. Una etiqueta que ya estaba pendiente al instalarlo, imprímela desde Mercado Libre.

## Antes de instalar

### 1. La app en Mercado Libre

Mercado Libre pide una «aplicación» para dejar que un programa lea tus ventas. Se crea una vez en el portal de desarrolladores (developers.mercadolibre.com.mx), **con la cuenta de la tienda**: la primera vez te pide **vincular** esa cuenta y luego aparece el formulario para crear la aplicación. Tiene que ser una app de Mercado Libre, no de Mercado Pago (desde el 30 de agosto de 2026 van separadas).

1. **Información básica:** nombre y nombre corto (el corto solo con letras, números y guiones), una descripción, propósito «Negocios», de 1 a 10 usuarios, uso previsto «Gestionar ventas», qué hará la app, una página pública que la presente (este repositorio sirve) y un logo PNG.
2. **Redirect URI:** una dirección `https://` tuya, por ejemplo `https://tu-dominio.com/ml`. No tiene que existir: solo sirve para que, al autorizar, el código aparezca en la barra del navegador. Pon la misma en `ml_redirect_uri`.
3. **Flujos OAuth:** Authorization Code y **Refresh Token** (sin Refresh Token, la autorización dura solo 6 horas). Client Credentials no hace falta.
4. **Requiere PKCE:** actívalo y deja `ml_pkce` encendido.
5. **Negocios:** Mercado Libre.
6. **Permisos:** «Venta y envíos de un producto» en **Lectura**; lo demás, «Sin acceso» («Usuarios» viene fijo).
7. **Tópicos y notificaciones:** ninguno, y la dirección de notificaciones vacía. El add-on no los usa.
8. Acepta los términos y da **Solicitar validación**. Mercado Libre revisa la app: si la aprueba, aparece habilitada en el portal con su **App ID** (va en `ml_app_id`) y su **clave secreta** (va en `ml_clave_secreta`); si la rechaza, avisa por correo.

### 2. Nextcloud

Como con Impresión, un usuario solo para este add-on:

1. Crea el usuario `ventas` (o el nombre que quieras).
2. Como tú, comparte con él la carpeta **«Imprimir»** (la misma que revisa Impresión) con permiso de editar.
3. Como `ventas`, genera una contraseña de aplicación (Ajustes personales → Seguridad).

Sin Nextcloud (`nc_url` vacío), el add-on solo avisa las ventas.

### 3. Telegram

En `telegram_chat` pon tu chat privado con el bot de Home Assistant: el mismo que va primero en `telegram_chats` de Impresión. Así el aviso de la venta y la tarjeta de su etiqueta llegan juntos.

## La primera vez

1. Instala el add-on, llena las opciones y arráncalo en **`simular`** (como viene).
2. Te llega por Telegram la **liga para autorizar** (también queda en el registro). Ábrela, entra con la cuenta de la tienda y acepta. Mercado Libre te manda a tu dirección de redirección: **copia la dirección completa** de la barra (aunque la página no abra).
3. Pégala en `ml_autorizacion`, guarda y **reinicia el add-on enseguida** (el código caduca en minutos). Te llega «✅ Ventas Mercado Libre quedó conectado a la cuenta …» y la opción se vacía sola.
4. Pon `modo` = **`probar`** y reinicia: te manda a Telegram tus últimas ventas con el estado de cada envío, si ve la carpeta de Nextcloud y si Telegram funciona. Regresa solo a `simular`.
5. En `simular` escribe en el registro qué avisaría y qué etiqueta dejaría, sin mandar nada ni bajar etiquetas. Cuando lo veas bien, pon **`normal`** y reinicia.

Si algún día Mercado Libre deja de aceptar la autorización (la revocaste, cambió la clave o pasó mucho tiempo sin usarse), te llega otra liga: repite los pasos 2 y 3.

## Opciones

| Opción | Qué es |
|---|---|
| `modo` | `simular` (como viene): revisa tus ventas y escribe en el registro qué avisaría y qué etiqueta dejaría, sin mandar nada. `normal`: trabaja. `probar`: manda a Telegram tus últimas ventas y cómo ve Nextcloud, y regresa sola a `simular`. |
| `ml_app_id`, `ml_clave_secreta` | El App ID y la clave secreta de tu app en Mercado Libre. |
| `ml_redirect_uri` | La dirección `https://` de redirección, igual que en la app. |
| `ml_pkce` | Encendido si la app tiene PKCE (recomendado). |
| `ml_autorizacion` | Solo para autorizar: pega aquí la dirección a la que te mandó Mercado Libre y reinicia. Se vacía sola. |
| `telegram_chat` | Tu chat privado con el bot de Home Assistant (o `chat/tema`, o la liga de un tema). Vacío = los avisos solo quedan en el registro. |
| `sonido` | Si el aviso de venta nueva y el de cancelada suenan. |
| `nc_url`, `nc_usuario`, `nc_clave` | Nextcloud, el usuario del add-on y su contraseña de aplicación. Sin `nc_url`, no manda etiquetas. |
| `nc_huella_sha256` | Solo con un certificado propio (autofirmado). Con Let's Encrypt, vacía. |
| `nc_carpeta` | La carpeta compartida, como la ve el usuario del add-on (`Imprimir`). El add-on nunca la crea. |
| `etiqueta_opciones` | Cómo quieres que llegue marcada la tarjeta de Impresión: va entre corchetes en el nombre del archivo. Como viene: `horizontal doble cara`. Se le puede agregar, por ejemplo, `bn`. |
| `revisar_cada_min` | Cada cuántos minutos le pregunta a Mercado Libre. |
| `zona_horaria` | Para la fecha de despacho de los avisos. |

## Si algo falla

- **No llega nada después de autorizar:** pon `probar` y reinicia; el mensaje dice qué ve de Mercado Libre, de Nextcloud y si Telegram funciona.
- **«no pude usar lo que pegaste en ml_autorizacion»:** el código caducó o ya se usó, o pegaste la dirección de una liga anterior. Te llega una liga nueva: úsala y reinicia enseguida.
- **«no encuentro la carpeta «Imprimir»»:** se dejó de compartir con el usuario del add-on. Las etiquetas esperan y se mandan en cuanto vuelva (avisa una vez al día).
- **«no he podido revisar tus ventas»** o **«no he podido dejar etiquetas en Nextcloud»:** avisa si lleva más de media hora fallando, y avisa también cuando se arregla.
- **«no puedo bajar la etiqueta de la venta …»:** Mercado Libre no la entrega; si urge, imprímela desde Mercado Libre. El add-on lo sigue intentando.
- **La etiqueta llega pero la tarjeta no:** revisa que Impresión esté en `normal` y con Nextcloud y su chat configurados.

## Seguridad

- **Solo lee:** del lado de Mercado Libre consulta tu usuario, tus ventas, sus envíos y la etiqueta; no cambia nada en tu cuenta (Mercado Libre solo anota que la etiqueta se descargó). En `simular` no baja etiquetas.
- **Sin puertos ni página.** Los tokens de Mercado Libre se guardan en la memoria del add-on (`/data`, con permiso solo para el add-on) y entran en los respaldos de Home Assistant, como tus otras contraseñas.
- **Nextcloud:** usuario propio con contraseña de aplicación; solo ve si existe «Imprimir» y deja ahí la etiqueta. No crea carpetas, no borra y no sobrescribe.
- **Registro sin datos:** en el registro del add-on van números de orden y de envío, nunca nombres (salvo en `simular`, que escribe el aviso completo que mandaría).
- Corre como un usuario sin privilegios.
