"""Recurrence rules: once | daily | every:N | weekly:mon,thu | monthly:15 | yearly:03-14"""
import calendar
import re
from datetime import date, timedelta

from .errors import UserError

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
HELP = "Try: every day, every week, mondays, every 3 days, monthly or once"


def _weekday(word: str) -> str | None:
    """"thu", "thurs", "thursday" or "thursdays" -> "thu"."""
    names = ("mondays", "tuesdays", "wednesdays", "thursdays", "fridays", "saturdays", "sundays")
    return next((n[:3] for n in names if len(word) >= 3 and n.startswith(word)), None)


def _words(text: str, day: date | None) -> str | None:
    """Plain words -> rule syntax, or None. `day` is what "weekly", "monthly" and "yearly" hang on."""
    words = [w for w in re.split(r"[\s,&]+", text.lower()) if w not in ("", "and", "every", "on", "the")]
    said = " ".join(words)
    if said in ("once", "one time", "just once"):
        return "once"
    if said in ("day", "daily", "everyday"):
        return "daily"
    if said in ("other day", "other week"):
        return "every:2" if said == "other day" else "every:14"
    if day and said in ("week", "weekly"):
        return f"weekly:{DAYS[day.weekday()]}"
    if day and said in ("month", "monthly"):
        return f"monthly:{day.day}"
    if day and said in ("year", "yearly"):
        return f"yearly:{day.month:02d}-{day.day:02d}"
    if match := re.fullmatch(r"(\d+) (day|week)s?", said):
        return f"every:{int(match[1]) * (7 if match[2] == 'week' else 1)}"
    if match := re.fullmatch(r"month(?:ly)?(?: day)? (\d+)(?:st|nd|rd|th)?", said):
        return f"monthly:{match[1]}"
    if match := re.fullmatch(r"year(?:ly)? (\d+-\d+)", said):
        return f"yearly:{match[1]}"
    picked = [_weekday(w) for w in words]
    return "weekly:" + ",".join(picked) if picked and all(picked) else None


def parse(text: str, day: date | None = None) -> str:
    """Validate and normalise what a person typed. Raises UserError."""
    raw = _words(text, day) or text.strip().lower().replace(" ", "")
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


def next_on(rule: str, start: date, day: date) -> date | None:
    """For calendar events: when a series starting on `start` first falls on or after `day`."""
    if day <= start:
        return start
    kind, _, arg = rule.partition(":")
    if kind == "once":
        return None
    if kind == "every":
        return day + timedelta(days=(start - day).days % int(arg))
    return on_or_after(rule, day)


def occurs_on(rule: str, start: date, day: date) -> bool:
    return day >= start and next_on(rule, start, day) == day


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


def moved(rule: str, day: date) -> str:
    """The same rhythm hung on another day: monthly on the 15th becomes monthly on the 20th. Several weekdays stay as they are."""
    kind, _, arg = rule.partition(":")
    if kind == "monthly":
        return f"monthly:{day.day}"
    if kind == "yearly":
        return f"yearly:{day.month:02d}-{day.day:02d}"
    return f"weekly:{DAYS[day.weekday()]}" if kind == "weekly" and "," not in arg else rule


def words(rule: str, day: date) -> str:
    """The rule as a person would put it, given a day it falls on. `parse` reads it back as the same schedule."""
    plain = ("once", "every day", "every week", "every 2 weeks", "every month", "every year", describe(rule))
    for text in plain:
        try:
            if parse(text, day) == rule:
                return text
        except UserError:
            pass
    return describe(rule)
