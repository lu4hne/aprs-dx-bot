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
from bot.geo import bearing_deg, compass_label, format_distance, haversine_km, is_valid_coords, km_to_miles, miles_to_km
from bot.telegram_bot import _parse_distance_to_km, format_dx_alert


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
    # Con más de 20 nodos únicos escala automáticamente a 't/p'
    many_nodes = {f"LU{i}AA-10" for i in range(25)}
    assert build_aprs_is_filter(many_nodes) == "t/p"


def test_bilingual_compass_and_alert():
    assert compass_label(225.0, lang="es") == "SO"
    assert compass_label(225.0, lang="en") == "SW"
    assert compass_label(270.0, lang="es") == "O"
    assert compass_label(270.0, lang="en") == "W"

    alert = DxAlertPayload(
        chat_id=1,
        node_call="LU4HNE-10",
        station_call="CX1ABC-9",
        station_lat=-34.9,
        station_lon=-56.2,
        distance_km=187.4,
        bearing_deg=225.0,
        compass="SW",
        role="IGATE",
        is_direct=True,
        is_satellite=False,
        via_digis=(),
        comment="Test DX",
        pkt_format="uncompressed",
        raw_line="",
    )
    msg_en = format_dx_alert(alert, lang="en", units="km")
    msg_en_mi = format_dx_alert(alert, lang="en", units="mi")
    msg_es = format_dx_alert(alert, lang="es", units="km")
    assert "DIRECT RF (0 hops)" in msg_en and "(SW)" in msg_en and "187.4 km" in msg_en
    assert "116.4 mi" in msg_en_mi
    assert "DIRECTO RF (0 saltos)" in msg_es and "(SO)" in msg_es


def test_units_conversion_and_parsing():
    assert abs(miles_to_km(100.0) - 160.9344) < 0.01
    assert abs(km_to_miles(160.9344) - 100.0) < 0.01
    assert format_distance(160.9344, units="mi", decimals=0) == "100 mi"
    assert format_distance(160.9344, units="km", decimals=1) == "160.9 km"

    assert _parse_distance_to_km("100", "km") == 100.0
    assert abs(_parse_distance_to_km("100", "mi") - 160.9344) < 0.01
    assert abs(_parse_distance_to_km("100mi", "km") - 160.9344) < 0.01
    assert _parse_distance_to_km("150km", "mi") == 150.0
    assert _parse_distance_to_km("0", "km") is None
    assert _parse_distance_to_km("9999", "mi") is None


def test_sqlite_units_migration():
    import sqlite3
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "legacy.db"
        # Simular base antigua sin columna 'units' en chat_settings
        conn = sqlite3.connect(db_file)
        conn.execute(
            "CREATE TABLE chat_settings (chat_id INTEGER PRIMARY KEY, lang TEXT NOT NULL DEFAULT 'en', updated_at INTEGER NOT NULL)"
        )
        conn.execute("INSERT INTO chat_settings (chat_id, lang, updated_at) VALUES (555, 'es', 123456)")
        conn.commit()
        conn.close()

        db = Database(str(db_file))
        try:
            assert db.get_chat_lang(555) == "es"
            assert db.get_chat_units(555) == "km"
            db.set_chat_units(555, "mi")
            assert db.get_chat_units(555) == "mi"
            assert db.get_chat_lang(555) == "es"
        finally:
            db.close()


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

    # qAS con TCPIP* en el path sigue siendo Internet y debe rechazarse
    line_qas_tcp = "DL1MMS-10>APMI06,TCPIP*,qAS,LU4HNE-10:@161134z3256.65S/06039.03W>Internet qAS"
    assert parse_tnc2_line(line_qas_tcp, {"LU4HNE-10"}) is None


def test_parse_qao_and_qas_rf_packets():
    # qAo (IGate solo RX en puerto client-only)
    line_qao = "LU1ABC-9>APRS,WIDE1-1,qAo,LU4HNE-10:!3256.65S/06039.03W>Via qAo"
    pkt_qao = parse_tnc2_line(line_qao, {"LU4HNE-10"})
    assert pkt_qao is not None
    assert len(pkt_qao.rf_matches) == 1
    assert pkt_qao.rf_matches[0].role == "IGATE"
    assert pkt_qao.rf_matches[0].is_direct is True

    # qAS sin TCPIP (IGates ESP32/LoRa que no inyectan qAR)
    line_qas = "PY5SG-15>APE32I,WIDE1-1,WIDE2-1,qAS,LU4HNE-10:/161128z3256.65S/06039.03W#ESP32 RF"
    pkt_qas = parse_tnc2_line(line_qas, {"LU4HNE-10"})
    assert pkt_qas is not None
    assert len(pkt_qas.rf_matches) == 1
    assert pkt_qas.rf_matches[0].role == "IGATE"
    assert pkt_qas.rf_matches[0].is_direct is True


def test_parse_multihop_tnc2_digipeater_without_trailing_star():
    # En TNC2 solo el último salto usado lleva '*': LU4HNE-10 también repitió la trama
    line = "LU1ABC-9>APRS,LU4HNE-10,WIDE1*,WIDE2-1,qAR,LU9HPO-10:!3256.65S/06039.03W>New-N trace"
    pkt = parse_tnc2_line(line, {"LU4HNE-10", "LU9HPO-10"})
    assert pkt is not None
    by_node = {m.node_call: m for m in pkt.rf_matches}
    assert by_node["LU4HNE-10"].role == "DIGI"
    assert by_node["LU4HNE-10"].is_direct is True
    assert by_node["LU9HPO-10"].role == "IGATE"
    assert by_node["LU9HPO-10"].is_direct is False
    assert "LU4HNE-10" in by_node["LU9HPO-10"].via_digis

    # Fill-in Digi + IGate que gatea su propia trama tras expandir WIDE1-1 -> directo
    line_self_digi = "LU1ABC-9>APRS,LU4HNE-10,WIDE1*,WIDE2-1,qAR,LU4HNE-10:!3256.65S/06039.03W>Fill-in"
    pkt_self = parse_tnc2_line(line_self_digi, {"LU4HNE-10"})
    assert pkt_self is not None
    assert len(pkt_self.rf_matches) == 1
    assert pkt_self.rf_matches[0].role == "IGATE"
    assert pkt_self.rf_matches[0].is_direct is True


def test_satellite_detection():
    line = "LU1ABC-9>APRS,ARISS*,qAR,LU4HNE-10:!3256.65S/06039.03W>Via ISS"
    pkt = parse_tnc2_line(line, {"LU4HNE-10"})
    assert pkt is not None
    assert pkt.rf_matches[0].is_satellite is True
    assert pkt.rf_matches[0].is_direct is False


def test_failed_send_does_not_apply_cooldown():
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(str(Path(tmp) / "test.db"))
        try:
            settings = Settings(telegram_bot_token="dummy", db_path=str(Path(tmp) / "test.db"))
            attempts = {"count": 0}
            received: list[DxAlertPayload] = []

            async def flaky_send(payload: DxAlertPayload) -> bool:
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return False  # Simula fallo de red Telegram
                received.append(payload)
                return True

            client = AprsIsClient(settings, db, flaky_send)
            db.upsert_subscription(1001, "LU4HNE-10", 10.0, direct_only=False, cooldown_min=30)
            db.set_node_position("LU4HNE-10", -31.327, -64.265, source="manual")

            async def scenario() -> None:
                pkt_line = "LU1DX-9>APRS,WIDE1-1,qAR,LU4HNE-10:!3256.65S/06039.03W>Prueba"
                # 1er intento falla -> no debe contar ni aplicar cooldown
                await client._handle_packet_line(pkt_line)
                assert client.alerts_dispatched == 0
                assert len(received) == 0

                # 2do intento enseguida -> debe reintentar y entregar la alerta
                await client._handle_packet_line(pkt_line)
                assert client.alerts_dispatched == 1
                assert len(received) == 1

            asyncio.run(scenario())
        finally:
            db.close()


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
                html_msg = format_dx_alert(received[-1], lang="es")
                assert "DIRECTO RF (0 saltos)" in html_msg
                assert "LU5TRP-7" in html_msg

            asyncio.run(scenario())
            top = db.get_top_dx(["LU4HNE-10"], hours=24)
            assert len(top) == 2
            assert db.get_chat_lang(1001) is None
            db.set_chat_lang(1001, "es")
            assert db.get_chat_lang(1001) == "es"
            db.set_chat_lang(1001, "en")
            assert db.get_chat_lang(1001) == "en"
        finally:
            db.close()
