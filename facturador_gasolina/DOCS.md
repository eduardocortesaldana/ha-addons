# Facturador de gasolina

Factura tus tickets de gasolina desde Telegram. Le mandas la foto del ticket a un bot, y el
add-on entra al portal de la gasolinera, revisa los datos y da «Enviar». Por ahora factura en
**Grupo GAL** y está preparado para sumar otras cadenas.

## Antes de instalar

1. **Un bot nuevo de Telegram.** Habla con @BotFather → `/newbot` y copia el token. Tiene que ser
   un bot nuevo: si usas el mismo token que la integración de Telegram de Home Assistant, los dos
   se pelean por los mensajes.
2. **Tu acceso al portal de la gasolinera.** En GAL se entra solo con tu RFC, sin contraseña (la
   barra de arriba: «ESCRIBE TU RFC» y «ACEPTAR»). Tus datos fiscales y tu correo ya deben estar
   registrados en el portal.
3. **API key de Anthropic (opcional, recomendada).** Con un ticket arrugado, el QR no siempre se
   deja leer. Con la API key, el add-on lee el código y el total impresos con Claude (Haiku cuesta
   centavos al mes) y además revisa el total antes de enviar.

## Instalar

1. Copia la carpeta `facturador_gasolina` a la raíz de tu repositorio de add-ons y súbela.
2. En Home Assistant: **Configuración → Complementos → Tienda → ⋮ → Buscar actualizaciones**,
   abre «Facturador de gasolina» e instálalo.

La primera instalación arma la imagen en tu equipo (incluye Chromium) y tarda varios minutos.
Para que solo la descargue, ve «Imagen ya armada» abajo.

## Configurar

```yaml
telegram_token: "123456:ABC..."
telegram_chat_ids: []            # lo llenas en el primer uso
anthropic_api_key: "sk-ant-..."  # opcional
modelo_vision: claude-haiku-5-5
modo_prueba: true
enviar_capturas: true
cuentas:
  - cadena: gal
    usuario: TU_RFC
    contrasena: ""               # GAL entra solo con el RFC; solo para portales que la pidan
    rfc: TU_RFC
    siic_predeterminado: ""      # opcional: estación (SIIC) para cuando escribes el código a mano
```

## Primer uso: calibrar en modo prueba

1. Inicia el add-on y mándale `/start` a tu bot. Te contesta con tu chat id: ponlo en
   «Chats permitidos» y reinicia el add-on.
2. Mándale la foto de un ticket reciente. En modo prueba entra al portal, llega hasta el botón que
   timbra («Facturar» en GAL), revisa tu RFC, el total y que en la lista solo esté ese ticket, y
   **no le da**. Contesta 🧪 con lo que vio (RFC, TOTAL IMPORTE y a qué correo iría la factura) y te
   manda las capturas de cada paso.
3. Si en las capturas se ven tus datos y el botón «Enviar», apaga «Modo prueba» y reinicia.
   Desde ese momento factura de verdad.
4. Si se atora (❌ «No llegué a la pantalla con el botón Enviar»), las capturas muestran dónde.
   También quedan en `/addon_configs/…_facturador_gasolina/capturas/` (PNG y HTML de cada paso;
   se borran a los 30 días). Con el HTML de ese paso se ajustan los campos y botones en
   `app/cadenas/gal.py`.

## Cómo factura en Grupo GAL

1. Abre el link del ticket e inicia sesión solo con tu RFC («ESCRIBE TU RFC» → «ACEPTAR», con
   «Recordarme»).
2. El portal muestra tus datos y el ticket en «Datos a facturar» con su TOTAL IMPORTE. Si no viene,
   escribe el código y da «Calcular».
3. «Facturar» abre la ventana «Para finalizar complete el siguiente formulario». Su «Aceptar» timbra la
   factura y la manda a los correos marcados en «Enviar Facturas». Solo se da ese «Aceptar»; si la
   ventana no sale, no da ningún otro y avisa ⚠️.

## Qué revisa antes de facturar

- Que en la lista para facturar esté solo ese ticket (si hay otros, saldrían en la misma factura).
- Que en la pantalla aparezca tu RFC.
- Que el TOTAL IMPORTE del portal sea el total del ticket, si se leyó con visión. Si no cuadra, no
  factura; si sabes que está bien, usa `/forzar <código>`.
- Que ese ticket no se haya facturado ya (lleva un registro propio).

## Uso diario

- Manda la foto del ticket. Si el QR no se lee, mándala como archivo o configura la API key.
- También acepta el link del QR o el código escrito (si quieres, código y SIIC separados por un espacio).
- `/ultimos`: últimos tickets y cómo quedaron. `/forzar <código>`: reintenta sin revisar el total.

Respuestas: ✅ facturado · 🧪 modo prueba · ⛔ no envió (dice por qué) · ⚠️ dio «Enviar» pero no vio
confirmación, revisa tu correo antes de reintentar · ❌ error · 🔁 ya estaba facturado.

El aviso normal es solo texto. Las capturas solo llegan cuando algo no terminó en factura y
«Mandar capturas por Telegram» está activo.

## Dónde queda la factura

El portal la manda al correo que registraste. Si tienes un flujo que archiva las facturas que
llegan al correo, ahí debe caer; revísalo con la primera factura real.

## Agregar otra cadena

1. Copia `app/cadenas/gal.py` como `app/cadenas/<cadena>.py` y ajusta el portal, `reconoce()` y el flujo.
2. Regístrala en `app/cadenas/__init__.py`.
3. En `config.yaml` cambia el schema a `cadena: list(gal|<cadena>)`, sube la versión y agrega la cuenta.

Las pruebas usan un portal simulado y no tocan el real:
`pip install -r requirements.txt pytest && playwright install chromium && pytest tests`

## Imagen ya armada (opcional)

El workflow `.github/workflows/facturador-gasolina.yml` arma la imagen en GitHub y la publica en
`ghcr.io/<tu-usuario>/facturador-gasolina-amd64` cada vez que cambias esta carpeta. Después:

1. En GitHub: tu perfil → Packages → `facturador-gasolina-amd64` → Package settings → Change
   visibility → Public.
2. En `config.yaml`, descomenta la línea `image:` con tu usuario y sube la versión.

Home Assistant descargará la imagen en vez de armarla. Si ves la actualización antes de que GitHub
termine de armarla (unos minutos), espera y reintenta.

## Privacidad

- La contraseña y los tokens viven en la configuración del add-on, no en el repositorio.
- La sesión del portal (cookies) se guarda en `/data` del add-on.
- El add-on no abre puertos: el bot solo hace conexiones hacia fuera.
