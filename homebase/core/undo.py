"""Top-level /undo: take back the caller's latest chore, meal, project task or Wilson log, within 48 hours."""
from datetime import datetime, timezone

from . import care, chores, clock
from .errors import UserError


def last(conn, user_id: int, now: datetime):
    """The newest ledger row /undo would take back, or None."""
    since = clock.utc_text(now.astimezone(timezone.utc) - chores.UNDO_WINDOW)
    return conn.execute(
        """SELECT * FROM ledger l WHERE l.user_id=? AND l.created_at>=?
           AND (l.ref LIKE 'chore:%' OR l.ref LIKE 'meal:%' OR l.ref LIKE 'project:%' OR l.ref LIKE 'care:%')
           AND NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)
           ORDER BY l.created_at DESC, l.id DESC LIMIT 1""", (user_id, since)).fetchone()


def undo_last(conn, user_id: int, now: datetime) -> str:
    row = last(conn, user_id, now)
    if row is None:
        raise UserError("Nothing of yours from the last 48 hours to undo.")
    kind, item_id, *rev = row["ref"].split(":")
    if kind == "care":
        return f"↩️ Undid {care.undo(conn, int(item_id), now)}."
    if kind == "chore":
        return f"↩️ Undid {chores.undo(conn, int(item_id), now, int(rev[0]))}."
    if kind == "meal":
        from . import meals
        meals.uncook(conn, int(item_id), now)
    else:
        from . import projects
        projects.reopen_task(conn, int(item_id), now)
    return f"↩️ Undid: {row['note'] or 'that one'}."
