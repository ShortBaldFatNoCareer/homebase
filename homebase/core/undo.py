"""Top-level /undo: take back the caller's latest chore, meal, workout, project task or Wilson log, within 48 hours."""
from datetime import datetime, timezone

from . import care, chores, clock, fitness
from .errors import UserError


def last(conn, user_id: int, now: datetime):
    """What /undo would take back, with its ref and note, or None."""
    since = clock.utc_text(now.astimezone(timezone.utc) - chores.UNDO_WINDOW)
    row = conn.execute(
        """SELECT * FROM ledger l WHERE l.user_id=? AND l.created_at>=?
           AND (l.ref LIKE 'chore:%' OR l.ref LIKE 'meal:%' OR l.ref LIKE 'project:%' OR l.ref LIKE 'care:%')
           AND NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)
           ORDER BY l.created_at DESC, l.id DESC LIMIT 1""", (user_id, since)).fetchone()
    # from the log itself, because a short workout pays nothing. An earlier week is settled
    workout = conn.execute("SELECT * FROM workouts WHERE user_id=? AND created_at>=? AND local_date>=? ORDER BY id DESC LIMIT 1",
                           (user_id, since, clock.week_start(clock.household_day(now)).isoformat())).fetchone()
    if workout and (row is None or workout["created_at"] >= row["created_at"]):
        return {"ref": f"workout:{workout['id']}", "note": f"{workout['kind']}, {workout['minutes']} min"}
    return row


def undo_last(conn, user_id: int, now: datetime) -> str:
    row = last(conn, user_id, now)
    if row is None:
        raise UserError("Nothing of yours from the last 48 hours to undo.")
    kind, item_id, *rev = row["ref"].split(":")
    if kind == "care":
        return f"↩️ Undid {care.undo(conn, int(item_id), now)}."
    if kind == "workout":
        fitness.undo_last(conn, user_id, now)
        return f"↩️ Undid {row['note']}."
    if kind == "chore":
        return f"↩️ Undid {chores.undo(conn, int(item_id), now, int(rev[0]))}."
    if kind == "meal":
        from . import meals
        meals.uncook(conn, int(item_id), now)
    else:
        from . import projects
        projects.reopen_task(conn, int(item_id), now)
    return f"↩️ Undid: {row['note'] or 'that one'}."
