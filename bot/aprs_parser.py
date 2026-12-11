import re
from dataclasses import dataclass
from typing import Optional, Set, Tuple, List

import aprslib

from .geo import is_valid_coords

_CALLSIGN_RE = re.compile(r"^[A-Z0-9]{2,6}(?:-([0-9]{1,2}))?$")

# Prefijos de estaciones satelitales APRS conocidas (para etiquetarlas y no descartarlas por >2500 km)
_SATELLITE_PREFIXES = (
    "ARISS",
    "RS0ISS",
    "ISS",
    "PSAT",
    "NO44",
    "PCSAT",
    "SONATE",
    "IO117",
    "GREENCUBE",
    "AISAT",
)

# Formatos de paquete que representan la posición real de la estación transmisora
# (se excluyen 'object' e 'item' para evitar falsos DX por objetos creados a distancia)
_STATION_POS_FORMATS = {"uncompressed", "compressed", "mic-e"}


def normalize_callsign(raw: str) -> Optional[str]:
    """Normaliza y valida un indicativo AX.25 (ej. 'lu4hne-10' -> 'LU4HNE-10')."""
    if not raw:
        return None
    call = raw.strip().upper()
    m = _CALLSIGN_RE.match(call)
    if not m:
        return None
    ssid_str = m.group(1)
    if ssid_str is not None:
        ssid = int(ssid_str)
        if ssid < 0 or ssid > 15:
            return None
        base = call.split("-", 1)[0]
        return base if ssid == 0 else f"{base}-{ssid}"
    return call


@dataclass(frozen=True)
class RfReceptionMatch:
    """Un nodo monitoreado que recibió una trama por RF."""
    node_call: str
    role: str                    # "IGATE" o "DIGI"
    is_direct: bool              # True si no hubo digipeaters previos (0 saltos)
    via_digis: Tuple[str, ...]   # Digipeaters marcados con '*' antes de este nodo
    is_satellite: bool           # True si pasó por un satélite APRS (ej. ARISS)


@dataclass(frozen=True)
class ParsedAprsPacket:
    raw: str
    src_call: str
    dst_call: str
    path: Tuple[str, ...]
    latitude: Optional[float]
    longitude: Optional[float]
    comment: str
    symbol_table: str
    symbol: str
    pkt_format: str
    rf_matches: Tuple[RfReceptionMatch, ...]


def _is_satellite_token(token_no_star: str) -> bool:
    upper = token_no_star.upper()
    return any(upper == p or upper.startswith(p + "-") for p in _SATELLITE_PREFIXES)


def extract_rf_matches(
    src_call: str,
    path: Tuple[str, ...],
    monitored_nodes: Set[str],
) -> Tuple[RfReceptionMatch, ...]:
    """
    Determina qué nodos de `monitored_nodes` recibieron esta trama por RF real.

    Reglas APRS-IS:
    - Rechaza cualquier paquete que contenga TCPIP / TCPXX antes del constructo q.
    - Requiere constructo qAR (IGate RF->IS) o qAO (IGate solo RX RF->IS).
    - Si el IGate tras qAR/qAO está monitoreado:
        * Es directo (0 saltos) si no hay digipeaters usados ('*') distintos del propio IGate.
    - Si un digipeater usado ('*') antes de qAR/qAO está monitoreado (y no es el mismo IGate):
        * Es directo si no hubo ningún digipeater usado antes que él.
    """
    if not monitored_nodes or not path:
        return ()

    q_idx = -1
    q_code = ""
    for i, tok in enumerate(path):
        if len(tok) == 3 and tok[0] == "q" and tok[1] == "A":
            q_idx = i
            q_code = tok
            break

    # Solo qAR y qAO garantizan inyección desde RF real
    if q_idx == -1 or q_code not in ("qAR", "qAO"):
        return ()
    if q_idx + 1 >= len(path):
        return ()

    pre_q = [t.upper() for t in path[:q_idx]]
    for tok in pre_q:
        clean = tok.rstrip("*")
        if clean.startswith("TCPIP") or clean.startswith("TCPXX"):
            return ()

    igate_call = path[q_idx + 1].upper().rstrip("*")
    is_sat = any(_is_satellite_token(t.rstrip("*")) for t in pre_q)

    matches: List[RfReceptionMatch] = []

    # 1. Coincidencia como IGate receptor RF
    if igate_call in monitored_nodes and src_call != igate_call:
        used_digis = tuple(
            t.rstrip("*")
            for t in pre_q
            if t.endswith("*") and t.rstrip("*") != igate_call
        )
        matches.append(
            RfReceptionMatch(
                node_call=igate_call,
                role="IGATE",
                is_direct=(len(used_digis) == 0),
                via_digis=used_digis,
                is_satellite=is_sat,
            )
        )

    # 2. Coincidencia como Digipeater RF (cuando el nodo no es el mismo IGate)
    seen_digis = {igate_call}
    earlier_used: List[str] = []
    for tok in pre_q:
        if tok.endswith("*"):
            digi_call = tok.rstrip("*")
            if digi_call in monitored_nodes and digi_call not in seen_digis and digi_call != src_call:
                seen_digis.add(digi_call)
                matches.append(
                    RfReceptionMatch(
                        node_call=digi_call,
                        role="DIGI",
                        is_direct=(len(earlier_used) == 0),
                        via_digis=tuple(earlier_used),
                        is_satellite=is_sat,
                    )
                )
            earlier_used.append(digi_call)

    return tuple(matches)


def parse_tnc2_line(raw_line: str, monitored_nodes: Set[str]) -> Optional[ParsedAprsPacket]:
    """
    Parsea una línea TNC2 proveniente de APRS-IS.
    Devuelve None si es un comentario '#', línea malformada o sin posición válida.
    """
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return None
    if ":" not in line or ">" not in line:
        return None

    header, _payload = line.split(":", 1)
    if ">" not in header:
        return None
    src_raw, rest = header.split(">", 1)
    parts = [p.strip() for p in rest.split(",") if p.strip()]
    if not parts:
        return None

    src_call = src_raw.strip().upper()
    dst_call = parts[0].upper()
    path = tuple(parts[1:])

    # Chequeo rápido antes de invocar aprslib: solo procesar si es baliza de un nodo monitoreado
    # o si algún nodo monitoreado lo recibió por RF.
    is_node_self = src_call in monitored_nodes
    rf_matches = extract_rf_matches(src_call, path, monitored_nodes)
    if not is_node_self and not rf_matches:
        return None

    try:
        parsed = aprslib.parse(line)
    except Exception:
        return None

    pkt_format = str(parsed.get("format", "") or "").lower()
    if pkt_format not in _STATION_POS_FORMATS:
        return None

    lat = parsed.get("latitude")
    lon = parsed.get("longitude")
    if lat is None or lon is None:
        return None
    lat_f = float(lat)
    lon_f = float(lon)
    if not is_valid_coords(lat_f, lon_f):
        return None

    comment = str(parsed.get("comment", "") or "").strip()
    # Limpiar espacios/caracteres de control del comentario
    comment = " ".join(comment.split())[:140]

    return ParsedAprsPacket(
        raw=line,
        src_call=src_call,
        dst_call=dst_call,
        path=path,
        latitude=lat_f,
        longitude=lon_f,
        comment=comment,
        symbol_table=str(parsed.get("symbol_table", "/") or "/"),
        symbol=str(parsed.get("symbol", ">") or ">"),
        pkt_format=pkt_format,
        rf_matches=rf_matches,
    )


def build_aprs_is_filter(
    monitored_nodes: Set[str],
    chunk_size: int = 15,
    max_explicit_nodes: int = 20,
) -> str:
    """
    Genera una cadena de filtro APRS-IS optimizada para los nodos monitoreados:
    - Hasta 20 nodos: filtro explícito ultra-liviano e/<nodos> d/<nodos> b/<nodos>
    - Más de 20 nodos: cambia automáticamente a 't/p' (solo paquetes de posición)
      para no exceder el límite de longitud del filtro de APRS-IS y escalar a miles de nodos.
    """
    if not monitored_nodes:
        return ""
    if len(monitored_nodes) > max_explicit_nodes:
        return "t/p"
    sorted_nodes = sorted(monitored_nodes)
    clauses: List[str] = []
    for i in range(0, len(sorted_nodes), chunk_size):
        chunk = "/".join(sorted_nodes[i : i + chunk_size])
        clauses.append(f"e/{chunk}")
        clauses.append(f"d/{chunk}")
        clauses.append(f"b/{chunk}")
    return " ".join(clauses)
