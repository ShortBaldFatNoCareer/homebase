"""What's coming up for the two of you: events, bills due and time away. The calendar room's list and pictures read from here."""
import calendar
from datetime import date, timedelta

from . import away, bills, db, events, recur


def ahead(conn, today: date, first: date, last: date, countdowns: bool = False) -> list[tuple[date, str]]:
    """(day, line) for what happens from `first` to `last`, soonest first. Something that repeats is there once, on its next day.

    `countdowns` adds what is being counted down to within a year, however far past `last`.
    """
    rows = []
    for day, event in events.ahead(conn, first):
        far = countdowns and event["countdown"] and (day - today).days <= 365
        if day <= last or far:
            rows.append((max(day, first), event["time"] or "", event_line(event, day, today)))
    for bill, day in _bills(conn, first):
        if day <= last:
            rows.append((day, "", f"🧾 {bill['name']}"))
    for trip in away.ahead(conn, first):
        start, end = date.fromisoformat(trip["start"]), date.fromisoformat(trip["end"])
        if start <= last:
            until = f" until {end:%a %b} {end.day}" if end > start else ""
            rows.append((max(start, first), "", f"🧳 {_who(conn, trip)} away{until}"))
    return [(day, line) for day, _, line in sorted(rows)]


def by_day(conn, first: date, last: date) -> dict[date, list[tuple[str, str]]]:
    """day -> [(kind, title)] for a picture. Kinds are event, bill and away. What happens every day comes last, so it can't hide the rest."""
    due, trips, out = _bills(conn, first), away.ahead(conn, first), {}
    for day in (first + timedelta(days=n) for n in range((last - first).days + 1)):
        found = events.on_day(conn, day)
        daily = [("event", e["title"]) for e in found if e["rule"] in ("daily", "every:1")]
        rows = [("event", e["title"]) for e in found if e["rule"] not in ("daily", "every:1")]
        rows += [("bill", b["name"]) for b, _ in due if recur.occurs_on(b["rule"], date.fromisoformat(b["due"]), day)]
        rows += daily
        rows += [("away", f"{_who(conn, t)} away") for t in trips if t["start"] <= day.isoformat() <= t["end"]]
        if rows:
            out[day] = rows
    return out


def month_page(month: date) -> tuple[str, date, int]:
    """(title, first Sunday, weeks) of the page that shows the whole of `month`, which is given by its first day."""
    start = _sunday(month)
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    return f"{month:%B %Y}", start, (end - start).days // 7 + 1


def room_page(today: date) -> tuple[str, date, int]:
    """This month. In its last seven days, five weeks from this one, so the picture is never nearly over."""
    if today.month == (today + timedelta(days=7)).month:
        return month_page(today.replace(day=1))
    return f"{today:%b} / {today + timedelta(days=7):%b %Y}", _sunday(today), 5


def _sunday(day: date) -> date:
    return day - timedelta(days=(day.weekday() + 1) % 7)


def event_line(event, day: date, today: date) -> str:
    parts = [f"{events.clock_text(event['time'])} {event['title']}" if event["time"] else event["title"]]
    parts[0] += events.until(event, day)
    if event["location"]:
        parts.append(event["location"])
    if event["rule"] != "once":
        parts.append(recur.words(event["rule"], day))
    left = (day - today).days
    if event["countdown"] and left > 1:
        return " · ".join(["⏳ " + parts[0], *parts[1:], f"{left} days to go"])
    return " · ".join(parts)


def _bills(conn, day: date) -> list[tuple]:
    """(bill, its first due date on or after `day`). One still waiting from before is the dashboard's business."""
    found = ((b, recur.next_on(b["rule"], date.fromisoformat(b["due"]), day)) for b in bills.open_instances(conn))
    return [(bill, due) for bill, due in found if due]


def _who(conn, trip) -> str:
    return db.member_name(conn, trip["user_id"]) if trip["user_id"] else "Everyone"
