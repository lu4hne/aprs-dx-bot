import os
from dataclasses import dataclass


def _get_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    aprs_is_host: str = "rotate.aprs2.net"
    aprs_is_port: int = 14580
    aprs_is_user: str = "N0CALL"
    aprs_is_passcode: str = "-1"
    db_path: str = "data/aprs_dx.db"
    default_distance_km: float = 100.0
    default_cooldown_min: int = 30
    max_terrestrial_km: float = 2500.0
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError(
                "Falta la variable de entorno TELEGRAM_BOT_TOKEN. "
                "Copiá .env.example a .env y pegá el token de @BotFather."
            )
        user = os.getenv("APRS_IS_USER", "N0CALL").strip().upper() or "N0CALL"
        return cls(
            telegram_bot_token=token,
            aprs_is_host=os.getenv("APRS_IS_HOST", "rotate.aprs2.net").strip() or "rotate.aprs2.net",
            aprs_is_port=_get_int("APRS_IS_PORT", 14580),
            aprs_is_user=user,
            aprs_is_passcode=os.getenv("APRS_IS_PASSCODE", "-1").strip() or "-1",
            db_path=os.getenv("DB_PATH", "data/aprs_dx.db").strip() or "data/aprs_dx.db",
            default_distance_km=_get_float("DEFAULT_DISTANCE_KM", 100.0),
            default_cooldown_min=_get_int("DEFAULT_COOLDOWN_MIN", 30),
            max_terrestrial_km=_get_float("MAX_TERRESTRIAL_KM", 2500.0),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        )
