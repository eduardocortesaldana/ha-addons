"""Bot de Telegram: recibe la foto, el link o el código y contesta con el resultado."""
from __future__ import annotations

import logging

from telegram import InputMediaDocument, Message, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from . import extractor
from .modelos import Resultado, Ticket
from .servicio import Servicio

log = logging.getLogger(__name__)

AYUDA = (
    "Mándame la foto del ticket de gasolina y lo facturo. También sirve el link del QR "
    "o el código de facturación escrito.\n\n"
    "/ultimos: los últimos tickets y cómo quedaron\n"
    "/forzar <código>: reintenta sin revisar el total"
)
ICONOS = {
    "facturado": "✅",
    "prueba_ok": "🧪",
    "rechazado": "⛔",
    "revisar": "⚠️",
    "error": "❌",
    "duplicado": "🔁",
}
MAX_CAPTURAS = 8


def texto_resultado(cadena: str, ticket: Ticket, res: Resultado, notas: list[str]) -> str:
    lineas = [f"{ICONOS.get(res.estado, '•')} {cadena} · {ticket.resumen()}", res.mensaje]
    if res.uuid:
        lineas.append(f"UUID: {res.uuid}")
    if res.estado == "facturado":
        lineas.append("La factura llega al correo que registraste en el portal.")
    elif res.estado == "prueba_ok":
        lineas.append("Si las capturas se ven bien, apaga «Modo prueba» y reinicia el add-on.")
    lineas.extend(notas)
    return "\n".join(linea for linea in lineas if linea)


class Bot:
    def __init__(self, servicio: Servicio) -> None:
        self.servicio = servicio
        self.cfg = servicio.cfg

    def construir(self) -> Application:
        app = Application.builder().token(self.cfg.telegram_token).build()
        app.add_handler(CommandHandler(["start", "ayuda", "help"], self.inicio))
        app.add_handler(CommandHandler("ultimos", self.ultimos))
        app.add_handler(CommandHandler("forzar", self.forzar))
        app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, self.foto))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.texto))
        app.add_error_handler(self.error)
        return app

    def _permitido(self, update: Update) -> bool:
        chat = update.effective_chat
        if chat is not None and chat.id in self.cfg.telegram_chat_ids:
            return True
        log.warning("Ignoré un mensaje de un chat no permitido: %s", chat.id if chat else "?")
        return False

    # ------------------------------------------------------------------ comandos

    async def inicio(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        mensaje = update.effective_message
        if not self._permitido(update):
            if not self.cfg.telegram_chat_ids and update.effective_chat is not None:
                await mensaje.reply_text(
                    f"Tu chat id es {update.effective_chat.id}. Ponlo en «Chats permitidos» "
                    "en la configuración del add-on y reinícialo."
                )
            return
        aviso = "🧪 Modo prueba: llego hasta «Enviar» sin darle.\n\n" if self.cfg.modo_prueba else ""
        await mensaje.reply_text(aviso + AYUDA)

    async def ultimos(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._permitido(update):
            return
        filas = self.servicio.registro.ultimos(10)
        if not filas:
            await update.effective_message.reply_text("Todavía no hay tickets.")
            return
        lineas = []
        for fila in filas:
            total = f" · ${fila['total']:,.2f}" if fila["total"] is not None else ""
            fecha = fila["actualizado"][:16].replace("T", " ")
            lineas.append(f"{ICONOS.get(fila['estado'], '•')} {fecha} · {fila['cadena']} · {fila['codigo']}{total}")
        await update.effective_message.reply_text("\n".join(lineas))

    async def forzar(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._permitido(update):
            return
        mensaje = update.effective_message
        ticket = extractor.desde_texto(" ".join(context.args or []))
        if ticket is None:
            await mensaje.reply_text("Uso: /forzar <código de facturación>")
            return
        cadena = None
        previo = self.servicio.registro.buscar_codigo(ticket.codigo)
        if previo is not None:
            cadena = previo["cadena"]
            ticket.siic = ticket.siic or previo["siic"]
            ticket.total = previo["total"]
            ticket.fecha = previo["fecha_ticket"]
        aviso = await mensaje.reply_text("🧾 Reintentando sin revisar el total…")
        await self._procesar(mensaje, aviso, ticket, [], verificar_total=False, cadena=cadena)

    # ------------------------------------------------------------------ mensajes

    async def foto(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._permitido(update):
            return
        mensaje = update.effective_message
        aviso = await mensaje.reply_text("🧾 Leyendo el ticket…")
        objeto = mensaje.photo[-1] if mensaje.photo else mensaje.document
        archivo = await objeto.get_file()
        datos = bytes(await archivo.download_as_bytearray())
        ticket, notas = await extractor.desde_imagen(datos, self.cfg.anthropic_api_key, self.cfg.modelo_vision)
        if ticket is None:
            pista = "" if self.cfg.anthropic_api_key else (
                " Si configuras la API key de Anthropic, también leo el código impreso."
            )
            await aviso.edit_text("\n".join([
                "No pude leer el código de facturación. Mándame el código escrito o el link del QR, "
                "o manda la foto como archivo para que Telegram no la comprima." + pista,
                *notas,
            ]))
            return
        await self._procesar(mensaje, aviso, ticket, notas)

    async def texto(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._permitido(update):
            return
        mensaje = update.effective_message
        ticket = extractor.desde_texto(mensaje.text or "")
        if ticket is None:
            await mensaje.reply_text(AYUDA)
            return
        aviso = await mensaje.reply_text("🧾 Recibido…")
        await self._procesar(mensaje, aviso, ticket, [])

    async def _procesar(
        self,
        mensaje: Message,
        aviso: Message,
        ticket: Ticket,
        notas: list[str],
        *,
        verificar_total: bool = True,
        cadena: str | None = None,
    ) -> None:
        await aviso.edit_text(f"🧾 {ticket.resumen()}: facturando…")
        nombre, res = await self.servicio.facturar(ticket, verificar_total=verificar_total, cadena=cadena)
        await aviso.edit_text(texto_resultado(nombre, ticket, res, notas))
        # El aviso normal es solo texto; las capturas solo cuando algo no terminó en factura
        if self.cfg.enviar_capturas and res.capturas and res.estado not in ("facturado", "duplicado"):
            await self._mandar_capturas(mensaje, res)

    async def _mandar_capturas(self, mensaje: Message, res: Resultado) -> None:
        archivos = [p for p in res.capturas if p.exists()][-MAX_CAPTURAS:]
        try:
            if len(archivos) == 1:
                await mensaje.reply_document(archivos[0].read_bytes(), filename=archivos[0].name)
            elif archivos:
                await mensaje.reply_media_group(
                    [InputMediaDocument(p.read_bytes(), filename=p.name) for p in archivos]
                )
        except Exception as e:  # noqa: BLE001
            log.warning("No pude mandar las capturas: %s", e)

    async def error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("Error atendiendo un mensaje", exc_info=context.error)
        if isinstance(update, Update) and update.effective_message and self._permitido(update):
            await update.effective_message.reply_text(f"❌ Algo falló: {context.error}")
