"""Wilson's care log: has he been fed, walked and groomed, when, and by whom.

`at` is household-local ISO time with its offset. One action by two people is two rows sharing `at`.
"""
from datetime import date, datetime, timedelta

from . import away, chores, clock, db, points
from .errors import UserError

# kind: (emoji, shown word, points, paid times, per week instead of per day, what /undo calls it)
KINDS = {
    "fed": ("🍽️", "Fed", 2, 2, False, "Wilson's meal"),
    "walk": ("🦮", "Walked", 5, 3, False, "Wilson's walk"),
    "groom": ("🛁", "Groomed", 10, 1, True, "Wilson's grooming"),
}
MEAL_GAP = timedelta(hours=4)


class RecentlyFed(UserError):
    """Someone fed him not long ago. Log again with again=True after they confirm."""


def clock_time(at: str) -> str:
    when = datetime.fromisoformat(at)
    return f"{when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


def log(conn, kind: str, user_id: int, now: datetime, *, together: bool = False, again: bool = False) -> tuple[int, int]:
    """Record care, for every member if together. Returns (care id, points each)."""
    _, _, worth, cap, weekly, note = KINDS[kind]
    day = clock.household_day(now)
    since = clock.week_start(day) if weekly else day
    people = [m["user_id"] for m in db.members(conn)] if together else [user_id]
    with db.tx(conn):
        if kind == "fed" and not again:
            last = conn.execute("SELECT * FROM wilson_care WHERE kind='fed' AND undone=0 ORDER BY id DESC LIMIT 1").fetchone()
            if last and now - datetime.fromisoformat(last["at"]) < MEAL_GAP:
                raise RecentlyFed(f"{db.member_name(conn, last['user_id'])} fed him at {clock_time(last['at'])}. Log another meal?")
        paid = conn.execute(
            """SELECT COUNT(DISTINCT c.at) FROM wilson_care c JOIN ledger l ON l.ref='care:'||c.id
               WHERE c.kind=? AND c.undone=0 AND l.delta>0 AND c.local_date BETWEEN ? AND ?""",
            (kind, since.isoformat(), day.isoformat())).fetchone()[0]
        amount = worth if paid < cap else 0
        for person in people:
            care_id = conn.execute("INSERT INTO wilson_care(kind,user_id,at,local_date) VALUES(?,?,?,?)",
                                   (kind, person, now.isoformat(), day.isoformat())).lastrowid
            points.earn(conn, person, amount, "wilson", f"care:{care_id}", note, now)
    return care_id, amount


def undo(conn, care_id: int, now: datetime) -> str:
    """Take back one action (both people's, if shared). Returns what it was."""
    row = conn.execute("SELECT * FROM wilson_care WHERE id=?", (care_id,)).fetchone()
    if row is None or row["undone"]:
        raise UserError("That one is already undone.")
    if now - datetime.fromisoformat(row["at"]) > chores.UNDO_WINDOW:
        raise UserError("That's more than 48 hours old, so it stays.")
    note = KINDS[row["kind"]][5]
    with db.tx(conn):
        twins = conn.execute("SELECT id, rev FROM wilson_care WHERE kind=? AND at=? AND undone=0",
                             (row["kind"], row["at"])).fetchall()
        for twin in twins:
            if conn.execute("UPDATE wilson_care SET undone=1, rev=rev+1 WHERE id=? AND rev=? AND undone=0",
                            (twin["id"], twin["rev"])).rowcount:
                points.reverse(conn, f"care:{twin['id']}", f"Undid {note}", now)
    return note


def day_lines(conn, day: date) -> list[str]:
    rows = conn.execute("SELECT * FROM wilson_care WHERE local_date=? AND undone=0 ORDER BY id", (day.isoformat(),)).fetchall()
    parts = []
    for kind, (emoji, word, *_) in KINDS.items():
        times: dict[str, list[str]] = {}
        for row in rows:
            if row["kind"] == kind:
                times.setdefault(row["at"], []).append(db.member_name(conn, row["user_id"]))
        if times:  # the latest three keep the line short enough for the dashboard
            shown = list(times.items())[-3:]
            parts.append(f"{emoji} {word} " + ", ".join(f"{clock_time(at)} ({' and '.join(who)})" for at, who in shown))
    return [" · ".join(parts) or "Not logged yet today"]


def care_summary(conn, now: datetime) -> list[str]:
    return day_lines(conn, clock.household_day(now))


def dinner_unlogged(conn, day: date) -> bool:
    """True when the evening nudge is due: care is a habit lately, but no meal since 3 PM."""
    if away.household_away(conn, day):
        return False
    meals = conn.execute("SELECT at FROM wilson_care WHERE kind='fed' AND undone=0 AND local_date=?", (day.isoformat(),))
    if any(datetime.fromisoformat(row["at"]).hour >= 15 for row in meals):
        return False
    logged = conn.execute("SELECT COUNT(DISTINCT local_date) FROM wilson_care WHERE undone=0 AND local_date BETWEEN ? AND ?",
                          ((day - timedelta(days=6)).isoformat(), day.isoformat())).fetchone()[0]
    return logged >= 3
