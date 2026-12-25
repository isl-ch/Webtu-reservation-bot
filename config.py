from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    telegram_token: str
    authorized_user_id: int
    database_path: Path
    timezone: str
    webetu_username: str | None
    webetu_password: str | None
    webetu_wilaya: str | None
    webetu_residence: str | None
    dry_run: bool
    log_level: str
    onou_signing_key: str | None = None
    run_minutes: int = 20
    credentials_path: Path | None = None
    credentials_key_path: Path | None = None
    access_password_hash: str | None = None

    @classmethod
    def load(cls) -> "Settings":
        base = Path(__file__).resolve().parent
        load_dotenv(base / ".env", interpolate=False)
        run_minutes = int(os.getenv("BOT_RUN_MINUTES", "20"))
        if run_minutes < 0:
            raise ValueError("BOT_RUN_MINUTES must be zero (continuous) or a positive number")
        return cls(
            telegram_token=_required("TELEGRAM_BOT_TOKEN"),
            authorized_user_id=int(_required("AUTHORIZED_TELEGRAM_USER_ID")),
            database_path=base / os.getenv("DATABASE_PATH", "webetu_bot.sqlite3"),
            timezone=os.getenv("TIMEZONE", "Africa/Algiers"),
            webetu_username=os.getenv("WEBETU_USERNAME") or None,
            webetu_password=os.getenv("WEBETU_PASSWORD") or None,
            webetu_wilaya=os.getenv("WEBETU_WILAYA") or None,
            webetu_residence=os.getenv("WEBETU_RESIDENCE") or None,
            dry_run=_bool("WEBETU_DRY_RUN", True),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            onou_signing_key=os.getenv("WEBETU_ONOU_SIGNING_KEY") or None,
            run_minutes=run_minutes,
            credentials_path=base / os.getenv("WEBETU_CREDENTIALS_PATH", ".secrets/webetu.enc"),
            credentials_key_path=base / os.getenv("WEBETU_CREDENTIALS_KEY_PATH", ".secrets/webetu.key"),
            access_password_hash=os.getenv("BOT_ACCESS_PASSWORD_HASH") or None,
        )

