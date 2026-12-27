"""Recurrence rules: once | daily | every:N | weekly:mon,thu | monthly:15 | yearly:03-14

Calendar events have one more, rrule:FREQ=..., for what Google Calendar can do and these can't, like the first Friday of the month
or a class that ends in March. People can't type it. Its UNTIL is a plain date.
"""
import calendar
import re
from datetime import date, datetime, time, timedelta
from functools import lru_cache

from dateutil.rrule import rrulestr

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
    if kind == "rrule":
        found = _series(arg, start).after(datetime.combine(day, time()), inc=True)
        return found.date() if found else None
    return on_or_after(rule, day)


@lru_cache(256)
def _series(rrule: str, start: date):
    return rrulestr(rrule, dtstart=datetime.combine(start, time()), cache=True)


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
    if kind == "rrule":
        return _describe_rrule(arg)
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


# ---- the calendar standard's own notation

def to_rrule(rule: str) -> str | None:
    kind, _, arg = rule.partition(":")
    if kind == "rrule":
        return arg
    if kind == "daily":
        return "FREQ=DAILY"
    if kind == "every":
        return f"FREQ=DAILY;INTERVAL={arg}"
    if kind == "weekly":
        return "FREQ=WEEKLY;BYDAY=" + ",".join(d[:2].upper() for d in arg.split(","))
    # days some months lack: take the last of the candidates that exists, matching our clamping
    if kind == "monthly":
        if int(arg) <= 28:
            return f"FREQ=MONTHLY;BYMONTHDAY={arg}"
        return f"FREQ=MONTHLY;BYMONTHDAY={','.join(map(str, range(28, int(arg) + 1)))};BYSETPOS=-1"
    if kind == "yearly":
        month, day = (int(p) for p in arg.split("-"))
        if (month, day) == (2, 29):
            return "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=28,29;BYSETPOS=-1"
        return f"FREQ=YEARLY;BYMONTH={month};BYMONTHDAY={day}"
    return None


def from_rrule(text: str, start: date) -> str:
    """One of our own rules if it means the same, otherwise rrule:... Raises ValueError for one we can't follow."""
    said = dict(part.split("=", 1) for part in text.upper().strip(";").split(";"))
    freq, every = said.get("FREQ"), int(said.get("INTERVAL", 1))
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") or every < 1 or said.keys() & {"BYHOUR", "BYMINUTE", "BYSECOND"}:
        raise ValueError("not a repeat by the day")
    rest = {key: value for key, value in said.items() if key not in ("FREQ", "INTERVAL", "WKST")}
    codes = {day[:2].upper(): day for day in DAYS}
    if freq == "DAILY" and not rest and every <= 365:
        return "daily" if every == 1 else f"every:{every}"
    if freq == "WEEKLY" and rest.keys() <= {"BYDAY"}:
        picked = [codes.get(code) for code in rest["BYDAY"].split(",")] if rest else [DAYS[start.weekday()]]
        if every == 1 and all(picked):
            return parse("weekly:" + ",".join(picked))
        if picked == [DAYS[start.weekday()]] and every * 7 <= 365:
            return f"every:{every * 7}"
    if every == 1 and freq in ("MONTHLY", "YEARLY"):
        day = rest.get("BYMONTHDAY", str(start.day)).split(",")[-1]
        rule = f"monthly:{day}" if freq == "MONTHLY" else f"yearly:{rest.get('BYMONTH', start.month)}-{day}"
        try:
            ours = dict(part.split("=") for part in to_rrule(parse(rule)).split(";")[1:])
        except UserError:
            ours = {}
        if rest == ours or ("BYSETPOS" not in ours and rest.items() <= ours.items()):
            return parse(rule)
    if next_on(f"rrule:{text}", start, start + timedelta(days=1)) is None and "COUNT" not in said and "UNTIL" not in said:
        raise ValueError("never happens again")
    return f"rrule:{text}"


def _describe_rrule(text: str) -> str:
    said = dict(part.split("=", 1) for part in text.upper().split(";"))
    unit, every = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}[said["FREQ"]], said.get("INTERVAL", "1")
    out = f"every {unit}" if every == "1" else f"every {every} {unit}s"
    days = []
    for code in filter(None, said.get("BYDAY", "").split(",")):
        nth = said.get("BYSETPOS", "") if len(code) == 2 else code[:-2]
        word = {"": "", "1": "first ", "2": "second ", "3": "third ", "4": "fourth ", "5": "fifth ", "-1": "last "}.get(nth.lstrip("+"), f"{nth} ")
        days.append(word + next(day for day in DAYS if day.startswith(code[-2:].lower())).capitalize())
    if days:
        out += " on " + ", ".join(days)
    if "UNTIL" in said:
        last = date.fromisoformat(said["UNTIL"][:8])
        out += f" until {last:%b} {last.day}, {last.year}"
    if "COUNT" in said:
        out += f", {said['COUNT']} times"
    return out if len(out) <= 60 else out[:59] + "…"  # it has to fit the box in the form
