"""Recurrence rules: once | daily | every:N | weekly:mon,thu | monthly:15 | yearly:03-14"""
import calendar
from datetime import date, timedelta

from .errors import UserError

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
HELP = "Use: once, daily, every:3, weekly:mon,thu, monthly:15 or yearly:03-14"


def parse(text: str) -> str:
    """Validate and normalise what a person typed. Raises UserError."""
    raw = text.strip().lower().replace(" ", "")
    kind, _, arg = raw.partition(":")
    try:
        if kind in ("once", "daily") and not arg:
            return kind
        if kind == "every" and 1 <= int(arg) <= 365:
            return f"every:{int(arg)}"
        if kind == "weekly" and arg:
            picked = {DAYS.index(d[:3]) for d in arg.split(",") if d}
            if picked:
                return "weekly:" + ",".join(DAYS[i] for i in sorted(picked))
        if kind == "monthly" and 1 <= int(arg) <= 31:
            return f"monthly:{int(arg)}"
        if kind == "yearly":
            month, day = (int(p) for p in arg.split("-"))
            date(2024, month, day)
            return f"yearly:{month:02d}-{day:02d}"
    except ValueError:
        pass
    raise UserError(f"I don't understand the schedule \"{text}\". {HELP}.")


def _month_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def on_or_after(rule: str, day: date) -> date:
    """First date matching the rule on or after `day`. once, daily and every:N match any day."""
    kind, _, arg = rule.partition(":")
    if kind == "weekly":
        wanted = {DAYS.index(d) for d in arg.split(",")}
        while day.weekday() not in wanted:
            day += timedelta(days=1)
        return day
    if kind == "monthly":
        hit = _month_day(day.year, day.month, int(arg))
        if hit < day:
            year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
            hit = _month_day(year, month, int(arg))
        return hit
    if kind == "yearly":
        month, dom = (int(p) for p in arg.split("-"))
        hit = _month_day(day.year, month, dom)
        return hit if hit >= day else _month_day(day.year + 1, month, dom)
    return day


def next_after(rule: str, due: date, done: date) -> date | None:
    """Due date following an instance due on `due` and finished on `done`. None when it doesn't repeat."""
    kind, _, arg = rule.partition(":")
    if kind == "once":
        return None
    if kind == "every":
        return done + timedelta(days=int(arg))
    return on_or_after(rule, max(due, done) + timedelta(days=1))


def occurs_on(rule: str, start: date, day: date) -> bool:
    """For calendar events: does a series starting on `start` fall on `day`?"""
    if day < start:
        return False
    kind, _, arg = rule.partition(":")
    if kind == "once" or day == start:
        return day == start
    if kind == "every":
        return (day - start).days % int(arg) == 0
    return on_or_after(rule, day) == day


def describe(rule: str) -> str:
    kind, _, arg = rule.partition(":")
    if kind == "every":
        return "every day" if arg == "1" else f"every {arg} days"
    if kind == "weekly":
        return "every " + ", ".join(d.capitalize() for d in arg.split(","))
    if kind == "monthly":
        return f"monthly on day {arg}"
    if kind == "yearly":
        return f"yearly on {arg}"
    return {"once": "one time", "daily": "every day"}[kind]
