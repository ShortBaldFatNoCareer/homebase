"""Household calendar: one row per event or series, expanded on demand. Times are household-local wall time."""
import re
from datetime import date, datetime, time, timedelta, timezone, tzinfo

from . import db, recur
from .errors import UserError

REPEATS = ("once", "daily", "weekly", "every 2 weeks", "monthly", "yearly")
REMIND_BEFORE = timedelta(hours=1)


def rule_for(repeat: str, day: date) -> str:
    """A recurrence rule from a plain choice plus the first date."""
    return {"once": "once", "daily": "daily", "weekly": f"weekly:{recur.DAYS[day.weekday()]}", "every 2 weeks": "every:14",
            "monthly": f"monthly:{day.day}", "yearly": f"yearly:{day.month:02d}-{day.day:02d}"}[repeat]


def parse_time(text: str) -> str:
    """'7pm', '7:30 pm' or '19:00' -> 'HH:MM'."""
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", text.strip().lower().replace(" ", "").replace(".", ""))
    if match and (match[2] or match[3]):
        hour, minute, half = int(match[1]), int(match[2] or 0), match[3]
        if half:
            hour = hour % 12 + (12 if half == "pm" else 0) if 1 <= hour <= 12 else 24
        if hour < 24 and minute < 60:
            return f"{hour:02d}:{minute:02d}"
    raise UserError(f"I can't read the time \"{text}\". Try 7pm or 19:00.")


def clock_text(hhmm: str) -> str:
    hour, minute = int(hhmm[:2]), hhmm[3:]
    return f"{hour % 12 or 12}:{minute} {'PM' if hour >= 12 else 'AM'}"


def add(conn, title: str, day: date, today: date, *, at: str | None = None, minutes: int = 60, location: str = "",
        rule: str = "once", user_id: int | None = None, countdown: bool = False) -> int:
    title = title.strip()[:100]
    rule = recur.parse(rule, day)
    if not title:
        raise UserError("The event needs a title.")
    if not 1 <= minutes <= 1440:
        raise UserError("An event can last from 1 minute to 24 hours.")
    if rule == "once" and day < today:
        raise UserError("That date has already passed.")
    with db.tx(conn):
        return conn.execute(
            "INSERT INTO events(title,date,time,minutes,location,rule,created_by,countdown) VALUES(?,?,?,?,?,?,?,?)",
            (title, recur.on_or_after(rule, day).isoformat(), parse_time(at) if at else None, minutes,
             location.strip()[:100], rule, user_id, countdown)).lastrowid


def get(conn, event_id: int):
    row = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that event.")
    return row


def active(conn) -> list:
    return conn.execute("SELECT * FROM events WHERE active=1 ORDER BY date, time, title").fetchall()


def remove(conn, event_id: int):
    """Returns the row as it was, so the Discord mirror can be cleaned up."""
    with db.tx(conn):
        row = get(conn, event_id)
        if not conn.execute("UPDATE events SET active=0 WHERE id=? AND active=1", (event_id,)).rowcount:
            raise UserError("That event is already removed.")
    return row


def set_mirror(conn, event_id: int, discord_event_id: int, day: date) -> None:
    conn.execute("UPDATE events SET discord_event_id=?, mirrored_date=? WHERE id=?", (discord_event_id, day.isoformat(), event_id))


def _falls_on(row, day: date) -> bool:
    return recur.occurs_on(row["rule"], date.fromisoformat(row["date"]), day)


def on_day(conn, day: date) -> list:
    """All-day events first, then by time."""
    return sorted((r for r in active(conn) if _falls_on(r, day)), key=lambda r: (r["time"] or "", r["title"]))


def upcoming(conn, today: date, days: int = 7) -> list[tuple]:
    """(date, event row) pairs for `days` days starting today."""
    return [(day, row) for day in (today + timedelta(days=i) for i in range(days)) for row in on_day(conn, day)]


def start_end(row, day: date, tz: tzinfo) -> tuple[datetime, datetime]:
    """Aware start and end. All-day events run midnight to midnight."""
    if row["time"] is None:
        return datetime.combine(day, time(), tz), datetime.combine(day + timedelta(days=1), time(), tz)
    start = datetime.combine(day, time.fromisoformat(row["time"]), tz)
    end = (start.astimezone(timezone.utc) + timedelta(minutes=row["minutes"])).astimezone(tz)
    return start, end


def next_occurrence(row, now: datetime) -> date | None:
    """Date of the first occurrence that hasn't started yet."""
    day = max(date.fromisoformat(row["date"]), now.date())
    for _ in range(800):
        if _falls_on(row, day) and start_end(row, day, now.tzinfo)[0].timestamp() > now.timestamp():
            return day
        day += timedelta(days=1)
    return None


def describe_line(row) -> str:
    when = clock_text(row["time"]) if row["time"] else "All day"
    where = f" · {row['location']}" if row["location"] else ""
    return f"{when} {row['title']}{where}"


def summary(conn, today: date) -> list[str]:
    out = [f"📅 {describe_line(r)}" for r in on_day(conn, today)]
    out += [f"📅 Tomorrow: {describe_line(r)}" for r in on_day(conn, today + timedelta(days=1))]
    return out + [f"⏳ {title} in {days} days" for days, title in countdowns(conn, today)]


def countdowns(conn, today: date) -> list[tuple[int, str]]:
    """(days left, title) for countdown events after tomorrow and within a year, soonest first."""
    out = []
    for row in active(conn):
        if row["countdown"]:
            days = next((n for n in range(366) if _falls_on(row, today + timedelta(days=n))), 0)
            if days > 1:  # today and tomorrow have their own lines
                out.append((days, row["title"]))
    return sorted(out)


def due_reminders(conn, now: datetime) -> list[tuple]:
    """(event row, date) for timed events starting within the hour that haven't been announced."""
    out = []
    for day in (now.date(), now.date() + timedelta(days=1)):
        for row in on_day(conn, day):
            if row["time"] is None:
                continue
            left = start_end(row, day, now.tzinfo)[0].timestamp() - now.timestamp()
            if 0 < left <= REMIND_BEFORE.total_seconds() and db.get_setting(conn, f"event_reminder:{row['id']}:{day}") is None:
                out.append((row, day))
    return out


def mark_reminded(conn, event_id: int, day: date) -> None:
    db.set_setting(conn, f"event_reminder:{event_id}:{day}", 1)


# ---- .ics export

def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545: at most 75 octets per line, continuations start with a space, never split a character."""
    parts, current, size = [], "", 0
    for char in line:
        width = len(char.encode())
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += char
        size += width
    return "\r\n".join([*parts, current])


def _rrule(rule: str) -> str | None:
    kind, _, arg = rule.partition(":")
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


def _offset(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    return f"{'-' if minutes < 0 else '+'}{abs(minutes) // 60:02d}{abs(minutes) % 60:02d}"


def _vtimezone(tz: tzinfo, first_year: int, last_year: int) -> list[str]:
    """Every offset change in the range, listed one by one."""
    def block(at: datetime, before: timedelta) -> list[str]:
        local = at.astimezone(tz)
        kind = "DAYLIGHT" if local.dst() else "STANDARD"
        wall = at.astimezone(timezone(before))
        return [f"BEGIN:{kind}", f"DTSTART:{wall:%Y%m%dT%H%M%S}", f"TZOFFSETFROM:{_offset(before)}",
                f"TZOFFSETTO:{_offset(local.utcoffset())}", f"END:{kind}"]

    at = datetime(first_year, 1, 1, tzinfo=timezone.utc)
    offset = at.astimezone(tz).utcoffset()
    out = ["BEGIN:VTIMEZONE", f"TZID:{tz}", *block(at, offset)]
    while at.year <= last_year:
        later = at + timedelta(days=1)
        if later.astimezone(tz).utcoffset() != offset:
            step = at
            while step.astimezone(tz).utcoffset() == offset:
                step += timedelta(minutes=15)
            out += block(step, offset)
            offset = step.astimezone(tz).utcoffset()
        at = later
    return [*out, "END:VTIMEZONE"]


def to_ics(conn, now: datetime) -> str:
    """All active events. `now` supplies the household timezone and the export stamp."""
    tz, rows = now.tzinfo, active(conn)
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Homebase//EN", "CALSCALE:GREGORIAN"]
    if any(r["time"] for r in rows):
        out += _vtimezone(tz, min(int(r["date"][:4]) for r in rows), now.year + 5)
    stamp = f"{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"
    for row in rows:
        day = date.fromisoformat(row["date"])
        out += ["BEGIN:VEVENT", f"UID:event-{row['id']}@homebase", f"DTSTAMP:{stamp}", f"SUMMARY:{_escape(row['title'])}"]
        if row["time"]:
            start, end = start_end(row, day, tz)
            out += [f"DTSTART;TZID={tz}:{start:%Y%m%dT%H%M%S}", f"DTEND;TZID={tz}:{end:%Y%m%dT%H%M%S}"]
        else:
            out += [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
        if rrule := _rrule(row["rule"]):
            out.append(f"RRULE:{rrule}")
        if row["location"]:
            out.append(f"LOCATION:{_escape(row['location'])}")
        if row["note"]:
            out.append(f"DESCRIPTION:{_escape(row['note'])}")
        out.append("END:VEVENT")
    out.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in out)
