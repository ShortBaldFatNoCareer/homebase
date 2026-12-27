"""Household time. The household day rolls over at 03:00, so a midnight chore still counts for today."""
from datetime import date, datetime, timedelta, timezone

ROLLOVER_HOUR = 3


def household_day(now: datetime) -> date:
    return now.date() if now.hour >= ROLLOVER_HOUR else now.date() - timedelta(days=1)


def utc_text(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def week_start(day: date) -> date:
    """Monday of the week that holds `day`."""
    return day - timedelta(days=day.weekday())


def is_quiet(now: datetime) -> bool:
    """True between 21:00 and 08:00, when nobody should be pinged."""
    return now.hour >= 21 or now.hour < 8
