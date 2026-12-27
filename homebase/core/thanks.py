"""Thank-yous: one tap on a post about something your partner did. They earn nothing, on purpose."""
from datetime import datetime

from . import clock, db


def record(conn, message_id: int, sender: int, now: datetime) -> None:
    """One per person and post, so a double tap counts once."""
    with db.tx(conn):
        conn.execute("INSERT OR IGNORE INTO thanks VALUES(?,?,?)", (message_id, sender, clock.household_day(now).isoformat()))
