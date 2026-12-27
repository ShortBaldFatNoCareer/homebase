"""Top-level /undo: take back the caller's latest chore, meal, workout, project task or Wilson log, within 48 hours."""
from datetime import datetime, timezone

from . import care, chores, clock, fitness
from .errors import UserError


KINDS = "(l.ref LIKE 'chore:%' OR l.ref LIKE 'meal:%' OR l.ref LIKE 'project:%' OR l.ref LIKE 'care:%')"
STANDING = "NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)"


def _since(now: datetime) -> str:
    return clock.utc_text(now.astimezone(timezone.utc) - chores.UNDO_WINDOW)


def last(conn, user_id: int, now: datetime):
    """What /undo would take back, with its ref and note, or None."""
    row = conn.execute(f"""SELECT * FROM ledger l WHERE l.user_id=? AND l.created_at>=? AND {KINDS} AND {STANDING}
                           ORDER BY l.created_at DESC, l.id DESC LIMIT 1""", (user_id, _since(now))).fetchone()
    workout = _workout(conn, user_id, now)
    return workout if workout and (row is None or workout["created_at"] >= row["created_at"]) else row


def _workout(conn, user_id: int, now: datetime) -> dict | None:
    # from the log itself, because a short workout pays nothing. An earlier week is settled
    row = conn.execute("SELECT * FROM workouts WHERE user_id=? AND created_at>=? AND local_date>=? ORDER BY id DESC LIMIT 1",
                       (user_id, _since(now), clock.week_start(clock.household_day(now)).isoformat())).fetchone()
    # the time is in the ref because the database hands out a deleted workout's id again
    return row and {"ref": f"workout:{row['id']}:{row['created_at']}", "note": f"{row['kind']}, {row['minutes']} min",
                    "created_at": row["created_at"], "user_ids": [user_id]}


def recent(conn, user_id: int, now: datetime) -> list[dict]:
    """What this person can take back, whoever did it, newest first: ref, note and user_ids. Of the workouts, only their own latest."""
    found: dict[str, dict] = {}
    for row in conn.execute(f"SELECT * FROM ledger l WHERE l.created_at>=? AND {KINDS} AND {STANDING} ORDER BY l.created_at DESC, l.id DESC",
                            (_since(now),)):
        item = found.setdefault(key(conn, row["ref"]), {"ref": row["ref"], "note": row["note"], "user_ids": []})
        item["user_ids"].append(row["user_id"])
    workout = _workout(conn, user_id, now)
    return [*([workout] if workout else []), *found.values()]


def key(conn, ref: str) -> str:
    """The name of one thing done, whichever of the two people's ledger rows `ref` is from."""
    kind, item_id = ref.split(":")[:2]
    if kind == "care":  # shared care is a row each
        item_id = conn.execute("""SELECT MIN(b.id) FROM wilson_care a JOIN wilson_care b ON b.kind=a.kind AND b.at=a.at
                                  WHERE a.id=?""", (item_id,)).fetchone()[0]
    return f"{kind}:{item_id}"


def undo_last(conn, user_id: int, now: datetime) -> str:
    row = last(conn, user_id, now)
    if row is None:
        raise UserError("Nothing of yours from the last 48 hours to undo.")
    return take_back(conn, row["ref"], user_id, now)


def take_back(conn, ref: str, user_id: int, now: datetime) -> str:
    """Undo one thing that `last` or `recent` named. Once: a ref from before an undo doesn't reach what was done since."""
    kind, item_id, *rev = ref.split(":")
    if kind == "workout":
        row = _workout(conn, user_id, now)
        if row is None or row["ref"] != ref:
            raise UserError("That workout isn't your latest any more, or it was already undone.")
        fitness.undo_last(conn, user_id, now)
        return f"↩️ Undid {row['note']}."
    if conn.execute("SELECT 1 FROM ledger WHERE ref=?", (f"undo:{ref}",)).fetchone():
        raise UserError("That one was already undone.")
    if kind == "care":
        return f"↩️ Undid {care.undo(conn, int(item_id), now)}."
    if kind == "chore":
        return f"↩️ Undid {chores.undo(conn, int(item_id), now, int(rev[0]))}."
    note = conn.execute("SELECT note FROM ledger WHERE ref=?", (ref,)).fetchone()["note"]
    if kind == "meal":
        from . import meals
        meals.uncook(conn, int(item_id), now, int(rev[0]))
    else:
        from . import projects
        projects.reopen_task(conn, int(item_id), now)
    return f"↩️ Undid: {note or 'that one'}."
