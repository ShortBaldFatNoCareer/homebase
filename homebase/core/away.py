"""Time away: one person (user_id) or the whole household (user_id NULL). Both dates inclusive."""
from datetime import date, timedelta

from . import db
from .errors import UserError


def add(conn, user_id: int | None, start: date, end: date, today: date) -> None:
    if end < start:
        raise UserError("The end date is before the start date.")
    if start < today - timedelta(days=3):
        raise UserError("Time away can start at most 3 days ago.")
    if (end - start).days >= 30:
        raise UserError("Time away can be 30 days at most.")
    with db.tx(conn):
        conn.execute("INSERT INTO away(user_id,start,end) VALUES(?,?,?)", (user_id, start.isoformat(), end.isoformat()))


def cancel(conn, user_id: int | None, today: date) -> int:
    """End current time away as of yesterday and drop future ones. Returns how many changed."""
    t = today.isoformat()
    with db.tx(conn):
        changed = conn.execute("DELETE FROM away WHERE user_id IS ? AND start>=?", (user_id, t)).rowcount
        changed += conn.execute("UPDATE away SET end=? WHERE user_id IS ? AND start<? AND end>=?",
                                ((today - timedelta(days=1)).isoformat(), user_id, t, t)).rowcount
    return changed


def household_away(conn, day: date) -> bool:
    d = day.isoformat()
    return conn.execute("SELECT 1 FROM away WHERE user_id IS NULL AND ? BETWEEN start AND end", (d,)).fetchone() is not None


def is_away(conn, user_id: int, day: date) -> bool:
    """True if this person, or the whole household, is away."""
    d = day.isoformat()
    return conn.execute("SELECT 1 FROM away WHERE (user_id IS NULL OR user_id=?) AND ? BETWEEN start AND end", (user_id, d)).fetchone() is not None


def ahead(conn, day: date) -> list:
    """Time away that isn't over by `day`, soonest first."""
    return conn.execute("SELECT DISTINCT user_id, start, end FROM away WHERE end>=? ORDER BY start, end", (day.isoformat(),)).fetchall()
