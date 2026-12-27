import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Config:
    token: str
    guild_id: int
    tz: ZoneInfo
    db_path: Path
    google_key: str = ""  # a service account's JSON key. Without these two there is just no Google Calendar
    google_calendar: str = ""


def _read_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def load() -> Config:
    _read_env_file(Path(".env"))
    token = os.environ.get("DISCORD_TOKEN", "")
    guild = os.environ.get("GUILD_ID", "")
    if not token:
        raise SystemExit("DISCORD_TOKEN is missing. Copy .env.example to .env and fill it in.")
    if not guild.isdigit():
        raise SystemExit("GUILD_ID is missing or not a number. Right-click your server and Copy Server ID.")
    try:
        tz = ZoneInfo(os.environ.get("TIMEZONE") or "America/New_York")
    except Exception:
        raise SystemExit("TIMEZONE is not valid. Use a name like America/New_York.") from None
    return Config(token, int(guild), tz, Path(os.environ.get("DB_PATH") or "data/homebase.db"),
                  os.environ.get("GOOGLE_SERVICE_ACCOUNT", "").strip(), os.environ.get("GOOGLE_CALENDAR_ID", "").strip())
