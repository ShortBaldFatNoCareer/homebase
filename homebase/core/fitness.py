"""Workouts, their points, weekly targets and the private weight log."""
import math
from datetime import date, datetime, timedelta

from . import clock, db, points
from .errors import UserError

KINDS = ("Walk", "Run", "Gym", "Cycling", "Swim", "Yoga", "Sport", "Other")
MIN_MINUTES, DAY_POINTS, PAID_DAYS, TARGET_BONUS = 10, 10, 5, 15


def log(conn, user_id: int, kind: str, minutes: int, note: str, now: datetime) -> dict:
    """Record a workout and pay whatever it newly qualifies for."""
    if not 1 <= minutes <= 600:
        raise UserError("Minutes should be between 1 and 600.")
    day = clock.household_day(now)
    with db.tx(conn):
        workout_id = conn.execute("INSERT INTO workouts(user_id,kind,minutes,note,local_date,created_at) VALUES(?,?,?,?,?,?)",
                                  (user_id, kind.strip()[:40] or "Workout", minutes, note.strip()[:200], day.isoformat(), clock.utc_text(now))).lastrowid
        before = points.balance(conn, user_id)
        bonus = _sync(conn, user_id, day, now)
        return {"id": workout_id, "points": points.balance(conn, user_id) - before, "bonus": bonus,
                "days": week_count(conn, user_id, day), "target": target(conn, user_id, day)}


def undo_last(conn, user_id: int, now: datetime) -> dict:
    """Delete the newest workout and take back what it no longer qualifies for."""
    today = clock.household_day(now)
    with db.tx(conn):
        row = conn.execute("SELECT * FROM workouts WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        if row is None:
            raise UserError("You haven't logged a workout yet.")
        day = date.fromisoformat(row["local_date"])
        # earlier weeks are settled, and their target may have changed since
        if clock.week_start(day) != clock.week_start(today):
            raise UserError("Your last workout is from an earlier week, so it stays.")
        conn.execute("DELETE FROM workouts WHERE id=?", (row["id"],))
        before = points.balance(conn, user_id)
        _sync(conn, user_id, day, now)
        return {"id": row["id"], "kind": row["kind"], "minutes": row["minutes"], "points": points.balance(conn, user_id) - before}


def _live_ref(conn, base: str) -> str | None:
    row = conn.execute(
        """SELECT ref FROM ledger l WHERE (ref=? OR ref LIKE ?)
           AND NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)""", (base, base + ":%")).fetchone()
    return row[0] if row else None


def _new_ref(conn, base: str) -> str:
    used = conn.execute("SELECT COUNT(*) FROM ledger WHERE ref=? OR ref LIKE ?", (base, base + ":%")).fetchone()[0]
    return f"{base}:r{used}" if used else base


def _sync(conn, user_id: int, day: date, now: datetime) -> bool:
    """Make the ledger match the workouts for `day` and its week. True if the target bonus was just paid."""
    start = clock.week_start(day)
    base = f"workout:{user_id}:{day.isoformat()}"
    live = _live_ref(conn, base)
    qualifies = conn.execute("SELECT 1 FROM workouts WHERE user_id=? AND local_date=? AND minutes>=?",
                             (user_id, day.isoformat(), MIN_MINUTES)).fetchone() is not None
    if qualifies and not live:
        paid = conn.execute(
            """SELECT COUNT(*) FROM ledger l WHERE user_id=? AND category='workout' AND delta>0 AND local_date BETWEEN ? AND ?
               AND ref NOT LIKE 'undo:%' AND NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)""",
            (user_id, start.isoformat(), (start + timedelta(days=6)).isoformat())).fetchone()[0]
        points.earn(conn, user_id, DAY_POINTS if paid < PAID_DAYS else 0, "workout", _new_ref(conn, base), "Workout", now)
    elif live and not qualifies:
        points.reverse(conn, live, "Workout removed", now)

    base = f"target:{user_id}:{start.isoformat()}"
    live = _live_ref(conn, base)
    reached = week_count(conn, user_id, day) >= target(conn, user_id, day)
    if reached and not live:
        return points.earn(conn, user_id, TARGET_BONUS, "bonus", _new_ref(conn, base), "Weekly workout target", now)
    if live and not reached:
        points.reverse(conn, live, "Workout removed", now)
    return False


def week_count(conn, user_id: int, today: date) -> int:
    start = clock.week_start(today)
    return conn.execute(
        "SELECT COUNT(DISTINCT local_date) FROM workouts WHERE user_id=? AND minutes>=? AND local_date BETWEEN ? AND ?",
        (user_id, MIN_MINUTES, start.isoformat(), (start + timedelta(days=6)).isoformat())).fetchone()[0]


def weekly_minutes(conn, user_id: int, today: date, weeks: int = 8) -> dict[date, int]:
    first = clock.week_start(today) - timedelta(weeks=weeks - 1)
    out = {first + timedelta(weeks=i): 0 for i in range(weeks)}
    for row in conn.execute("SELECT local_date, minutes FROM workouts WHERE user_id=? AND local_date>=?", (user_id, first.isoformat())):
        start = clock.week_start(date.fromisoformat(row["local_date"]))
        if start in out:
            out[start] += row["minutes"]
    return out


def target(conn, user_id: int, today: date) -> int:
    row = conn.execute("SELECT workout_target, next_target, next_target_from FROM members WHERE user_id=?", (user_id,)).fetchone()
    if row is None:
        return 3
    if row["next_target_from"] and row["next_target_from"] <= today.isoformat():
        return row["next_target"]
    return row["workout_target"]


def set_target(conn, user_id: int, days: int, today: date) -> date:
    """Returns the Monday the new target starts."""
    if not 1 <= days <= PAID_DAYS:
        raise UserError("The weekly target can be 1 to 5 days.")
    start = clock.week_start(today) + timedelta(weeks=1)
    with db.tx(conn):
        conn.execute("UPDATE members SET workout_target=?, next_target=?, next_target_from=? WHERE user_id=?",
                     (target(conn, user_id, today), days, start.isoformat(), user_id))
    return start


def summary(conn, today: date) -> list[str]:
    """Shared, so it names a planned workout only for someone who shares their plan."""
    from . import plans  # plans builds on this module

    out = []
    for member in db.members(conn):
        user_id = member["user_id"]
        done, plan = week_count(conn, user_id, today), plans.shared_today(conn, user_id, today)
        due = f" · today: {plan.day.name}" if plan and plan.due else ""
        if done or due:
            out.append(f"💪 {member['name']}: {done} of {target(conn, user_id, today)} workout days this week{due}")
    return out


def log_weight(conn, user_id: int, pounds: float, today: date) -> float:
    """One entry per day; logging again replaces it."""
    if not math.isfinite(pounds) or not 50 <= pounds <= 1000:
        raise UserError("Enter a weight in pounds, between 50 and 1000.")
    tenths = round(pounds * 10)
    with db.tx(conn):
        conn.execute("INSERT INTO weights VALUES(?,?,?) ON CONFLICT(user_id,local_date) DO UPDATE SET tenths=excluded.tenths",
                     (user_id, today.isoformat(), tenths))
    return tenths / 10


def weight_history(conn, user_id: int, limit: int = 90) -> list[tuple[date, float]]:
    """Oldest first, newest `limit` entries."""
    rows = conn.execute("SELECT local_date, tenths FROM weights WHERE user_id=? ORDER BY local_date DESC LIMIT ?", (user_id, limit)).fetchall()
    return [(date.fromisoformat(r["local_date"]), r["tenths"] / 10) for r in reversed(rows)]


def delete_weights(conn, user_id: int) -> int:
    with db.tx(conn):
        return conn.execute("DELETE FROM weights WHERE user_id=?", (user_id,)).rowcount
