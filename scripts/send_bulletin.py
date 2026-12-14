#!/usr/bin/env python3
"""
Script independiente para enviar boletines APRS (BLN0-BLN9 / grupos BLN1XXXX)
directamente por APRS-IS sin modificar interfaces ni firmware.

Uso rápido:
  # 1. Previsualizar (sin enviar nada):
  python scripts/send_bulletin.py --call LU4HNE --file scripts/bulletins.example.json --dry-run

  # 2. Enviar una sola vez por APRS-IS:
  python scripts/send_bulletin.py --call LU4HNE --file scripts/bulletins.example.json

  # 3. Enviar un boletín puntual por línea de comando:
  python scripts/send_bulletin.py --call LU4HNE --id BLN1 --text "Free APRS RF DX Telegram bot: @aprs_dx_bot (IGate/Digi alerts)"

  # 4. Repetir cada 6 horas (mínimo seguro: 1 hora):
  python scripts/send_bulletin.py --call LU4HNE --file scripts/bulletins.example.json --repeat-hours 6
"""

import argparse
import json
import os
import re
import socket
import sys
import time
from pathlib import Path
from typing import List, Tuple

MAX_BULLETIN_TEXT_LEN = 67
_BLN_ID_RE = re.compile(r"^BLN([0-9A-Z])([A-Z0-9]{0,5})$")
_CALLSIGN_RE = re.compile(r"^[A-Z0-9]{2,6}(?:-([0-9]{1,2}))?$")


def calc_aprs_passcode(callsign: str) -> int:
    """Calcula el passcode oficial de APRS-IS a partir del indicativo base (sin SSID)."""
    base = callsign.strip().upper().split("-", 1)[0]
    h = 0x73E2
    i = 0
    while i < len(base):
        h ^= ord(base[i]) << 8
        if i + 1 < len(base):
            h ^= ord(base[i + 1])
        i += 2
    return h & 0x7FFF


def validate_callsign(raw: str) -> str:
    call = raw.strip().upper()
    m = _CALLSIGN_RE.match(call)
    if not m:
        raise ValueError(f"Indicativo inválido: {raw!r} (ej: LU4HNE o LU4HNE-10)")
    if m.group(1) is not None and int(m.group(1)) > 15:
        raise ValueError(f"SSID fuera de rango (0-15): {raw!r}")
    return call


def format_bulletin_addressee(bln_id: str) -> str:
    """Valida el identificador de boletín (BLN0..BLN9, BLN1APRS, BLNA..BLNZ) y rellena a 9 caracteres."""
    clean = bln_id.strip().upper()
    if not _BLN_ID_RE.match(clean):
        raise ValueError(
            f"ID de boletín inválido: {bln_id!r}. "
            "Usá BLN0..BLN9 (general), BLN1GRUPO (grupo de hasta 5 chars) o BLNA..BLNZ (anuncio)."
        )
    return clean.ljust(9)


def validate_bulletin_text(text: str) -> str:
    clean = " ".join(text.strip().split())
    if not clean:
        raise ValueError("El texto del boletín no puede estar vacío.")
    if "{" in clean:
        raise ValueError(
            f"El texto no debe contener '{{' (los boletines APRS no llevan ACK): {clean!r}"
        )
    try:
        clean.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(
            f"Usá solo caracteres ASCII simples (sin tildes, ñ ni emojis) para compatibilidad con radios APRS: {clean!r}"
        ) from exc
    if len(clean) > MAX_BULLETIN_TEXT_LEN:
        raise ValueError(
            f"El boletín supera los {MAX_BULLETIN_TEXT_LEN} caracteres ({len(clean)} chars): {clean!r}"
        )
    return clean


def build_bulletin_line(callsign: str, bln_id: str, text: str, tocall: str = "APRS") -> str:
    """Construye la trama TNC2 oficial de boletín APRS 1.0.1."""
    src = validate_callsign(callsign)
    addr9 = format_bulletin_addressee(bln_id)
    body = validate_bulletin_text(text)
    dst = tocall.strip().upper()[:6] or "APRS"
    return f"{src}>{dst},TCPIP*::{addr9}:{body}"


def load_bulletins_from_file(path: Path) -> List[Tuple[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("bulletins", data) if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise ValueError(f"El archivo {path} debe contener una lista 'bulletins' no vacía.")
    out: List[Tuple[str, str]] = []
    for entry in items:
        bln_id = str(entry["id"])
        text = str(entry["text"])
        out.append((bln_id, text))
    return out


def send_bulletins_aprs_is(
    callsign: str,
    passcode: int,
    lines: List[str],
    host: str = "rotate.aprs2.net",
    port: int = 14580,
    delay_between_sec: float = 2.0,
) -> None:
    login = f"user {callsign} pass {passcode} vers aprs-bulletin-cli 1.0\r\n"
    print(f"[APRS-IS] Conectando a {host}:{port} como {callsign}...")

    with socket.create_connection((host, port), timeout=15.0) as sock:
        sock.settimeout(10.0)
        sock_file = sock.makefile("r", encoding="latin-1", errors="ignore")

        banner = sock_file.readline().strip()
        if banner:
            print(f"[APRS-IS] Banner: {banner}")

        sock.sendall(login.encode("ascii"))

        verified = False
        for _ in range(5):
            resp = sock_file.readline().strip()
            if not resp:
                break
            print(f"[APRS-IS] Respuesta: {resp}")
            if "logresp" in resp.lower():
                if " verified" in resp.lower():
                    verified = True
                break

        if not verified:
            raise RuntimeError(
                "APRS-IS no verificó el login (passcode incorrecto o rechazado). "
                "No se enviaron boletines."
            )

        for idx, tnc2 in enumerate(lines, start=1):
            sock.sendall((tnc2 + "\r\n").encode("ascii"))
            print(f"[TX {idx}/{len(lines)}] {tnc2}")
            if idx < len(lines):
                time.sleep(delay_between_sec)

        # Pequeña pausa antes de cerrar el socket TCP para asegurar entrega al servidor
        time.sleep(1.5)
    print("[APRS-IS] Envío completado y conexión cerrada.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Envía boletines APRS (BLN0-BLN9 / grupos) por APRS-IS sin tocar interfaces."
    )
    parser.add_argument(
        "--call",
        default=os.getenv("APRS_IS_USER", ""),
        help="Tu indicativo con o sin SSID (ej: LU4HNE o LU4HNE-10). También lee env APRS_IS_USER.",
    )
    parser.add_argument(
        "--passcode",
        type=int,
        default=None,
        help="Passcode APRS-IS numérico (opcional: si se omite, se calcula automáticamente).",
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Archivo JSON con la lista de boletines (ej: scripts/bulletins.example.json).",
    )
    parser.add_argument(
        "--id",
        dest="bln_id",
        default=None,
        help="ID de boletín puntual (ej: BLN1 o BLN1DX). Usar junto con --text.",
    )
    parser.add_argument(
        "--text",
        default=None,
        help="Texto del boletín puntual (máximo 67 caracteres ASCII).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("APRS_IS_HOST", "rotate.aprs2.net"),
        help="Servidor APRS-IS (default: rotate.aprs2.net).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("APRS_IS_PORT", "14580")),
        help="Puerto APRS-IS (default: 14580).",
    )
    parser.add_argument(
        "--repeat-hours",
        type=float,
        default=0.0,
        help="Repetir cada N horas (0 = enviar una sola vez; mínimo permitido si >0: 1.0 h).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo valida y muestra las tramas TNC2 sin conectarse ni transmitir.",
    )

    args = parser.parse_args()

    if not args.call:
        parser.error("Debés indicar tu indicativo con --call (ej: --call LU4HNE).")

    try:
        callsign = validate_callsign(args.call)
        passcode = args.passcode if args.passcode is not None else calc_aprs_passcode(callsign)

        pairs: List[Tuple[str, str]] = []
        if args.file:
            pairs.extend(load_bulletins_from_file(args.file))
        if args.bln_id or args.text:
            if not (args.bln_id and args.text):
                parser.error("--id y --text deben usarse juntos.")
            pairs.append((args.bln_id, args.text))

        if not pairs:
            parser.error("Indicá boletines con --file <json> o con --id y --text.")

        lines = [build_bulletin_line(callsign, bid, txt) for bid, txt in pairs]
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print("=== Vista previa de boletines APRS validados ===")
    for i, (pair, line) in enumerate(zip(pairs, lines), start=1):
        print(f"  {i}. [{pair[0].upper()}] ({len(pair[1])}/{MAX_BULLETIN_TEXT_LEN} chars)")
        print(f"     {line}")
    print(f"Passcode APRS-IS para {callsign}: {passcode}")

    if args.dry_run:
        print("\n[DRY-RUN] Validación OK. No se transmitió nada (quitá --dry-run para enviar).")
        return 0

    if args.repeat_hours > 0 and args.repeat_hours < 1.0:
        print("[ERROR] Por etiqueta APRS-IS, --repeat-hours debe ser >= 1.0 hora (recomendado 4-6 h).", file=sys.stderr)
        return 1

    try:
        while True:
            send_bulletins_aprs_is(
                callsign=callsign,
                passcode=passcode,
                lines=lines,
                host=args.host,
                port=args.port,
            )
            if args.repeat_hours <= 0:
                break
            wait_sec = int(args.repeat_hours * 3600)
            print(f"[INFO] Próximo envío en {args.repeat_hours:.1f} h ({wait_sec} s). Ctrl+C para detener.")
            time.sleep(wait_sec)
    except KeyboardInterrupt:
        print("\n[INFO] Detenido por el usuario.")
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
