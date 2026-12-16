from typing import Dict

SUPPORTED_LANGS = ("en", "es")

_STRINGS: Dict[str, Dict[str, str]] = {
    "en": {
        "help_text": (
            "📡 <b>APRS RF DX Bot</b>\n"
            "Real-time alerts when your APRS node (IGate or Digipeater — any hardware or software) "
            "hears a distant station over <b>RF</b>.\n\n"
            "<b>Main commands:</b>\n"
            "• <code>/follow LU4HNE-10 100</code> — Alert on RF stations ≥ 100 km (or mi)\n"
            "• <code>/follow LU9HPO-10 80 direct</code> — Direct RF only (0 digipeater hops)\n"
            "• <code>/distance LU4HNE-10 150</code> — Change minimum distance (supports <code>km</code>/<code>mi</code>)\n"
            "• <code>/units km</code> / <code>/units mi</code> — Switch distance units (km / miles)\n"
            "• <code>/mode LU4HNE-10 direct</code> (or <code>all</code>) — Direct RF only or include digis\n"
            "• <code>/cooldown LU4HNE-10 30</code> — Anti-spam cooldown per station (minutes)\n"
            "• <code>/qth LU4HNE-10 -31.4201 -64.1888</code> — Set manual node QTH if it does not beacon\n"
            "• <code>/nodes</code> — List monitored nodes in this chat\n"
            "• <code>/top 24</code> — Top RF DX stations heard (last 24 h)\n"
            "• <code>/unfollow LU4HNE-10</code> — Stop following a node\n"
            "• <code>/lang en</code> / <code>/lang es</code> — Switch language (English / Español)\n"
            "• <code>/status</code> — APRS-IS server status\n\n"
            "💡 <i>Works in private chats and Telegram groups.</i>"
        ),
        "follow_usage": (
            "Usage: <code>/follow NODE [DIST] [direct]</code>\n"
            "Example: <code>/follow LU4HNE-10 100</code>, <code>/follow W1AW-10 80mi direct</code>"
        ),
        "invalid_call": "⚠️ Invalid callsign. Example: <code>LU4HNE-10</code> or <code>N0CALL-10</code>.",
        "invalid_dist": "⚠️ Invalid distance. Enter a value between 1 and 5000 km (or 1 to 3100 mi).",
        "mode_direct": "Direct RF only (0 hops)",
        "mode_all": "All RF (direct + digipeaters)",
        "mode_direct_short": "Direct",
        "mode_all_short": "All RF",
        "qth_known": "📍 Known QTH ({source}): <code>{lat:.4f}, {lon:.4f}</code>",
        "qth_pending": (
            "⏳ QTH not known yet: it will be learned automatically from <code>{node}</code>'s next beacon, "
            "or set it now with <code>/qth {node} LAT LON</code>."
        ),
        "follow_ok": (
            "✅ Following <b><code>{node}</code></b>\n"
            "📏 Threshold: <b>&gt;= {dist_str}</b>\n"
            "🛣️ Mode: <b>{mode}</b>\n"
            "🔕 Cooldown: <b>{cooldown} min</b>\n"
            "{qth}"
        ),
        "unfollow_usage": "Usage: <code>/unfollow NODE</code>",
        "unfollow_ok": "🗑️ Stopped receiving alerts for <code>{node}</code>.",
        "unfollow_missing": "ℹ️ This chat was not following <code>{node}</code>.",
        "distance_usage": "Usage: <code>/distance NODE VALUE</code> (e.g. <code>/distance LU4HNE-10 150</code> or <code>100mi</code>)",
        "invalid_call_dist": "⚠️ Check the callsign and distance (1 to 5000 km / 1 to 3100 mi).",
        "distance_ok": "✅ Minimum distance for <code>{node}</code> updated to <b>{dist_str}</b>.",
        "not_following_add": "ℹ️ Follow the node first with <code>/follow {node} {dist_arg}</code>.",
        "mode_usage": "Usage: <code>/mode NODE direct</code> or <code>/mode NODE all</code>",
        "mode_ok": "✅ Mode for <code>{node}</code> changed to: <b>{mode}</b>.",
        "not_following_simple": "ℹ️ This chat is not following <code>{node}</code>. Use <code>/follow {node}</code>.",
        "cooldown_usage": "Usage: <code>/cooldown NODE MINUTES</code> (e.g. <code>/cooldown LU4HNE-10 60</code>)",
        "invalid_cooldown": "⚠️ Enter a value between 1 and 1440 minutes.",
        "cooldown_ok": "✅ Anti-spam cooldown for <code>{node}</code>: <b>{mins} min</b> per station.",
        "qth_usage": (
            "Usage: <code>/qth NODE LAT LON</code>\n"
            "Example: <code>/qth LU9HPO-10 -31.4201 -64.1888</code>"
        ),
        "invalid_coords": "⚠️ Invalid coordinates. Use decimal degrees (South and West are negative).",
        "qth_ok": "📍 Manual QTH saved for <code>{node}</code>: <code>{lat:.4f}, {lon:.4f}</code>.",
        "nodes_empty": (
            "📭 You are not following any nodes in this chat yet.\n"
            "Try: <code>/follow LU4HNE-10 100</code>"
        ),
        "nodes_header": "📋 <b>Monitored nodes in this chat:</b>\n",
        "no_qth_yet": "no QTH yet",
        "top_need_node": "📭 Follow at least one node first with <code>/follow</code>.",
        "top_empty": "📡 No RF DX records (&gt;{min_str}) in the last {hours} h for your nodes.",
        "top_header": "🏆 <b>Top RF DX (last {hours} h):</b>\n",
        "top_on": "on",
        "status_connected": "🟢 Connected ({mins} min)",
        "status_reconnecting": "🟠 Reconnecting...",
        "status_body": (
            "⚙️ <b>APRS RF DX Bot v{ver}</b>\n"
            "• <b>APRS-IS:</b> {state}\n"
            "• <b>Server:</b> <code>{banner}</code>\n"
            "• <b>Active nodes:</b> {nodes} ({subs} subscriptions in {chats} chats)\n"
            "• <b>Packets:</b> {pkts} | <b>RF pos:</b> {rf} | <b>Alerts:</b> {alerts}{no_qth_note}"
        ),
        "status_no_qth_note": "\n• ⚠️ <b>Skipped (missing QTH):</b> {cnt} — use <code>/qth</code>",
        "lang_usage": (
            "🌐 Current language: <b>English</b>\n"
            "Use <code>/lang en</code> for English or <code>/lang es</code> for Español."
        ),
        "lang_set": "🌐 Language set to <b>English</b>.",
        "units_usage": (
            "📏 Current units: <b>{unit_name}</b>\n"
            "Use <code>/units km</code> for Kilometers or <code>/units mi</code> for Miles."
        ),
        "units_set": "📏 Distance units set to <b>{unit_name}</b>.",
        "unit_km": "Kilometers (km)",
        "unit_mi": "Miles (mi)",
        "alert_sat": "SATELLITE RF",
        "alert_dx": "RF DX",
        "alert_on": "on",
        "alert_rx_direct": "DIRECT RF (0 hops)",
        "alert_rx_via": "Via RF ({via})",
        "alert_station": "Station",
        "alert_distance": "Distance",
        "alert_bearing": "Bearing",
        "alert_reception": "Reception",
        "alert_comment": "Comment",
        "alert_link": "View station on aprs.fi",
    },
    "es": {
        "help_text": (
            "📡 <b>APRS RF DX Bot</b>\n"
            "Te avisa en tiempo real cuando tu nodo (IGate o Digipeater — de cualquier marca o software) "
            "recibe por <b>RF</b> una estación lejana.\n\n"
            "<b>Comandos principales:</b>\n"
            "• <code>/follow LU4HNE-10 100</code> — Avisa estaciones RF a más de 100 km (o millas)\n"
            "• <code>/follow LU9HPO-10 80 direct</code> — Solo RF directo (0 saltos de digipeater)\n"
            "• <code>/distance LU4HNE-10 150</code> — Cambia el umbral (acepta <code>km</code>/<code>mi</code>)\n"
            "• <code>/units km</code> / <code>/units mi</code> — Cambiar unidades (kilómetros / millas)\n"
            "• <code>/mode LU4HNE-10 direct</code> (o <code>all</code>) — Solo directo o incluir digis\n"
            "• <code>/cooldown LU4HNE-10 30</code> — Minutos mínimos entre alertas de la misma estación\n"
            "• <code>/qth LU4HNE-10 -31.4201 -64.1888</code> — Fijar QTH manual si el nodo no baliza\n"
            "• <code>/nodes</code> — Listar nodos activos en este chat\n"
            "• <code>/top 24</code> — Ranking de estaciones más lejanas (últimas 24 h)\n"
            "• <code>/unfollow LU4HNE-10</code> — Quitar un nodo\n"
            "• <code>/lang es</code> / <code>/lang en</code> — Cambiar idioma (Español / English)\n"
            "• <code>/status</code> — Estado del servidor APRS-IS\n\n"
            "💡 <i>Funciona tanto en chat privado como agregado a un grupo de Telegram.</i>"
        ),
        "follow_usage": (
            "Uso: <code>/follow NODE [DIST] [direct]</code>\n"
            "Ejemplo: <code>/follow LU4HNE-10 100</code> o <code>/follow LU9HPO-10 80mi direct</code>"
        ),
        "invalid_call": "⚠️ Indicativo inválido. Ejemplo válido: <code>LU4HNE-10</code> o <code>LU9HPO-10</code>.",
        "invalid_dist": "⚠️ Distancia inválida. Indicá entre 1 y 5000 km (o 1 a 3100 mi).",
        "mode_direct": "Solo RF directo (0 saltos)",
        "mode_all": "Todo RF (directo + digipeaters)",
        "mode_direct_short": "Directo",
        "mode_all_short": "Todo RF",
        "qth_known": "📍 QTH conocido ({source}): <code>{lat:.4f}, {lon:.4f}</code>",
        "qth_pending": (
            "⏳ Aún sin QTH: se aprenderá automáticamente con la próxima baliza de <code>{node}</code>, "
            "o podés cargarlo ya con <code>/qth {node} LAT LON</code>."
        ),
        "follow_ok": (
            "✅ Siguiendo a <b><code>{node}</code></b>\n"
            "📏 Umbral: <b>&gt;= {dist_str}</b>\n"
            "🛣️ Modo: <b>{mode}</b>\n"
            "🔕 Cooldown: <b>{cooldown} min</b>\n"
            "{qth}"
        ),
        "unfollow_usage": "Uso: <code>/unfollow NODE</code>",
        "unfollow_ok": "🗑️ Dejaste de recibir alertas de <code>{node}</code>.",
        "unfollow_missing": "ℹ️ Este chat no estaba siguiendo a <code>{node}</code>.",
        "distance_usage": "Uso: <code>/distance NODE VALOR</code> (ej: <code>/distance LU4HNE-10 150</code> o <code>100mi</code>)",
        "invalid_call_dist": "⚠️ Revisá el indicativo y la distancia (1 a 5000 km / 1 a 3100 mi).",
        "distance_ok": "✅ Distancia mínima para <code>{node}</code> actualizada a <b>{dist_str}</b>.",
        "not_following_add": "ℹ️ Primero agregá el nodo con <code>/follow {node} {dist_arg}</code>.",
        "mode_usage": "Uso: <code>/mode NODE direct</code> o <code>/mode NODE all</code>",
        "mode_ok": "✅ Modo de <code>{node}</code> cambiado a: <b>{mode}</b>.",
        "not_following_simple": "ℹ️ Este chat no sigue a <code>{node}</code>. Usá <code>/follow {node}</code>.",
        "cooldown_usage": "Uso: <code>/cooldown NODE MINUTES</code> (ej: <code>/cooldown LU4HNE-10 60</code>)",
        "invalid_cooldown": "⚠️ Indicá un valor entre 1 y 1440 minutos.",
        "cooldown_ok": "✅ Enfriamiento anti-spam para <code>{node}</code>: <b>{mins} min</b> por estación.",
        "qth_usage": (
            "Uso: <code>/qth NODE LAT LON</code>\n"
            "Ejemplo: <code>/qth LU9HPO-10 -31.4201 -64.1888</code>"
        ),
        "invalid_coords": "⚠️ Coordenadas inválidas. Usá grados decimales (Sur y Oeste con signo negativo).",
        "qth_ok": "📍 QTH manual guardado para <code>{node}</code>: <code>{lat:.4f}, {lon:.4f}</code>.",
        "nodes_empty": (
            "📭 Todavía no seguís ningún nodo en este chat.\n"
            "Probá con: <code>/follow LU4HNE-10 100</code>"
        ),
        "nodes_header": "📋 <b>Nodos monitoreados en este chat:</b>\n",
        "no_qth_yet": "sin QTH aún",
        "top_need_node": "📭 Agregá al menos un nodo primero con <code>/follow</code>.",
        "top_empty": "📡 Sin registros DX RF (&gt;{min_str}) en las últimas {hours} h para tus nodos.",
        "top_header": "🏆 <b>Top DX RF (últimas {hours} h):</b>\n",
        "top_on": "en",
        "status_connected": "🟢 Conectado ({mins} min)",
        "status_reconnecting": "🟠 Reconectando...",
        "status_body": (
            "⚙️ <b>APRS RF DX Bot v{ver}</b>\n"
            "• <b>APRS-IS:</b> {state}\n"
            "• <b>Servidor:</b> <code>{banner}</code>\n"
            "• <b>Nodos activos:</b> {nodes} ({subs} suscripciones en {chats} chats)\n"
            "• <b>Tramas:</b> {pkts} | <b>RF con pos.:</b> {rf} | <b>Alertas:</b> {alerts}{no_qth_note}"
        ),
        "status_no_qth_note": "\n• ⚠️ <b>Omitidas sin QTH:</b> {cnt} — configurá con <code>/qth</code>",
        "lang_usage": (
            "🌐 Idioma actual: <b>Español</b>\n"
            "Usá <code>/lang en</code> para English o <code>/lang es</code> para Español."
        ),
        "lang_set": "🌐 Idioma cambiado a <b>Español</b>.",
        "units_usage": (
            "📏 Unidades actuales: <b>{unit_name}</b>\n"
            "Usá <code>/units km</code> para Kilómetros o <code>/units mi</code> para Millas."
        ),
        "units_set": "📏 Unidades de distancia cambiadas a <b>{unit_name}</b>.",
        "unit_km": "Kilómetros (km)",
        "unit_mi": "Millas (mi)",
        "alert_sat": "SATÉLITE RF",
        "alert_dx": "DX RF",
        "alert_on": "en",
        "alert_rx_direct": "DIRECTO RF (0 saltos)",
        "alert_rx_via": "Vía RF ({via})",
        "alert_station": "Estación",
        "alert_distance": "Distancia",
        "alert_bearing": "Azimut",
        "alert_reception": "Recepción",
        "alert_comment": "Comentario",
        "alert_link": "Ver estación en aprs.fi",
    },
}


def normalize_lang(raw: str) -> str:
    return "es" if (raw or "").strip().lower().startswith("es") else "en"


def tr(lang: str, key: str, **kwargs: object) -> str:
    code = "es" if lang == "es" else "en"
    template = _STRINGS[code][key]
    return template.format(**kwargs) if kwargs else template
