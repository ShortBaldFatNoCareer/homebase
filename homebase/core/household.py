"""Who lives here, and what /me shows about them."""
from datetime import date, datetime

from . import achievements, clock, db, points
from .errors import UserError

MAX_MEMBERS = 2


def join(conn, actor_id: int, user_id: int, name: str, now: datetime, can_manage: bool = False) -> None:
    """Add `user_id`. The first person adds themselves and needs Manage Server; a member adds the second."""
    with db.tx(conn):
        ids = [m["user_id"] for m in db.members(conn)]
        if user_id in ids:
            raise UserError(f"{db.member_name(conn, user_id)} is already in.")
        if len(ids) >= MAX_MEMBERS:
            raise UserError("This household already has two people.")
        if not ids:
            if actor_id != user_id or not can_manage:
                raise UserError("The first person to join needs the Manage Server permission and joins with /join.")
        elif actor_id not in ids:
            raise UserError("Ask the person who's already in to add you with /join.")
        conn.execute("INSERT INTO members(user_id,name,joined_at) VALUES(?,?,?)", (user_id, name, clock.utc_text(now)))


def profile(conn, user_id: int, today: date) -> dict:
    xp = points.xp(conn, user_id)
    level = points.level(xp)
    return {
        "name": db.member_name(conn, user_id),
        "level": level,
        "into_level": xp - points.xp_for_level(level),
        "level_size": points.xp_for_level(level + 1) - points.xp_for_level(level),
        "balance": points.balance(conn, user_id),
        "days": points.week_days(conn, [user_id], today),
        "streak": points.best_streak(conn, user_id),
        "run": points.streak(conn, user_id, today),
        "badges": achievements.earned(conn, user_id),
        "upcoming": achievements.upcoming(conn, user_id, today),
        "history": points.history(conn, user_id, 8),
    }
