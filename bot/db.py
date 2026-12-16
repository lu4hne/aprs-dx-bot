import os
import sqlite3
import time
from dataclasses import dataclass
from typing import List, Optional, Set, Tuple


@dataclass(frozen=True)
class Subscription:
    chat_id: int
    node_call: str
    min_distance_km: float
    direct_only: bool
    cooldown_min: int


@dataclass(frozen=True)
class NodePosition:
    node_call: str
    lat: float
    lon: float
    source: str       # "auto" o "manual"
    updated_at: int


@dataclass(frozen=True)
class DxRecord:
    node_call: str
    station_call: str
    distance_km: float
    bearing_deg: float
    is_direct: bool
    is_satellite: bool
    via_digis: str
    comment: str
    heard_at: int


class Database:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS subscriptions (
                chat_id          INTEGER NOT NULL,
                node_call        TEXT    NOT NULL,
                min_distance_km  REAL    NOT NULL DEFAULT 100.0,
                direct_only      INTEGER NOT NULL DEFAULT 0,
                cooldown_min     INTEGER NOT NULL DEFAULT 30,
                created_at       INTEGER NOT NULL,
                PRIMARY KEY (chat_id, node_call)
            );

            CREATE TABLE IF NOT EXISTS node_positions (
                node_call   TEXT    PRIMARY KEY,
                lat         REAL    NOT NULL,
                lon         REAL    NOT NULL,
                source      TEXT    NOT NULL DEFAULT 'auto',
                updated_at  INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alert_cooldowns (
                chat_id       INTEGER NOT NULL,
                node_call     TEXT    NOT NULL,
                station_call  TEXT    NOT NULL,
                last_alert_at INTEGER NOT NULL,
                last_dist_km  REAL    NOT NULL,
                PRIMARY KEY (chat_id, node_call, station_call)
            );

            CREATE TABLE IF NOT EXISTS dx_history (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                node_call     TEXT    NOT NULL,
                station_call  TEXT    NOT NULL,
                distance_km   REAL    NOT NULL,
                bearing_deg   REAL    NOT NULL,
                is_direct     INTEGER NOT NULL,
                is_satellite  INTEGER NOT NULL DEFAULT 0,
                via_digis     TEXT    NOT NULL DEFAULT '',
                comment       TEXT    NOT NULL DEFAULT '',
                heard_at      INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_dx_history_node_time
                ON dx_history (node_call, heard_at DESC);

            CREATE TABLE IF NOT EXISTS chat_settings (
                chat_id    INTEGER PRIMARY KEY,
                lang       TEXT    NOT NULL DEFAULT 'en',
                units      TEXT    NOT NULL DEFAULT 'km',
                updated_at INTEGER NOT NULL
            );
            """
        )
        # Migración segura para bases existentes creadas antes de la columna 'units'
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(chat_settings)").fetchall()}
        if "units" not in cols:
            self._conn.execute("ALTER TABLE chat_settings ADD COLUMN units TEXT NOT NULL DEFAULT 'km'")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # --- Idioma por chat ---

    def get_chat_lang(self, chat_id: int) -> Optional[str]:
        r = self._conn.execute(
            "SELECT lang FROM chat_settings WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        if not r:
            return None
        val = str(r["lang"]).lower()
        return val if val in ("en", "es") else None

    def set_chat_lang(self, chat_id: int, lang: str) -> None:
        clean = "es" if lang.lower().startswith("es") else "en"
        now = int(time.time())
        self._conn.execute(
            """
            INSERT INTO chat_settings (chat_id, lang, units, updated_at)
            VALUES (?, ?, 'km', ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                lang       = excluded.lang,
                updated_at = excluded.updated_at
            """,
            (chat_id, clean, now),
        )
        self._conn.commit()

    def get_chat_units(self, chat_id: int) -> str:
        r = self._conn.execute(
            "SELECT units FROM chat_settings WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        if not r:
            return "km"
        val = str(r["units"]).lower()
        return "mi" if val == "mi" else "km"

    def set_chat_units(self, chat_id: int, units: str) -> None:
        clean = "mi" if units.lower().startswith("mi") else "km"
        now = int(time.time())
        self._conn.execute(
            """
            INSERT INTO chat_settings (chat_id, lang, units, updated_at)
            VALUES (?, 'en', ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                units      = excluded.units,
                updated_at = excluded.updated_at
            """,
            (chat_id, clean, now),
        )
        self._conn.commit()

    # --- Suscripciones ---

    def upsert_subscription(
        self,
        chat_id: int,
        node_call: str,
        min_distance_km: float,
        direct_only: bool,
        cooldown_min: int,
    ) -> None:
        now = int(time.time())
        self._conn.execute(
            """
            INSERT INTO subscriptions (chat_id, node_call, min_distance_km, direct_only, cooldown_min, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, node_call) DO UPDATE SET
                min_distance_km = excluded.min_distance_km,
                direct_only     = excluded.direct_only,
                cooldown_min    = excluded.cooldown_min
            """,
            (chat_id, node_call, min_distance_km, int(direct_only), cooldown_min, now),
        )
        self._conn.commit()

    def update_distance(self, chat_id: int, node_call: str, min_distance_km: float) -> bool:
        cur = self._conn.execute(
            "UPDATE subscriptions SET min_distance_km = ? WHERE chat_id = ? AND node_call = ?",
            (min_distance_km, chat_id, node_call),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def update_direct_only(self, chat_id: int, node_call: str, direct_only: bool) -> bool:
        cur = self._conn.execute(
            "UPDATE subscriptions SET direct_only = ? WHERE chat_id = ? AND node_call = ?",
            (int(direct_only), chat_id, node_call),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def update_cooldown(self, chat_id: int, node_call: str, cooldown_min: int) -> bool:
        cur = self._conn.execute(
            "UPDATE subscriptions SET cooldown_min = ? WHERE chat_id = ? AND node_call = ?",
            (cooldown_min, chat_id, node_call),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_subscription(self, chat_id: int, node_call: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM subscriptions WHERE chat_id = ? AND node_call = ?",
            (chat_id, node_call),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_chat_subscriptions(self, chat_id: int) -> List[Subscription]:
        rows = self._conn.execute(
            """
            SELECT chat_id, node_call, min_distance_km, direct_only, cooldown_min
            FROM subscriptions
            WHERE chat_id = ?
            ORDER BY node_call ASC
            """,
            (chat_id,),
        ).fetchall()
        return [
            Subscription(
                chat_id=r["chat_id"],
                node_call=r["node_call"],
                min_distance_km=r["min_distance_km"],
                direct_only=bool(r["direct_only"]),
                cooldown_min=r["cooldown_min"],
            )
            for r in rows
        ]

    def get_node_subscriptions(self, node_call: str) -> List[Subscription]:
        rows = self._conn.execute(
            """
            SELECT chat_id, node_call, min_distance_km, direct_only, cooldown_min
            FROM subscriptions
            WHERE node_call = ?
            """,
            (node_call,),
        ).fetchall()
        return [
            Subscription(
                chat_id=r["chat_id"],
                node_call=r["node_call"],
                min_distance_km=r["min_distance_km"],
                direct_only=bool(r["direct_only"]),
                cooldown_min=r["cooldown_min"],
            )
            for r in rows
        ]

    def get_all_monitored_nodes(self) -> Set[str]:
        rows = self._conn.execute("SELECT DISTINCT node_call FROM subscriptions").fetchall()
        return {r["node_call"] for r in rows}

    def get_stats(self) -> Tuple[int, int, int]:
        """Devuelve (total_suscripciones, nodos_unicos, chats_unicos)."""
        row = self._conn.execute(
            """
            SELECT
                COUNT(*) AS subs,
                COUNT(DISTINCT node_call) AS nodes,
                COUNT(DISTINCT chat_id) AS chats
            FROM subscriptions
            """
        ).fetchone()
        return int(row["subs"]), int(row["nodes"]), int(row["chats"])

    # --- Posiciones QTH de nodos ---

    def set_node_position(self, node_call: str, lat: float, lon: float, source: str = "auto") -> None:
        """
        Guarda la posición de un nodo.
        Si ya existe una posición 'manual', un beacon 'auto' no la sobrescribe salvo que se fuerce manual.
        """
        existing = self.get_node_position(node_call)
        if existing and existing.source == "manual" and source == "auto":
            return
        now = int(time.time())
        self._conn.execute(
            """
            INSERT INTO node_positions (node_call, lat, lon, source, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(node_call) DO UPDATE SET
                lat        = excluded.lat,
                lon        = excluded.lon,
                source     = excluded.source,
                updated_at = excluded.updated_at
            """,
            (node_call, lat, lon, source, now),
        )
        self._conn.commit()

    def get_node_position(self, node_call: str) -> Optional[NodePosition]:
        r = self._conn.execute(
            "SELECT node_call, lat, lon, source, updated_at FROM node_positions WHERE node_call = ?",
            (node_call,),
        ).fetchone()
        if not r:
            return None
        return NodePosition(
            node_call=r["node_call"],
            lat=r["lat"],
            lon=r["lon"],
            source=r["source"],
            updated_at=r["updated_at"],
        )

    # --- Cooldown anti-spam ---

    def should_alert(
        self,
        chat_id: int,
        node_call: str,
        station_call: str,
        distance_km: float,
        cooldown_min: int,
        now_ts: Optional[int] = None,
    ) -> bool:
        """
        Devuelve True si corresponde enviar alerta:
        - Si nunca se alertó esa estación en este chat/nodo, o
        - Si ya pasó el tiempo de cooldown, o
        - Si la estación se alejó al menos 25% y >20 km más desde la última alerta (ej. móvil alejándose).
        """
        now = int(time.time()) if now_ts is None else now_ts
        r = self._conn.execute(
            """
            SELECT last_alert_at, last_dist_km
            FROM alert_cooldowns
            WHERE chat_id = ? AND node_call = ? AND station_call = ?
            """,
            (chat_id, node_call, station_call),
        ).fetchone()
        if not r:
            return True
        elapsed_sec = now - int(r["last_alert_at"])
        if elapsed_sec >= max(1, cooldown_min) * 60:
            return True
        prev_dist = float(r["last_dist_km"])
        if distance_km >= prev_dist * 1.25 and (distance_km - prev_dist) >= 20.0:
            return True
        return False

    def mark_alerted(
        self,
        chat_id: int,
        node_call: str,
        station_call: str,
        distance_km: float,
        now_ts: Optional[int] = None,
    ) -> None:
        now = int(time.time()) if now_ts is None else now_ts
        self._conn.execute(
            """
            INSERT INTO alert_cooldowns (chat_id, node_call, station_call, last_alert_at, last_dist_km)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, node_call, station_call) DO UPDATE SET
                last_alert_at = excluded.last_alert_at,
                last_dist_km  = excluded.last_dist_km
            """,
            (chat_id, node_call, station_call, now, distance_km),
        )
        self._conn.commit()

    def clear_node_cooldowns(self, chat_id: int, node_call: str) -> None:
        """Limpia el cooldown de alertas para un chat/nodo (útil al bajar distancia o cambiar modo)."""
        self._conn.execute(
            "DELETE FROM alert_cooldowns WHERE chat_id = ? AND node_call = ?",
            (chat_id, node_call),
        )
        self._conn.commit()

    # --- Historial y ranking DX ---

    def record_dx(
        self,
        node_call: str,
        station_call: str,
        distance_km: float,
        bearing_deg: float,
        is_direct: bool,
        is_satellite: bool,
        via_digis: str,
        comment: str,
        heard_at: Optional[int] = None,
    ) -> None:
        now = int(time.time()) if heard_at is None else heard_at
        self._conn.execute(
            """
            INSERT INTO dx_history (
                node_call, station_call, distance_km, bearing_deg,
                is_direct, is_satellite, via_digis, comment, heard_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                node_call,
                station_call,
                distance_km,
                bearing_deg,
                int(is_direct),
                int(is_satellite),
                via_digis,
                comment[:140],
                now,
            ),
        )
        # Mantener historial acotado a los últimos 30 días para no crecer indefinidamente
        cutoff = now - 30 * 86400
        self._conn.execute("DELETE FROM dx_history WHERE heard_at < ?", (cutoff,))
        self._conn.commit()

    def get_top_dx(
        self,
        node_calls: List[str],
        hours: int = 24,
        limit: int = 10,
        now_ts: Optional[int] = None,
    ) -> List[DxRecord]:
        if not node_calls:
            return []
        now = int(time.time()) if now_ts is None else now_ts
        since = now - hours * 3600
        placeholders = ",".join("?" for _ in node_calls)
        rows = self._conn.execute(
            f"""
            SELECT node_call, station_call,
                   MAX(distance_km) AS distance_km,
                   bearing_deg, is_direct, is_satellite, via_digis, comment, MAX(heard_at) AS heard_at
            FROM dx_history
            WHERE node_call IN ({placeholders}) AND heard_at >= ?
            GROUP BY node_call, station_call
            ORDER BY distance_km DESC
            LIMIT ?
            """,
            (*node_calls, since, limit),
        ).fetchall()
        return [
            DxRecord(
                node_call=r["node_call"],
                station_call=r["station_call"],
                distance_km=r["distance_km"],
                bearing_deg=r["bearing_deg"],
                is_direct=bool(r["is_direct"]),
                is_satellite=bool(r["is_satellite"]),
                via_digis=r["via_digis"],
                comment=r["comment"],
                heard_at=r["heard_at"],
            )
            for r in rows
        ]
