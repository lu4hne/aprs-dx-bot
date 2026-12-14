import math

EARTH_RADIUS_KM = 6371.0088
KM_PER_MILE = 1.609344

_COMPASS_16_ES = (
    "N", "NNE", "NE", "ENE",
    "E", "ESE", "SE", "SSE",
    "S", "SSO", "SO", "OSO",
    "O", "ONO", "NO", "NNO",
)

_COMPASS_16_EN = (
    "N", "NNE", "NE", "ENE",
    "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW",
    "W", "WNW", "NW", "NNW",
)


def is_valid_coords(lat: float, lon: float) -> bool:
    """Valida coordenadas geográficas reales, descartando NaN, fuera de rango y (0,0) sin fix GPS."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    if lat < -90.0 or lat > 90.0 or lon < -180.0 or lon > 180.0:
        return False
    if abs(lat) < 0.0001 and abs(lon) < 0.0001:
        return False
    return True


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia geodésica en kilómetros usando la fórmula de Haversine."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Azimut inicial en grados (0° = Norte, 90° = Este, 180° = Sur, 270° = Oeste)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lam = math.radians(lon2 - lon1)

    y = math.sin(d_lam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lam)
    deg = math.degrees(math.atan2(y, x))
    return (deg + 360.0) % 360.0


def compass_label(degrees: float, lang: str = "es") -> str:
    """Convierte un azimut en grados a rosa de los vientos de 16 puntos (ES/EN)."""
    idx = int(((degrees % 360.0) + 11.25) // 22.5) % 16
    table = _COMPASS_16_ES if lang == "es" else _COMPASS_16_EN
    return table[idx]


def km_to_miles(km: float) -> float:
    return km / KM_PER_MILE


def miles_to_km(miles: float) -> float:
    return miles * KM_PER_MILE


def format_distance(km: float, units: str = "km", decimals: int = 1) -> str:
    if units == "mi":
        return f"{km_to_miles(km):.{decimals}f} mi"
    return f"{km:.{decimals}f} km"
