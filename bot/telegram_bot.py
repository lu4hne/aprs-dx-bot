import asyncio
import html
import logging
import time
from typing import Awaitable, Callable, Optional
from urllib.parse import quote

from telegram import BotCommand, Update
from telegram.constants import ParseMode
from telegram.error import Forbidden, NetworkError, TelegramError, TimedOut
from telegram.ext import Application, CommandHandler, ContextTypes
from telegram.request import HTTPXRequest

from . import __version__
from .aprs_client import AprsIsClient, DxAlertPayload
from .aprs_parser import normalize_callsign
from .config import Settings
from .db import Database
from .geo import compass_label, format_distance, is_valid_coords, miles_to_km
from .i18n import normalize_lang, tr

logger = logging.getLogger(__name__)


def _parse_float_arg(raw: str) -> Optional[float]:
    try:
        return float(raw.strip().replace(",", "."))
    except ValueError:
        return None


def _parse_distance_to_km(raw: str, default_units: str) -> Optional[float]:
    """
    Convierte una distancia ingresada por el usuario a kilómetros.
    Soporta sufijos explícitos ('100mi', '150km') o usa la unidad configurada del chat.
    """
    s = raw.strip().lower().replace(",", ".")
    unit = default_units
    if s.endswith("km"):
        unit = "km"
        s = s[:-2].strip()
    elif s.endswith("mi"):
        unit = "mi"
        s = s[:-2].strip()
    elif s.endswith("miles"):
        unit = "mi"
        s = s[:-5].strip()
    elif s.endswith("millas"):
        unit = "mi"
        s = s[:-6].strip()

    val = _parse_float_arg(s)
    if val is None:
        return None
    km = miles_to_km(val) if unit == "mi" else val
    if km < 1.0 or km > 5000.0:
        return None
    return km


def format_dx_alert(alert: DxAlertPayload, lang: str = "en", units: str = "km") -> str:
    node = html.escape(alert.node_call)
    station = html.escape(alert.station_call)
    header_icon = "🛰️" if alert.is_satellite else "📡"
    dx_type = tr(lang, "alert_sat") if alert.is_satellite else tr(lang, "alert_dx")
    comp = compass_label(alert.bearing_deg, lang=lang)
    dist_txt = format_distance(alert.distance_km, units=units, decimals=1)

    if alert.is_direct:
        rx_text = tr(lang, "alert_rx_direct")
    else:
        via = html.escape(", ".join(alert.via_digis)) if alert.via_digis else "digipeater"
        rx_text = tr(lang, "alert_rx_via", via=via)

    role_label = "IGate" if alert.role == "IGATE" else "Digipeater"
    aprs_url = f"https://aprs.fi/#!call={quote(alert.station_call)}"

    lines = [
        f"{header_icon} <b>{dx_type} {tr(lang, 'alert_on')} <code>{node}</code></b> ({role_label})",
        f"📻 <b>{tr(lang, 'alert_station')}:</b> <code>{station}</code>",
        (
            f"📏 <b>{tr(lang, 'alert_distance')}:</b> <b>{dist_txt}</b> — "
            f"{tr(lang, 'alert_bearing')}: <b>{alert.bearing_deg:.0f}° ({comp})</b>"
        ),
        f"🛣️ <b>{tr(lang, 'alert_reception')}:</b> {rx_text}",
    ]
    if alert.comment:
        lines.append(f"💬 <b>{tr(lang, 'alert_comment')}:</b> {html.escape(alert.comment)}")
    lines.append(f"🗺️ <a href=\"{aprs_url}\">{tr(lang, 'alert_link')}</a>")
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

        request = HTTPXRequest(
            connect_timeout=10.0,
            read_timeout=15.0,
            write_timeout=15.0,
            pool_timeout=5.0,
        )
        self.app = Application.builder().token(settings.telegram_bot_token).request(request).build()
        self._register_handlers()
        self.app.add_error_handler(self._on_error)

    def attach_aprs_client(self, client: AprsIsClient) -> None:
        self.aprs_client = client

    def _resolve_lang(self, update: Update) -> str:
        """Obtiene el idioma guardado del chat o lo autodetecta desde Telegram en el primer uso."""
        chat = update.effective_chat
        if chat:
            saved = self.db.get_chat_lang(chat.id)
            if saved:
                return saved
        user = update.effective_user
        detected = normalize_lang(user.language_code if user and user.language_code else "en")
        if chat:
            self.db.set_chat_lang(chat.id, detected)
        return detected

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
        self.app.add_handler(CommandHandler(["units", "unit", "unidades"], self.cmd_units))
        self.app.add_handler(CommandHandler(["lang", "idioma"], self.cmd_lang))
        self.app.add_handler(CommandHandler(["status", "estado"], self.cmd_status))

    async def configure_menu(self) -> None:
        commands = [
            BotCommand("follow", "Follow an RF node: /follow LU4HNE-10 100 [direct]"),
            BotCommand("nodes", "List monitored nodes in this chat"),
            BotCommand("distance", "Set min distance: /distance LU4HNE-10 150"),
            BotCommand("units", "Set distance units: /units km | /units mi"),
            BotCommand("mode", "Set RF filter: /mode LU4HNE-10 direct|all"),
            BotCommand("cooldown", "Set anti-spam cooldown (min)"),
            BotCommand("qth", "Set manual node coordinates"),
            BotCommand("top", "Top RF DX stations heard (e.g. /top 24)"),
            BotCommand("unfollow", "Stop following a node"),
            BotCommand("lang", "Set language: /lang en | /lang es"),
            BotCommand("status", "Show APRS-IS connection status"),
            BotCommand("help", "Show help and examples"),
        ]
        await self.app.bot.set_my_commands(commands)

    async def _on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        err = context.error
        if isinstance(err, (NetworkError, TimedOut)):
            logger.warning("Error de red transitorio con Telegram API: %s", err)
        else:
            logger.error("Error no controlado en handler de Telegram: %s", err, exc_info=err)

    async def send_dx_alert(self, alert: DxAlertPayload) -> bool:
        lang = self.db.get_chat_lang(alert.chat_id) or "en"
        units = self.db.get_chat_units(alert.chat_id)
        text = format_dx_alert(alert, lang=lang, units=units)
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                await self.app.bot.send_message(
                    chat_id=alert.chat_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                return True
            except Forbidden:
                logger.warning("Bot bloqueado o expulsado del chat %s.", alert.chat_id)
                return False
            except (NetworkError, TimedOut) as exc:
                if attempt < max_attempts:
                    delay = 1.5 * attempt
                    logger.warning(
                        "Error de red enviando alerta a %s (intento %d/%d): %s. Reintentando en %.1fs...",
                        alert.chat_id,
                        attempt,
                        max_attempts,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(
                        "No se pudo enviar alerta a %s tras %d intentos por error de red: %s",
                        alert.chat_id,
                        max_attempts,
                        exc,
                    )
                    return False
            except TelegramError as exc:
                logger.error("Error Telegram enviando a %s: %s", alert.chat_id, exc)
                return False
        return False

    # --- Handlers de comandos ---

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        lang = self._resolve_lang(update)
        await update.message.reply_text(tr(lang, "help_text"), parse_mode=ParseMode.HTML)

    async def cmd_lang(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        args = context.args or []
        if len(args) != 1 or args[0].strip().lower() not in ("en", "es", "english", "español", "espanol"):
            lang = self._resolve_lang(update)
            await update.message.reply_text(tr(lang, "lang_usage"), parse_mode=ParseMode.HTML)
            return
        new_lang = normalize_lang(args[0])
        self.db.set_chat_lang(update.effective_chat.id, new_lang)
        await update.message.reply_text(tr(new_lang, "lang_set"), parse_mode=ParseMode.HTML)

    async def cmd_units(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        args = context.args or []
        if len(args) != 1:
            cur = self.db.get_chat_units(update.effective_chat.id)
            unit_name = tr(lang, "unit_mi" if cur == "mi" else "unit_km")
            await update.message.reply_text(
                tr(lang, "units_usage", unit_name=unit_name),
                parse_mode=ParseMode.HTML,
            )
            return

        raw = args[0].strip().lower()
        if raw in ("km", "kms", "kilometers", "kilometros", "kilómetros", "metric"):
            new_units = "km"
        elif raw in ("mi", "mile", "miles", "milla", "millas", "imperial"):
            new_units = "mi"
        else:
            cur = self.db.get_chat_units(update.effective_chat.id)
            unit_name = tr(lang, "unit_mi" if cur == "mi" else "unit_km")
            await update.message.reply_text(
                tr(lang, "units_usage", unit_name=unit_name),
                parse_mode=ParseMode.HTML,
            )
            return

        self.db.set_chat_units(update.effective_chat.id, new_units)
        unit_name = tr(lang, "unit_mi" if new_units == "mi" else "unit_km")
        await update.message.reply_text(
            tr(lang, "units_set", unit_name=unit_name),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_follow(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        units = self.db.get_chat_units(update.effective_chat.id)
        args = context.args or []
        if len(args) < 1:
            await update.message.reply_text(tr(lang, "follow_usage"), parse_mode=ParseMode.HTML)
            return

        node = normalize_callsign(args[0])
        if not node:
            await update.message.reply_text(tr(lang, "invalid_call"), parse_mode=ParseMode.HTML)
            return

        dist_km = self.settings.default_distance_km
        direct_only = False

        for extra in args[1:]:
            low = extra.strip().lower()
            if low in ("direct", "directo", "rf"):
                direct_only = True
            elif low in ("all", "todos", "digi"):
                direct_only = False
            else:
                val_km = _parse_distance_to_km(extra, units)
                if val_km is None:
                    await update.message.reply_text(tr(lang, "invalid_dist"), parse_mode=ParseMode.HTML)
                    return
                dist_km = val_km

        self.db.upsert_subscription(
            chat_id=update.effective_chat.id,
            node_call=node,
            min_distance_km=dist_km,
            direct_only=direct_only,
            cooldown_min=self.settings.default_cooldown_min,
        )
        await self.on_subscriptions_changed()

        pos = self.db.get_node_position(node)
        modo_str = tr(lang, "mode_direct") if direct_only else tr(lang, "mode_all")
        if pos:
            qth_str = tr(lang, "qth_known", source=pos.source, lat=pos.lat, lon=pos.lon)
        else:
            qth_str = tr(lang, "qth_pending", node=node)

        await update.message.reply_text(
            tr(
                lang,
                "follow_ok",
                node=node,
                dist_str=format_distance(dist_km, units=units, decimals=0),
                mode=modo_str,
                cooldown=self.settings.default_cooldown_min,
                qth=qth_str,
            ),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_unfollow(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        args = context.args or []
        if len(args) != 1:
            await update.message.reply_text(tr(lang, "unfollow_usage"), parse_mode=ParseMode.HTML)
            return
        node = normalize_callsign(args[0])
        if not node:
            await update.message.reply_text(tr(lang, "invalid_call"), parse_mode=ParseMode.HTML)
            return

        removed = self.db.delete_subscription(update.effective_chat.id, node)
        await self.on_subscriptions_changed()
        key = "unfollow_ok" if removed else "unfollow_missing"
        await update.message.reply_text(tr(lang, key, node=node), parse_mode=ParseMode.HTML)

    async def cmd_distance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        units = self.db.get_chat_units(update.effective_chat.id)
        args = context.args or []
        if len(args) != 2:
            await update.message.reply_text(tr(lang, "distance_usage"), parse_mode=ParseMode.HTML)
            return
        node = normalize_callsign(args[0])
        dist_km = _parse_distance_to_km(args[1], units)
        if not node or dist_km is None:
            await update.message.reply_text(tr(lang, "invalid_call_dist"))
            return

        if self.db.update_distance(update.effective_chat.id, node, dist_km):
            self.db.clear_node_cooldowns(update.effective_chat.id, node)
            await update.message.reply_text(
                tr(lang, "distance_ok", node=node, dist_str=format_distance(dist_km, units=units, decimals=0)),
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                tr(lang, "not_following_add", node=node, dist_arg=html.escape(args[1])),
                parse_mode=ParseMode.HTML,
            )

    async def cmd_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        args = context.args or []
        if len(args) != 2 or args[1].lower() not in ("direct", "all", "directo", "todos"):
            await update.message.reply_text(tr(lang, "mode_usage"), parse_mode=ParseMode.HTML)
            return
        node = normalize_callsign(args[0])
        if not node:
            await update.message.reply_text(tr(lang, "invalid_call"), parse_mode=ParseMode.HTML)
            return
        direct_only = args[1].lower() in ("direct", "directo")
        if self.db.update_direct_only(update.effective_chat.id, node, direct_only):
            self.db.clear_node_cooldowns(update.effective_chat.id, node)
            lbl = tr(lang, "mode_direct") if direct_only else tr(lang, "mode_all")
            await update.message.reply_text(
                tr(lang, "mode_ok", node=node, mode=lbl),
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                tr(lang, "not_following_simple", node=node),
                parse_mode=ParseMode.HTML,
            )

    async def cmd_cooldown(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        args = context.args or []
        if len(args) != 2:
            await update.message.reply_text(tr(lang, "cooldown_usage"), parse_mode=ParseMode.HTML)
            return
        node = normalize_callsign(args[0])
        mins = _parse_float_arg(args[1])
        if not node or mins is None or mins < 1 or mins > 1440:
            await update.message.reply_text(tr(lang, "invalid_cooldown"))
            return
        mins_int = int(mins)
        if self.db.update_cooldown(update.effective_chat.id, node, mins_int):
            await update.message.reply_text(
                tr(lang, "cooldown_ok", node=node, mins=mins_int),
                parse_mode=ParseMode.HTML,
            )
        else:
            await update.message.reply_text(
                tr(lang, "not_following_simple", node=node),
                parse_mode=ParseMode.HTML,
            )

    async def cmd_qth(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        lang = self._resolve_lang(update)
        args = context.args or []
        if len(args) != 3:
            await update.message.reply_text(tr(lang, "qth_usage"), parse_mode=ParseMode.HTML)
            return
        node = normalize_callsign(args[0])
        lat = _parse_float_arg(args[1])
        lon = _parse_float_arg(args[2])
        if not node or lat is None or lon is None or not is_valid_coords(lat, lon):
            await update.message.reply_text(tr(lang, "invalid_coords"), parse_mode=ParseMode.HTML)
            return
        self.db.set_node_position(node, lat, lon, source="manual")
        await update.message.reply_text(
            tr(lang, "qth_ok", node=node, lat=lat, lon=lon),
            parse_mode=ParseMode.HTML,
        )

    async def cmd_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        units = self.db.get_chat_units(update.effective_chat.id)
        subs = self.db.get_chat_subscriptions(update.effective_chat.id)
        if not subs:
            await update.message.reply_text(tr(lang, "nodes_empty"), parse_mode=ParseMode.HTML)
            return

        lines = [tr(lang, "nodes_header")]
        for s in subs:
            pos = self.db.get_node_position(s.node_call)
            qth_txt = f"{pos.lat:.3f}, {pos.lon:.3f} ({pos.source})" if pos else tr(lang, "no_qth_yet")
            modo = tr(lang, "mode_direct_short") if s.direct_only else tr(lang, "mode_all_short")
            dist_txt = format_distance(s.min_distance_km, units=units, decimals=0)
            lines.append(
                f"• <b><code>{s.node_call}</code></b> — ≥ <b>{dist_txt}</b> | "
                f"{modo} | {s.cooldown_min}m\n"
                f"  <i>QTH: {qth_txt}</i>"
            )
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)

    async def cmd_top(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        lang = self._resolve_lang(update)
        units = self.db.get_chat_units(update.effective_chat.id)
        hours = 24
        if context.args:
            val = _parse_float_arg(context.args[0])
            if val is not None and 1 <= val <= 720:
                hours = int(val)

        subs = self.db.get_chat_subscriptions(update.effective_chat.id)
        if not subs:
            await update.message.reply_text(tr(lang, "top_need_node"), parse_mode=ParseMode.HTML)
            return

        records = self.db.get_top_dx([s.node_call for s in subs], hours=hours, limit=10)
        if not records:
            await update.message.reply_text(
                tr(lang, "top_empty", hours=hours, min_str=format_distance(10.0, units=units, decimals=0)),
                parse_mode=ParseMode.HTML,
            )
            return

        lines = [tr(lang, "top_header", hours=hours)]
        for i, rec in enumerate(records, start=1):
            icon = "🛰️" if rec.is_satellite else ("📡" if rec.is_direct else "🔁")
            comp = compass_label(rec.bearing_deg, lang=lang)
            dist_txt = format_distance(rec.distance_km, units=units, decimals=1)
            lines.append(
                f"{i}. {icon} <code>{html.escape(rec.station_call)}</code> → "
                f"<b>{dist_txt}</b> ({rec.bearing_deg:.0f}° {comp}) "
                f"{tr(lang, 'top_on')} <code>{html.escape(rec.node_call)}</code>"
            )
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        lang = self._resolve_lang(update)
        subs_cnt, nodes_cnt, chats_cnt = self.db.get_stats()
        if self.aprs_client and self.aprs_client.connected:
            uptime_min = int((time.time() - (self.aprs_client.connected_since or time.time())) // 60)
            st = tr(lang, "status_connected", mins=uptime_min)
            pkts = self.aprs_client.packets_seen
            rf = self.aprs_client.rf_matches_seen
            no_qth = self.aprs_client.skipped_no_qth
            alerts = self.aprs_client.alerts_dispatched
            banner = html.escape(self.aprs_client.server_banner or self.settings.aprs_is_host)
        else:
            st = tr(lang, "status_reconnecting")
            pkts = self.aprs_client.packets_seen if self.aprs_client else 0
            rf = self.aprs_client.rf_matches_seen if self.aprs_client else 0
            no_qth = self.aprs_client.skipped_no_qth if self.aprs_client else 0
            alerts = self.aprs_client.alerts_dispatched if self.aprs_client else 0
            banner = html.escape(self.settings.aprs_is_host)

        no_qth_note = tr(lang, "status_no_qth_note", cnt=no_qth) if no_qth > 0 else ""

        await update.message.reply_text(
            tr(
                lang,
                "status_body",
                ver=__version__,
                state=st,
                banner=banner,
                nodes=nodes_cnt,
                subs=subs_cnt,
                chats=chats_cnt,
                pkts=pkts,
                rf=rf,
                alerts=alerts,
                no_qth_note=no_qth_note,
            ),
            parse_mode=ParseMode.HTML,
        )
