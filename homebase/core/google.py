"""Keeping our events and a shared Google calendar the same. homebase/google.py does the talking.

Each round compares three things: our event, Google's, and what each side said when they last agreed (the google_events table).
A side that differs from its own last word is the side someone changed, so nothing depends on clocks or on Google writing things our way.
"""
import json
import re
import uuid
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

from . import db, events, recur

FIELDS = ("title", "location", "when")  # changed on one side each, both changes stay. On the same one, Google's stays


@dataclass(frozen=True)
class Item:
    """An event on Google. `content` is None for one we can't show."""
    id: str
    etag: str
    updated: str
    instance: bool
    content: dict | None
    skips: frozenset[str]


@dataclass(frozen=True)
class Push:
    """Something to do on Google: insert, patch, delete, or check whether a missing event is really gone."""
    kind: str
    event_id: int
    google_id: str
    body: dict | None = None
    ours: dict | None = None  # what we will have said once this is through
    etag: str = ""
    last: bool = False  # a delete that nothing has to be checked for afterwards
    again: bool = False  # an insert that may have arrived the first time


@dataclass
class Round:
    pushes: list[Push]
    news: list[str]  # a line for each change that came from Google
    touched: list[int]  # events whose copy in Discord is out of date
    first: bool  # the two calendars had never met


# ---- one event, both ways

def content(row) -> dict:
    length = row["minutes"] if row["time"] else row["days"]
    return {"title": row["title"], "location": row["location"], "when": [row["date"], row["time"], length, row["rule"]]}


def columns(said: dict) -> dict:
    """content() back to columns, for the fields it has."""
    out = {key: said[key] for key in ("title", "location") if key in said}
    if "when" in said:
        out["date"], out["time"], length, out["rule"] = said["when"]
        out |= {"minutes": length, "days": 1} if out["time"] else {"days": length}
    return out


def body(said: dict, tz: tzinfo, was: list | None = None) -> dict:
    """What to send Google for these fields, where `was` is Google's own "when". The nulls clear what a change between all day and a time leaves behind."""
    out = {google: said[ours] for ours, google in (("title", "summary"), ("location", "location")) if ours in said}
    if "when" in said:
        row = {"skips": "", "minutes": 60, **columns(said)}
        moments = events.start_end(row, date.fromisoformat(row["date"]), tz)
        for name, moment in zip(("start", "end"), moments):
            out[name] = ({"dateTime": moment.isoformat(), "timeZone": str(tz), "date": None} if row["time"] else
                         {"date": moment.date().isoformat(), "dateTime": None, "timeZone": None})
        if was is None or row["rule"] != was[3] or bool(row["time"]) != bool(was[1]):  # an end date is written differently for all day
            out["recurrence"] = events.recurrence(row, tz) or None
    return out


def _local(moment: dict, tz: tzinfo) -> tuple[date, str | None]:
    """The day and HH:MM of a Google start or original start, on our clock."""
    if "date" in moment:
        return date.fromisoformat(moment["date"]), None
    at = datetime.fromisoformat(moment["dateTime"]).astimezone(tz)
    return at.date(), f"{at:%H:%M}"


def _same_clock(moment: dict, start: dict) -> bool:
    """Whether an occurrence is at the time its series starts at, on the clock of the series. If not, it's left over from before the series moved."""
    if "date" in moment or "date" in start:
        return "date" in moment and "date" in start
    zone = ZoneInfo(start["timeZone"]) if start.get("timeZone") else None
    return len({datetime.fromisoformat(m["dateTime"]).astimezone(zone).time() for m in (moment, start)}) == 1


def _repeat(item: dict, day: date, at: str | None, tz: tzinfo) -> tuple[str, set[str]]:
    """(rule, dates left out). Raises ValueError for what we can't follow."""
    lines = item.get("recurrence") or []
    if not lines:
        return "once", set()
    zone = item["start"].get("timeZone")
    if at and zone and datetime.fromisoformat(item["start"]["dateTime"]).astimezone(ZoneInfo(zone)).date() != day:
        raise ValueError("repeats on other days in its own time zone")
    rules = [line[6:] for line in lines if line.startswith("RRULE:")]
    others = [line for line in lines if not line.startswith("RRULE:")]
    if len(rules) != 1 or not all(line.startswith("EXDATE") for line in others):
        raise ValueError("more than one repeat")

    def last_day(match) -> str:
        if len(match[1]) == 8 or at is None:
            return f"UNTIL={match[1][:8]}"
        end = datetime.strptime(match[1].rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc if match[1].endswith("Z") else tz)
        end = end.astimezone(tz)
        return f"UNTIL={end if f'{end:%H:%M}' >= at else end - timedelta(days=1):%Y%m%d}"

    skips = set()
    for line in others:
        head, _, values = line.partition(":")
        named = re.search(r"TZID=([^;:]+)", head)
        for value in values.split(","):
            moment = {"date": datetime.strptime(value[:8], "%Y%m%d").date().isoformat()}
            if "T" in value:
                source = timezone.utc if value.endswith("Z") else ZoneInfo(named[1]) if named else tz
                moment = {"dateTime": datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=source).isoformat()}
            if _same_clock(moment, item["start"]):
                skips.add(_local(moment, tz)[0].isoformat())
    return recur.from_rrule(re.sub(r"UNTIL=([0-9TZ]+)", last_day, rules[0]), day), skips


def read(item: dict, tz: tzinfo) -> Item:
    said, skips = None, set()
    try:
        if item.get("visibility") not in ("private", "confidential"):  # someone marked it as not for everyone
            (day, at), (end_day, _) = _local(item["start"], tz), _local(item["end"], tz)
            length = max(1, (end_day - day).days)
            if at:
                length = max(1, round((datetime.fromisoformat(item["end"]["dateTime"])
                                       - datetime.fromisoformat(item["start"]["dateTime"])).total_seconds() / 60))
            rule, skips = _repeat(item, day, at, tz)
            said = {"title": (item.get("summary") or "").strip()[:100].strip() or "(No title)",
                    "location": (item.get("location") or "").strip()[:100].strip(), "when": [day.isoformat(), at, length, rule]}
    except (KeyError, ValueError):  # ZoneInfo's error for an unknown zone is a KeyError
        pass
    return Item(item["id"], item.get("etag", ""), item.get("updated", ""), "recurringEventId" in item, said, frozenset(skips))


def snapshot(items: list[dict], tz: tzinfo) -> dict[str, Item]:
    """Everything on the calendar by id. One occurrence that was moved or cancelled is left out of its series, and a moved one is an event of its own."""
    found = {item["id"]: read(item, tz) for item in items if item.get("status") != "cancelled"}
    starts = {item["id"]: item["start"] for item in items if item["id"] in found}
    for item in items:
        series, one = found.get(item.get("recurringEventId")), found.get(item["id"])
        if not series or not series.content or "originalStartTime" not in item:
            continue
        day = _local(item["originalStartTime"], tz)[0].isoformat()
        usual = {**series.content, "when": [day, *series.content["when"][1:3], "once"]}
        if one and one.content == usual:  # only its colour or a guest's answer is different
            del found[one.id]
        elif _same_clock(item["originalStartTime"], starts[series.id]):
            found[series.id] = replace(series, skips=series.skips | {day})
    return found


# ---- a round

def pending(conn, today: date) -> bool:
    """Whether something changed here that Google doesn't know yet."""
    return bool(_new_here(conn, today)) or any(not link["active"] or content(link) != json.loads(link["ours"]) for link in _links(conn))


def _links(conn) -> list:
    return conn.execute("SELECT * FROM google_events g JOIN events e ON e.id=g.event_id").fetchall()


def _new_here(conn, today: date) -> list:
    linked = {row[0] for row in conn.execute("SELECT event_id FROM google_events")}
    return [row for _, row in events.ahead(conn, today) if row["id"] not in linked]


def compare(conn, calendar: str, found: dict[str, Item], today: date, tz: tzinfo) -> Round:
    """Take over what changed on Google, and say what to send there."""
    out = Round([], [], [], db.get_setting(conn, "google:calendar") != calendar)
    with db.tx(conn):
        if out.first:
            conn.execute("DELETE FROM google_events")
            db.set_setting(conn, "google:calendar", calendar)
        links = _links(conn)
        for link in links:
            _compare_one(conn, out, link, found.get(link["google_id"]), today, tz)
        known, new_here = {link["google_id"] for link in links}, _new_here(conn, today)
        for item in found.values():
            if item.id not in known and item.content:
                _take_in(conn, out, item, new_here, today, tz)
        for row in new_here:
            _insert(conn, out, row, tz)
    if out.first:
        out.news.clear()
    return out


def _take_in(conn, out: Round, item: Item, new_here: list, today: date, tz: tzinfo) -> None:
    """An event we haven't seen. One that both sides already have is tied together, and the past stays in Google."""
    said = item.content
    twin = next((r for r in new_here if (r["title"].casefold(), r["date"], r["time"], r["rule"])
                 == (said["title"].casefold(), *said["when"][:2], said["when"][3])), None)
    if twin:
        new_here.remove(twin)
        agreed = {**content(twin), "title": said["title"], **({} if said["location"] else {"location": ""})}  # as if only then a place was added
        _link(conn, twin["id"], replace(item, content=agreed), {**agreed, "title": twin["title"]})
        _merge(conn, out, next(link for link in _links(conn) if link["event_id"] == twin["id"]), item, today, tz)
        return
    row = {"minutes": 60, **columns(said), "skips": _text(item.skips)}
    if not events.next_day(row, today):
        return
    event_id = conn.execute("INSERT INTO events(title,date,time,minutes,days,location,rule,skips) "
                            "VALUES(:title,:date,:time,:minutes,:days,:location,:rule,:skips)", row).lastrowid
    _link(conn, event_id, item, said)
    out.touched.append(event_id)
    out.news.append(f"📅 {events.when(row, events.next_day(row, today))}: {row['title']}")


def _compare_one(conn, out: Round, link, item: Item | None, today: date, tz: tzinfo) -> None:
    event_id = link["event_id"]
    if not link["active"]:
        out.pushes.append(Push("delete", event_id, link["google_id"], last=item is None))  # even if the list doesn't have it, or not yet
    elif item is None and link["theirs"] is None:  # it never got there
        _insert(conn, out, link, tz)
    elif item is None:  # Google's list can lag behind, so ask before believing it
        out.pushes.append(Push("check", event_id, link["google_id"]))
    elif item.content is None:
        _gone(conn, out, link, today)
    elif item.updated >= link["updated"]:  # an older one is a list from before our last change
        _merge(conn, out, link, item, today, tz)


def _merge(conn, out: Round, link, item: Item, today: date, tz: tzinfo) -> None:
    event_id, now, ours = link["event_id"], content(link), json.loads(link["ours"])
    theirs, sent = json.loads(link["theirs"] or link["ours"]), json.loads(link["sent"] or "[]")
    for field in FIELDS:
        if item.content[field] != theirs[field] and item.content[field] in [said.get(field) for said in sent]:
            ours[field] = theirs[field] = item.content[field]  # our own words, back from a send whose answer got lost
    from_google = {f: item.content[f] for f in FIELDS if item.content[f] != theirs[f]}
    from_here = {f: now[f] for f in FIELDS if now[f] != ours[f] and f not in from_google}
    new = {**dict(link), **columns(from_google)}
    if "when" not in from_here:
        new["skips"] = _text(item.skips)
    if any(new[key] != link[key] for key in new):
        conn.execute("UPDATE events SET title=:title, location=:location, date=:date, time=:time, minutes=:minutes, days=:days, rule=:rule, "
                     "skips=:skips WHERE id=:event_id", new)
        out.touched.append(event_id)
        if lines := events.changes(link, new, today):
            out.news.append(f"✏️ {link['title']}: {', '.join(lines)}")
    _link(conn, event_id, item, {**ours, **from_google})
    waiting = sent if item.updated == link["updated"] else []  # what went out since Google last looked different
    if from_here and from_here not in waiting:
        waiting = [*waiting, from_here]
    conn.execute("UPDATE google_events SET sent=? WHERE event_id=?", (json.dumps(waiting), event_id))
    if not from_here:
        return
    out.pushes.append(Push("patch", event_id, item.id, body(from_here, tz, item.content["when"]), {**ours, **from_google, **from_here}, item.etag))


def _insert(conn, out: Round, row, tz: tzinfo) -> None:
    """The id is ours and stored first, so an answer that gets lost can't lead to a second copy."""
    row = dict(row)
    event_id, said = row.get("event_id", row["id"]), content(row)
    again = "google_id" in row
    if again:
        google_id, first_said = row["google_id"], json.loads(row["ours"])
    else:
        google_id, first_said = uuid.uuid4().hex, said
        conn.execute("INSERT INTO google_events(event_id,google_id,ours) VALUES(?,?,?)", (event_id, google_id, json.dumps(said)))
    sent = {key: value for key, value in body(said, tz).items() if value is not None}
    for name in ("start", "end"):
        sent[name] = {key: value for key, value in sent[name].items() if value is not None}
    if row["skips"]:
        sent["recurrence"] = events.recurrence(row, tz)
    out.pushes.append(Push("insert", event_id, google_id, {"id": google_id, **sent}, first_said, again=again))


def done(conn, push: Push, item: Item | None, today: date) -> Round:
    """Note what Google answered. None means that the event isn't there any more."""
    out = Round([], [], [], False)
    with db.tx(conn):
        link = next((row for row in _links(conn) if row["google_id"] == push.google_id), None)
        if link is None:
            return out
        if push.kind == "delete":
            if push.last:
                _unlink(conn, push.event_id)
        elif item is None:
            if link["active"]:
                _gone(conn, out, link, today)
        elif push.kind == "check":  # a changed day that fell back to its series still answers, as one of the series
            if link["instance"] and item.content != json.loads(link["theirs"]):
                _gone(conn, out, link, today)
        elif push.again:  # it may be the first one, and changed since. The next round compares it with what we said then
            _link(conn, push.event_id, replace(item, content=push.ours), push.ours)
        elif push.ours:
            _link(conn, push.event_id, item, push.ours)
    return out


def _link(conn, event_id: int, item: Item, ours: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO google_events(event_id,google_id,instance,ours,theirs,updated) VALUES(?,?,?,?,?,?)",
                 (event_id, item.id, item.instance, json.dumps(ours), json.dumps(item.content), item.updated))


def _unlink(conn, event_id: int) -> None:
    conn.execute("DELETE FROM google_events WHERE event_id=?", (event_id,))


def _gone(conn, out: Round, link, today: date) -> None:
    """Removed in Google, or made private there."""
    if events.next_day(link, today):
        out.news.append(f"🗑️ Removed {link['title']}")
    conn.execute("UPDATE events SET active=0 WHERE id=?", (link["event_id"],))
    _unlink(conn, link["event_id"])
    out.touched.append(link["event_id"])


def _text(skips) -> str:
    return ",".join(sorted(skips))
