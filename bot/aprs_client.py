import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional, Set

from . import __version__
from .aprs_parser import ParsedAprsPacket, RfReceptionMatch, build_aprs_is_filter, parse_tnc2_line
from .config import Settings
from .db import Database
from .geo import bearing_deg, compass_label, haversine_km

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DxAlertPayload:
    chat_id: int
    node_call: str
    station_call: str
    station_lat: float
    station_lon: float
    distance_km: float
    bearing_deg: float
    compass: str
    role: str
    is_direct: bool
    is_satellite: bool
    via_digis: tuple[str, ...]
    comment: str
    pkt_format: str
    raw_line: str


AlertCallback = Callable[[DxAlertPayload], Awaitable[Optional[bool]]]


class AprsIsClient:
    """Cliente TCP asíncrono de solo lectura para APRS-IS con filtro dinámico y reconexión automática."""

    def __init__(self, settings: Settings, db: Database, on_alert: AlertCallback) -> None:
        self.settings = settings
        self.db = db
        self.on_alert = on_alert

        self._stop_event = asyncio.Event()
        self._writer: Optional[asyncio.StreamWriter] = None
        self._write_lock = asyncio.Lock()

        self.connected: bool = False
        self.server_banner: str = ""
        self.connected_since: Optional[float] = None
        self.packets_seen: int = 0
        self.positions_parsed: int = 0
        self.rf_matches_seen: int = 0
        self.skipped_no_qth: int = 0
        self.alerts_dispatched: int = 0
        self.current_filter: str = ""

    def stop(self) -> None:
        self._stop_event.set()
        if self._writer and not self._writer.is_closing():
            try:
                self._writer.close()
            except Exception:
                pass

    async def refresh_filter(self) -> None:
        """Recalcula y envía el filtro APRS-IS en caliente sin reiniciar la conexión."""
        nodes = self.db.get_all_monitored_nodes()
        new_filter = build_aprs_is_filter(nodes)
        self.current_filter = new_filter
        if not self.connected or not self._writer or self._writer.is_closing():
            return
        cmd = f"#filter {new_filter}\r\n" if new_filter else "#filter\r\n"
        async with self._write_lock:
            try:
                self._writer.write(cmd.encode("ascii", errors="ignore"))
                await self._writer.drain()
                logger.info("Filtro APRS-IS actualizado (%d nodos): %s", len(nodes), new_filter or "(vacío)")
            except Exception as exc:
                logger.warning("No se pudo enviar actualización de filtro APRS-IS: %s", exc)

    async def run_forever(self) -> None:
        backoff = 5
        while not self._stop_event.is_set():
            try:
                await self._connect_and_stream()
                backoff = 5
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Desconexión APRS-IS: %s. Reintentando en %ds...", exc, backoff)
            finally:
                self.connected = False
                self.connected_since = None
                if self._writer:
                    try:
                        self._writer.close()
                        await self._writer.wait_closed()
                    except Exception:
                        pass
                    self._writer = None

            if self._stop_event.is_set():
                break
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
            except asyncio.TimeoutError:
                pass
            backoff = min(backoff * 2, 60)

    async def _connect_and_stream(self) -> None:
        host = self.settings.aprs_is_host
        port = self.settings.aprs_is_port
        logger.info("Conectando a APRS-IS %s:%d...", host, port)

        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=15.0,
        )
        self._writer = writer
        self.connected = True
        self.connected_since = time.time()

        nodes = self.db.get_all_monitored_nodes()
        self.current_filter = build_aprs_is_filter(nodes)
        login = (
            f"user {self.settings.aprs_is_user} pass {self.settings.aprs_is_passcode} "
            f"vers aprs-dx-bot {__version__}"
        )
        if self.current_filter:
            login += f" filter {self.current_filter}"
        login += "\r\n"

        async with self._write_lock:
            writer.write(login.encode("ascii", errors="ignore"))
            await writer.drain()

        logger.info(
            "Login APRS-IS enviado (%d nodos monitoreados): %s",
            len(nodes),
            self.current_filter or "(sin filtro)",
        )
        keepalive_task = asyncio.create_task(self._keepalive_loop())
        try:
            while not self._stop_event.is_set():
                raw_bytes = await asyncio.wait_for(reader.readline(), timeout=180.0)
                if not raw_bytes:
                    raise ConnectionError("EOF recibido desde servidor APRS-IS")
                line = raw_bytes.decode("latin-1", errors="ignore").strip()
                if not line:
                    continue
                if line.startswith("#"):
                    low = line.lower()
                    if "logresp" in low or not self.server_banner:
                        self.server_banner = line[:120]
                        logger.info("APRS-IS: %s", line)
                    elif low.startswith("# filter") or "invalid" in low or "error" in low or "not allowed" in low:
                        logger.info("APRS-IS: %s", line)
                    continue

                self.packets_seen += 1
                await self._handle_packet_line(line)
        finally:
            keepalive_task.cancel()
            try:
                await keepalive_task
            except asyncio.CancelledError:
                pass

    async def _keepalive_loop(self) -> None:
        while not self._stop_event.is_set() and self.connected:
            await asyncio.sleep(60.0)
            if not self._writer or self._writer.is_closing():
                break
            async with self._write_lock:
                try:
                    self._writer.write(b"# aprs-dx-bot keepalive\r\n")
                    await self._writer.drain()
                except Exception:
                    break

    async def _handle_packet_line(self, line: str) -> None:
        monitored: Set[str] = self.db.get_all_monitored_nodes()
        if not monitored:
            return

        pkt: Optional[ParsedAprsPacket] = parse_tnc2_line(line, monitored)
        if pkt is None or pkt.latitude is None or pkt.longitude is None:
            return

        self.positions_parsed += 1

        # 1. Si el paquete es una baliza propia de un nodo monitoreado, actualizar su QTH automáticamente
        if pkt.src_call in monitored:
            prev_pos = self.db.get_node_position(pkt.src_call)
            self.db.set_node_position(pkt.src_call, pkt.latitude, pkt.longitude, source="auto")
            if prev_pos is None or (
                prev_pos.source == "auto"
                and (abs(prev_pos.lat - pkt.latitude) > 0.001 or abs(prev_pos.lon - pkt.longitude) > 0.001)
            ):
                logger.info(
                    "QTH auto-aprendido para %s: %.4f, %.4f",
                    pkt.src_call,
                    pkt.latitude,
                    pkt.longitude,
                )
            else:
                logger.debug("QTH auto-actualizado para %s: %.4f, %.4f", pkt.src_call, pkt.latitude, pkt.longitude)

        # 2. Evaluar recepciones RF para cada nodo monitoreado que intervino
        for match in pkt.rf_matches:
            self.rf_matches_seen += 1
            await self._evaluate_rf_match(pkt, match)

    async def _evaluate_rf_match(self, pkt: ParsedAprsPacket, match: RfReceptionMatch) -> None:
        node_pos = self.db.get_node_position(match.node_call)
        if node_pos is None:
            self.skipped_no_qth += 1
            logger.warning(
                "Paquete RF de %s en %s omitido: aún no se conoce el QTH de %s (configuralo con /qth)",
                pkt.src_call,
                match.node_call,
                match.node_call,
            )
            return

        assert pkt.latitude is not None and pkt.longitude is not None
        dist_km = haversine_km(node_pos.lat, node_pos.lon, pkt.latitude, pkt.longitude)
        if not match.is_satellite and dist_km > self.settings.max_terrestrial_km:
            logger.debug(
                "Descartado posible GPS corrupto: %s en %s reporta %.1f km (> %.0f km)",
                pkt.src_call,
                match.node_call,
                dist_km,
                self.settings.max_terrestrial_km,
            )
            return

        brg = bearing_deg(node_pos.lat, node_pos.lon, pkt.latitude, pkt.longitude)
        comp = compass_label(brg)
        via_str = ",".join(match.via_digis)

        logger.info(
            "RF %s [%s] en %s: %.1f km %s (direct=%s%s)",
            pkt.src_call,
            match.role,
            match.node_call,
            dist_km,
            comp,
            match.is_direct,
            f", via={via_str}" if via_str else "",
        )

        # Guardar en historial DX si supera 10 km (para /top)
        if dist_km >= 10.0:
            self.db.record_dx(
                node_call=match.node_call,
                station_call=pkt.src_call,
                distance_km=dist_km,
                bearing_deg=brg,
                is_direct=match.is_direct,
                is_satellite=match.is_satellite,
                via_digis=via_str,
                comment=pkt.comment,
            )

        subs = self.db.get_node_subscriptions(match.node_call)
        for sub in subs:
            if dist_km < sub.min_distance_km:
                logger.debug(
                    "Omitido para chat %s: %s en %s a %.1f km (< umbral %.1f km)",
                    sub.chat_id,
                    pkt.src_call,
                    match.node_call,
                    dist_km,
                    sub.min_distance_km,
                )
                continue
            if sub.direct_only and not match.is_direct:
                logger.debug(
                    "Omitido para chat %s: %s en %s llegó vía %s (modo solo directo)",
                    sub.chat_id,
                    pkt.src_call,
                    match.node_call,
                    via_str or "digi",
                )
                continue
            if not self.db.should_alert(
                chat_id=sub.chat_id,
                node_call=match.node_call,
                station_call=pkt.src_call,
                distance_km=dist_km,
                cooldown_min=sub.cooldown_min,
            ):
                logger.debug(
                    "Omitido para chat %s: %s en %s en cooldown (%d min)",
                    sub.chat_id,
                    pkt.src_call,
                    match.node_call,
                    sub.cooldown_min,
                )
                continue

            payload = DxAlertPayload(
                chat_id=sub.chat_id,
                node_call=match.node_call,
                station_call=pkt.src_call,
                station_lat=pkt.latitude,
                station_lon=pkt.longitude,
                distance_km=dist_km,
                bearing_deg=brg,
                compass=comp,
                role=match.role,
                is_direct=match.is_direct,
                is_satellite=match.is_satellite,
                via_digis=match.via_digis,
                comment=pkt.comment,
                pkt_format=pkt.pkt_format,
                raw_line=pkt.raw,
            )
            try:
                sent = await self.on_alert(payload)
            except Exception as exc:
                logger.error("Error enviando alerta Telegram a chat %s: %s", sub.chat_id, exc)
                sent = False

            if sent is False:
                logger.warning(
                    "Alerta DX NO entregada a chat %s (%s en %s): se omite cooldown para reintentar en la próxima trama",
                    sub.chat_id,
                    pkt.src_call,
                    match.node_call,
                )
                continue

            self.db.mark_alerted(
                chat_id=sub.chat_id,
                node_call=match.node_call,
                station_call=pkt.src_call,
                distance_km=dist_km,
            )
            self.alerts_dispatched += 1
            logger.info(
                "Alerta DX enviada a chat %s: %s en %s (%.1f km, %s)",
                sub.chat_id,
                pkt.src_call,
                match.node_call,
                dist_km,
                "directo" if match.is_direct else f"via {via_str or 'digi'}",
            )
