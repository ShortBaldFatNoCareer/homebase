"""Notes Wilson carries from one of you to the other."""
from datetime import date, datetime, timedelta

from . import clock, db
from .errors import UserError


def partner(conn, sender: int) -> int:
    other = next((m["user_id"] for m in db.members(conn) if m["user_id"] != sender), None)
    if other is None:
        raise UserError("Wilson has nobody to carry it to yet. Add your partner with /join first.")
    return other


def clean(text: str) -> str:
    text = text.strip()[:500]
    if not text:
        raise UserError("Write a few words for Wilson to carry.")
    return text


def hold(conn, sender: int, text: str, now: datetime) -> None:
    """Keep a note for tomorrow morning's digest."""
    partner(conn, sender)
    conn.execute("INSERT INTO notes(sender,text,deliver_on,created_at) VALUES(?,?,?,?)",
                 (sender, clean(text), (clock.household_day(now) + timedelta(days=1)).isoformat(), clock.utc_text(now)))


def due(conn, today: date) -> list:
    return conn.execute("SELECT * FROM notes WHERE delivered=0 AND deliver_on<=? ORDER BY id", (today.isoformat(),)).fetchall()


def mark_delivered(conn, ids: list[int]) -> None:
    with db.tx(conn):
        conn.executemany("UPDATE notes SET delivered=1 WHERE id=?", [(i,) for i in ids])
