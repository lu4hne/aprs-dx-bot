import html
import logging
import time
from typing import Awaitable, Callable, Optional
from urllib.parse import quote

from telegram import BotCommand, Update
from telegram.constants import ParseMode
from telegram.error import Forbidden, TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

from . import __version__
from .aprs_client import AprsIsClient, DxAlertPayload
from .aprs_parser import normalize_callsign
from .config import Settings
from .db import Database
from .geo import compass_label, is_valid_coords

logger = logging.getLogger(__name__)


def _parse_float_arg(raw: str) -> Optional[float]:
    try:
        return float(raw.strip().replace(",", "."))
    except ValueError:
        return None


def format_dx_alert(alert: DxAlertPayload) -> str:
    node = html.escape(alert.node_call)
    station = html.escape(alert.station_call)
    header_icon = "🛰️" if alert.is_satellite else "📡"
    dx_type = "SATÉLITE RF" if alert.is_satellite else "DX RF"

    if alert.is_direct:
        rx_text = "DIRECTO RF (0 saltos)"
    else:
        via = html.escape(", ".join(alert.via_digis)) if alert.via_digis else "digipeater"
        rx_text = f"Vía RF ({via})"

    role_label = "IGate" if alert.role == "IGATE" else "Digipeater"
    aprs_url = f"https://aprs.fi/#!call={quote(alert.station_call)}"

    lines = [
        f"{header_icon} <b>{dx_type} en <code>{node}</code></b> ({role_label})",
        f"📻 <b>Estación:</b> <code>{station}</code>",
        f"📏 <b>Distancia:</b> <b>{alert.distance_km:.1f} km</b> — Azimut: <b>{alert.bearing_deg:.0f}° ({alert.compass})</b>",
        f"🛣️ <b>Recepción:</b> {rx_text}",
    ]
    if alert.comment:
        lines.append(f"💬 <b>Comentario:</b> {html.escape(alert.comment)}")
    lines.append(f"🗺️ <a href=\"{aprs_url}\">Ver estación en aprs.fi</a>")
    return "\n".join(lines)


class TelegramDxBot:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        on_subscriptions_changed: Callable[[], Awaitable[None]],
    ) -> None:
        self.settings = settings
        self.db = db
        self.on_subscriptions_changed = on_subscriptions_changed
        self.aprs_client: Optional[AprsIsClient] = None

        self.app = Application.builder().token(settings.telegram_bot_token).build()
        self._register_handlers()

    def attach_aprs_client(self, client: AprsIsClient) -> None:
        self.aprs_client = client

    def _register_handlers(self) -> None:
        self.app.add_handler(CommandHandler(["start", "help", "ayuda"], self.cmd_help))
        self.app.add_handler(CommandHandler(["follow", "seguir"], self.cmd_follow))
        self.app.add_handler(CommandHandler(["unfollow", "dejar"], self.cmd_unfollow))
        self.app.add_handler(CommandHandler(["distance", "distancia"], self.cmd_distance))
        self.app.add_handler(CommandHandler(["mode", "modo"], self.cmd_mode))
        self.app.add_handler(CommandHandler(["cooldown", "silencio"], self.cmd_cooldown))
        self.app.add_handler(CommandHandler("qth", self.cmd_qth))
        self.app.add_handler(CommandHandler(["nodes", "misnodos"], self.cmd_list))
        self.app.add_handler(CommandHandler("top", self.cmd_top))
        self.app.add_handler(CommandHandler(["status", "estado"], self.cmd_status))

    async def configure_menu(self) -> None:
        commands = [
            BotCommand("follow", "Follow an RF node: /follow LU4HNE-10 100 [direct]"),
            BotCommand("nodes", "List monitored nodes in this chat"),
            BotCommand("distance", "Set min km: /distance LU4HNE-10 150"),
            BotCommand("mode", "Set RF filter: /mode LU4HNE-10 direct|all"),
            BotCommand("cooldown", "Set anti-spam cooldown (min)"),
            BotCommand("qth", "Set manual node coordinates"),
            BotCommand("top", "Top RF DX stations heard (e.g. /top 24)"),
            BotCommand("unfollow", "Stop following a node"),
            BotCommand("status", "Show APRS-IS connection status"),
            BotCommand("help", "Show help and examples"),
        ]
        await self.app.bot.set_my_commands(commands)

    async def send_dx_alert(self, alert: DxAlertPayload) -> None:
        text = format_dx_alert(alert)
        try:
            await self.app.bot.send_message(
                chat_id=alert.chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
        except Forbidden:
            logger.warning("Bot bloqueado o expulsado del chat %s.", alert.chat_id)
        except TelegramError as exc:
            logger.error("Error Telegram enviando a %s: %s", alert.chat_id, exc)

    # --- Handlers de comandos ---

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        msg = (
            "📡 <b>APRS RF DX Bot</b>\n"
            "Te avisa en tiempo real cuando tu nodo (IGate o Digipeater — de cualquier marca o software) "
            "recibe por <b>RF</b> una estación lejana.\n\n"
            "<b>Comandos principales:</b>\n"
            "• <code>/follow LU4HNE-10 100</code> — Avisa estaciones RF a más de 100 km\n"
            "• <code>/follow LU9HPO-10 80 direct</code> — Solo RF directo (0 saltos de digipeater)\n"
            "• <code>/distance LU4HNE-10 150</code> — Cambia el umbral en km\n"
            "• <code>/mode LU4HNE-10 direct</code> (o <code>all</code>) — Solo directo o incluir digis\n"
            "• <code>/cooldown LU4HNE-10 30</code> — Minutos mínimos entre alertas de la misma estación\n"
            "• <code>/qth LU4HNE-10 -31.4201 -64.1888</code> — Fijar QTH manual si el nodo no baliza\n"
            "• <code>/nodes</code> — Listar nodos activos en este chat\n"
            "• <code>/top 24</code> — Ranking de estaciones más lejanas (últimas 24 h)\n"
            "• <code>/unfollow LU4HNE-10</code> — Quitar un nodo\n"
            "• <code>/status</code> — Estado del servidor APRS-IS\n\n"
            "💡 <i>Funciona tanto en chat privado como agregado a un grupo de Telegram.</i>"
        )
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML)

    async def cmd_follow(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        args = context.args or []
        if len(args) < 1:
            await update.message.reply_text(
                "Uso: <code>/follow NODE [KM] [direct]</code>\n"
                "Ejemplo: <code>/follow LU4HNE-10 100</code> o <code>/follow LU9HPO-10 80 direct</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        node = normalize_callsign(args[0])
        if not node:
            await update.message.reply_text(
                "⚠️ Indicativo inválido. Ejemplo válido: <code>LU4HNE-10</code> o <code>LU9HPO-10</code>.",
                parse_mode=ParseMode.HTML,
            )
            return

        dist_km = self.settings.default_distance_km
        direct_only = False

        for extra in args[1:]:
            low = extra.strip().lower()
            if low in ("directo", "direct", "0", "rf"):
                direct_only = True
            elif low in ("todos", "all", "digi"):
                direct_only = False
            else:
                val = _parse_float_arg(extra)
                if val is None or val < 1.0 or val > 5000.0:
                    await update.message.reply_text(
                        "⚠️ Distancia inválida. Indicá un valor entre 1 y 5000 km (ej: <code>100</code>).",
                        parse_mode=ParseMode.HTML,
                    )
                    return
                dist_km = val

        self.db.upsert_subscription(
            chat_id=update.effective_chat.id,
            node_call=node,
            min_distance_km=dist_km,
            direct_only=direct_only,
            cooldown_min=self.settings.default_cooldown_min,
        )
        await self.on_subscriptions_changed()

        pos = self.db.get_node_position(node)
        modo_str = "Solo RF directo (0 saltos)" if direct_only else "Todo RF (directo + digipeaters)"
        if pos:
            qth_str = f"📍 QTH conocido ({pos.source}): <code>{pos.lat:.4f}, {pos.lon:.4f}</code>"
        else:
            qth_str = (
                f"⏳ Aún sin QTH: se aprenderá automáticamente con la próxima baliza de <code>{node}</code>, "
                f"o podés cargarlo ya con <code>/qth {node} LAT LON</code>."
            )

        await update.message.reply_text(
            f"✅ Siguiendo a <b><code>{node}</code></b>\n"
            f"📏 Umbral: <b>&gt;= {dist_km:.0f} km</b>\n"
            f"🛣️ Modo: <b>{modo_str}</b>\n"
            f"🔕 Cooldown: <b>{self.settings.default_cooldown_min} min</b>\n"
            f"{qth_str}",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_unfollow(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        args = context.args or []
        if len(args) != 1:
            await update.message.reply_text("Uso: <code>/unfollow NODE</code>", parse_mode=ParseMode.HTML)
            return
        node = normalize_callsign(args[0])
        if not node:
            await update.message.reply_text("⚠️ Indicativo inválido.")
            return

        removed = self.db.delete_subscription(update.effective_chat.id, node)
        await self.on_subscriptions_changed()
        if removed:
            await update.message.reply_text(
                f"🗑️ Dejaste de recibir alertas de <code>{node}</code>.",
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                f"ℹ️ Este chat no estaba siguiendo a <code>{node}</code>.",
                parse_mode=ParseMode.HTML,
            )

    async def cmd_distance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        args = context.args or []
        if len(args) != 2:
            await update.message.reply_text(
                "Uso: <code>/distance NODE KM</code> (ej: <code>/distance LU4HNE-10 150</code>)",
                parse_mode=ParseMode.HTML,
            )
            return
        node = normalize_callsign(args[0])
        dist = _parse_float_arg(args[1])
        if not node or dist is None or dist < 1.0 or dist > 5000.0:
            await update.message.reply_text("⚠️ Revisá el indicativo y la distancia (1 a 5000 km).")
            return

        if self.db.update_distance(update.effective_chat.id, node, dist):
            await update.message.reply_text(
                f"✅ Distancia mínima para <code>{node}</code> actualizada a <b>{dist:.0f} km</b>.",
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                f"ℹ️ Primero agregá el nodo con <code>/follow {node} {dist:.0f}</code>.",
                parse_mode=ParseMode.HTML,
            )

    async def cmd_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        args = context.args or []
        if len(args) != 2 or args[1].lower() not in ("direct", "all", "directo", "todos"):
            await update.message.reply_text(
                "Uso: <code>/mode NODE direct</code> o <code>/mode NODE all</code>",
                parse_mode=ParseMode.HTML,
            )
            return
        node = normalize_callsign(args[0])
        if not node:
            await update.message.reply_text("⚠️ Indicativo inválido.")
            return
        direct_only = args[1].lower() in ("direct", "directo")
        if self.db.update_direct_only(update.effective_chat.id, node, direct_only):
            lbl = "Solo RF directo (0 saltos)" if direct_only else "Todo RF (directo + digipeaters)"
            await update.message.reply_text(
                f"✅ Modo de <code>{node}</code> cambiado a: <b>{lbl}</b>.",
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                f"ℹ️ Este chat no sigue a <code>{node}</code>. Usá <code>/follow {node}</code>.",
                parse_mode=ParseMode.HTML,
            )

    async def cmd_cooldown(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        args = context.args or []
        if len(args) != 2:
            await update.message.reply_text(
                "Uso: <code>/cooldown NODE MINUTES</code> (ej: <code>/cooldown LU4HNE-10 60</code>)",
                parse_mode=ParseMode.HTML,
            )
            return
        node = normalize_callsign(args[0])
        mins = _parse_float_arg(args[1])
        if not node or mins is None or mins < 1 or mins > 1440:
            await update.message.reply_text("⚠️ Indicá un valor entre 1 y 1440 minutos.")
            return
        mins_int = int(mins)
        if self.db.update_cooldown(update.effective_chat.id, node, mins_int):
            await update.message.reply_text(
                f"✅ Enfriamiento anti-spam para <code>{node}</code>: <b>{mins_int} min</b> por estación.",
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                f"ℹ️ Este chat no sigue a <code>{node}</code>.",
                parse_mode=ParseMode.HTML,
            )

    async def cmd_qth(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        args = context.args or []
        if len(args) != 3:
            await update.message.reply_text(
                "Uso: <code>/qth NODO LAT LON</code>\n"
                "Ejemplo: <code>/qth LU9HPO-10 -31.4201 -64.1888</code>",
                parse_mode=ParseMode.HTML,
            )
            return
        node = normalize_callsign(args[0])
        lat = _parse_float_arg(args[1])
        lon = _parse_float_arg(args[2])
        if not node or lat is None or lon is None or not is_valid_coords(lat, lon):
            await update.message.reply_text(
                "⚠️ Coordenadas inválidas. Usá grados decimales (Sur y Oeste con signo negativo).",
                parse_mode=ParseMode.HTML,
            )
            return
        self.db.set_node_position(node, lat, lon, source="manual")
        await update.message.reply_text(
            f"📍 QTH manual guardado para <code>{node}</code>: <code>{lat:.4f}, {lon:.4f}</code>.",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        subs = self.db.get_chat_subscriptions(update.effective_chat.id)
        if not subs:
            await update.message.reply_text(
                "📭 Todavía no seguís ningún nodo en este chat.\n"
                "Probá con: <code>/follow LU4HNE-10 100</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        lines = ["📋 <b>Nodos monitoreados en este chat:</b>\n"]
        for s in subs:
            pos = self.db.get_node_position(s.node_call)
            qth_txt = f"{pos.lat:.3f}, {pos.lon:.3f} ({pos.source})" if pos else "sin QTH aún"
            modo = "Directo" if s.direct_only else "Todo RF"
            lines.append(
                f"• <b><code>{s.node_call}</code></b> — ≥ <b>{s.min_distance_km:.0f} km</b> | "
                f"{modo} | {s.cooldown_min}m\n"
                f"  <i>QTH: {qth_txt}</i>"
            )
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)

    async def cmd_top(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        hours = 24
        if context.args:
            val = _parse_float_arg(context.args[0])
            if val is not None and 1 <= val <= 720:
                hours = int(val)

        subs = self.db.get_chat_subscriptions(update.effective_chat.id)
        if not subs:
            await update.message.reply_text("📭 Agregá al menos un nodo primero con <code>/follow</code>.", parse_mode=ParseMode.HTML)
            return

        records = self.db.get_top_dx([s.node_call for s in subs], hours=hours, limit=10)
        if not records:
            await update.message.reply_text(
                f"📡 Sin registros DX RF (&gt;10 km) en las últimas {hours} h para tus nodos."
            )
            return

        lines = [f"🏆 <b>Top DX RF (últimas {hours} h):</b>\n"]
        for i, rec in enumerate(records, start=1):
            icon = "🛰️" if rec.is_satellite else ("📡" if rec.is_direct else "🔁")
            comp = compass_label(rec.bearing_deg)
            lines.append(
                f"{i}. {icon} <code>{html.escape(rec.station_call)}</code> → "
                f"<b>{rec.distance_km:.1f} km</b> ({rec.bearing_deg:.0f}° {comp}) "
                f"en <code>{html.escape(rec.node_call)}</code>"
            )
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        subs_cnt, nodes_cnt, chats_cnt = self.db.get_stats()
        if self.aprs_client and self.aprs_client.connected:
            uptime_min = int((time.time() - (self.aprs_client.connected_since or time.time())) // 60)
            st = f"🟢 Conectado ({uptime_min} min)"
            pkts = self.aprs_client.packets_seen
            alerts = self.aprs_client.alerts_dispatched
            banner = html.escape(self.aprs_client.server_banner or self.settings.aprs_is_host)
        else:
            st = "🟠 Reconectando..."
            pkts = self.aprs_client.packets_seen if self.aprs_client else 0
            alerts = self.aprs_client.alerts_dispatched if self.aprs_client else 0
            banner = html.escape(self.settings.aprs_is_host)

        await update.message.reply_text(
            f"⚙️ <b>APRS RF DX Bot v{__version__}</b>\n"
            f"• <b>APRS-IS:</b> {st}\n"
            f"• <b>Servidor:</b> <code>{banner}</code>\n"
            f"• <b>Nodos activos:</b> {nodes_cnt} ({subs_cnt} suscripciones en {chats_cnt} chats)\n"
            f"• <b>Tramas procesadas:</b> {pkts} | <b>Alertas enviadas:</b> {alerts}",
            parse_mode=ParseMode.HTML,
        )
