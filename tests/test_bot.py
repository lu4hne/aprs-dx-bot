import asyncio
import tempfile
from pathlib import Path

from bot.aprs_client import AprsIsClient, DxAlertPayload
from bot.aprs_parser import (
    build_aprs_is_filter,
    normalize_callsign,
    parse_tnc2_line,
)
from bot.config import Settings
from bot.db import Database
from bot.geo import bearing_deg, compass_label, haversine_km, is_valid_coords
from bot.telegram_bot import format_dx_alert


def test_normalize_callsign():
    assert normalize_callsign(" lu4hne-10 ") == "LU4HNE-10"
    assert normalize_callsign("lu9hpo-0") == "LU9HPO"
    assert normalize_callsign("CX1ABC-9") == "CX1ABC-9"
    assert normalize_callsign("LU4HNE-16") is None
    assert normalize_callsign("INVALID CALL") is None
    assert normalize_callsign("") is None


def test_geo_distance_and_bearing():
    # Córdoba (-31.4201, -64.1888) -> Rosario (-32.9442, -60.6505) ~ 373 km ESE
    dist = haversine_km(-31.4201, -64.1888, -32.9442, -60.6505)
    assert 365.0 < dist < 385.0
    brg = bearing_deg(-31.4201, -64.1888, -32.9442, -60.6505)
    assert 105.0 < brg < 125.0
    assert compass_label(brg) == "ESE"
    assert not is_valid_coords(0.0, 0.0)
    assert not is_valid_coords(95.0, -64.0)
    assert is_valid_coords(-31.42, -64.18)


def test_build_aprs_is_filter():
    flt = build_aprs_is_filter({"LU9HPO-10", "LU4HNE-10"})
    assert flt == "e/LU4HNE-10/LU9HPO-10 d/LU4HNE-10/LU9HPO-10 b/LU4HNE-10/LU9HPO-10"
    assert build_aprs_is_filter(set()) == ""


def test_parse_direct_rf_igate_packet():
    line = "LU1ABC-9>APRS,WIDE1-1,WIDE2-1,qAR,LU4HNE-10:!3256.65S/06039.03W>144.930 MHz"
    pkt = parse_tnc2_line(line, {"LU4HNE-10"})
    assert pkt is not None
    assert pkt.src_call == "LU1ABC-9"
    assert len(pkt.rf_matches) == 1
    m = pkt.rf_matches[0]
    assert m.node_call == "LU4HNE-10"
    assert m.role == "IGATE"
    assert m.is_direct is True
    assert m.via_digis == ()
    assert m.is_satellite is False


def test_parse_digipeated_rf_packet():
    line = "LU1ABC-9>APRS,LU2DIG-3*,WIDE2-1,qAR,LU4HNE-10:!3256.65S/06039.03W>Via Digi"
    pkt = parse_tnc2_line(line, {"LU4HNE-10", "LU2DIG-3"})
    assert pkt is not None
    by_node = {m.node_call: m for m in pkt.rf_matches}
    assert by_node["LU4HNE-10"].role == "IGATE"
    assert by_node["LU4HNE-10"].is_direct is False
    assert by_node["LU4HNE-10"].via_digis == ("LU2DIG-3",)
    assert by_node["LU2DIG-3"].role == "DIGI"
    assert by_node["LU2DIG-3"].is_direct is True


def test_reject_tcpip_internet_packet():
    line = "LU1ABC-9>APECYD,TCPIP*,qAC,T2BRAZIL:=3256.65S/06039.03W>Solo Internet"
    pkt = parse_tnc2_line(line, {"T2BRAZIL", "LU4HNE-10"})
    assert pkt is None


def test_satellite_detection():
    line = "LU1ABC-9>APRS,ARISS*,qAR,LU4HNE-10:!3256.65S/06039.03W>Via ISS"
    pkt = parse_tnc2_line(line, {"LU4HNE-10"})
    assert pkt is not None
    assert pkt.rf_matches[0].is_satellite is True
    assert pkt.rf_matches[0].is_direct is False


def test_end_to_end_alert_and_cooldown():
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(str(Path(tmp) / "test.db"))
        try:
            settings = Settings(telegram_bot_token="dummy", db_path=str(Path(tmp) / "test.db"))
            received: list[DxAlertPayload] = []

            async def capture(payload: DxAlertPayload) -> None:
                received.append(payload)

            client = AprsIsClient(settings, db, capture)
            # Chat 1001 sigue a LU4HNE-10 >= 100 km (todo RF)
            # Chat 2002 sigue a LU4HNE-10 >= 100 km (solo RF directo)
            db.upsert_subscription(1001, "LU4HNE-10", 100.0, direct_only=False, cooldown_min=30)
            db.upsert_subscription(2002, "LU4HNE-10", 100.0, direct_only=True, cooldown_min=30)

            async def scenario() -> None:
                # 1. Baliza del propio nodo (aprende QTH automáticamente en Córdoba)
                await client._handle_packet_line(
                    "LU4HNE-10>APECYD,TCPIP*,qAC,T2SOUTH:=3125.20SI06411.33W&ESP32 CYD IGate"
                )
                pos = db.get_node_position("LU4HNE-10")
                assert pos is not None and pos.source == "auto"

                # 2. Estación en Rosario (~373 km) recibida VÍA DIGIPEATER -> solo avisa a chat 1001
                await client._handle_packet_line(
                    "LU1DX-9>APRS,LU2DIG-3*,qAR,LU4HNE-10:!3256.65S/06039.03W>Prueba DX"
                )
                assert len(received) == 1
                assert received[0].chat_id == 1001
                assert received[0].is_direct is False
                assert 365.0 < received[0].distance_km < 385.0

                # 3. Misma estación repetida enseguida -> bloqueada por cooldown en 1001
                await client._handle_packet_line(
                    "LU1DX-9>APRS,LU2DIG-3*,qAR,LU4HNE-10:!3256.65S/06039.03W>Prueba DX 2"
                )
                assert len(received) == 1

                # 4. Estación recibida DIRECTO RF -> avisa a chat 2002 (y a 1001 porque es otra estación)
                await client._handle_packet_line(
                    "LU5TRP-7>APRS,WIDE1-1,qAR,LU4HNE-10:!3256.65S/06039.03W>Tropo directa!"
                )
                assert len(received) == 3
                assert {a.chat_id for a in received[1:]} == {1001, 2002}
                html_msg = format_dx_alert(received[-1])
                assert "DIRECTO RF (0 saltos)" in html_msg
                assert "LU5TRP-7" in html_msg

            asyncio.run(scenario())
            top = db.get_top_dx(["LU4HNE-10"], hours=24)
            assert len(top) == 2
        finally:
            db.close()
