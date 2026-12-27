"""The append-only points ledger. Balance = SUM(delta), XP = SUM(xp). Nothing is ever deleted.

Every row has a globally unique `ref`, so a double tap cannot pay twice. `xp` is set only on earnings,
so spending never lowers a level, and reversing an earning takes its XP back too.
"""
from datetime import date, datetime, timedelta

from . import away, clock, db
from .errors import UserError

ACTIVITY = ("chore", "workout", "meal", "project", "wilson")  # categories that keep a streak alive


def earn(conn, user_id: int, amount: int, category: str, ref: str, note: str, now: datetime) -> bool:
    """Record an earning. amount may be 0 (capped, still counts as activity). False if `ref` already exists."""
    if amount < 0:
        raise ValueError("earnings cannot be negative")
    day = clock.household_day(now)
    with db.tx(conn):
        added = _insert(conn, user_id, amount, amount, category, ref, note, day.isoformat(), now)
        if added and category in ACTIVITY:
            _settle_team(conn, day, now)
    return added


def _settle_team(conn, day: date, now: datetime) -> None:
    from . import recap  # recap builds on this module

    recap.settle(conn, day, now)


def spend(conn, user_id: int, amount: int, category: str, ref: str, note: str, now: datetime) -> bool:
    """Take points. Raises UserError when the balance is too low."""
    if amount <= 0:
        raise ValueError("spend must be positive")
    with db.tx(conn):
        have = balance(conn, user_id)
        if have < amount:
            raise UserError(f"That costs {amount} points and you have {have}.")
        return _insert(conn, user_id, -amount, 0, category, ref, note, clock.household_day(now).isoformat(), now)


def reverse(conn, ref: str, note: str, now: datetime) -> bool:
    """Undo one ledger row with a compensating row dated the same household day. False if missing or already undone."""
    row = conn.execute("SELECT * FROM ledger WHERE ref=?", (ref,)).fetchone()
    if row is None:
        return False
    with db.tx(conn):
        added = _insert(conn, row["user_id"], -row["delta"], -row["xp"], row["category"], f"undo:{ref}", note, row["local_date"], now)
        if added and row["category"] in ACTIVITY:
            _settle_team(conn, date.fromisoformat(row["local_date"]), now)
    return added


def paid(conn, ref: str) -> bool:
    row = conn.execute("SELECT delta FROM ledger WHERE ref=?", (ref,)).fetchone()
    return bool(row and row["delta"])


def _insert(conn, user_id, delta, xp, category, ref, note, local_date, now) -> bool:
    cur = conn.execute(
        "INSERT INTO ledger(user_id,delta,xp,category,ref,note,local_date,created_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(ref) DO NOTHING",
        (user_id, delta, xp, category, ref, note, local_date, clock.utc_text(now)))
    return cur.rowcount == 1


def balance(conn, user_id: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(delta),0) FROM ledger WHERE user_id=?", (user_id,)).fetchone()[0]


def xp(conn, user_id: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(xp),0) FROM ledger WHERE user_id=?", (user_id,)).fetchone()[0]


def xp_for_level(level: int) -> int:
    return 50 * level * (level - 1)


def level(total_xp: int) -> int:
    n = 1
    while xp_for_level(n + 1) <= total_xp:
        n += 1
    return n


def earned(conn, start: date, end: date, user_id: int | None = None, category: str | None = None) -> int:
    """Net earnings between two household days, inclusive. Undone earnings cancel out."""
    return conn.execute(
        "SELECT COALESCE(SUM(xp),0) FROM ledger WHERE local_date BETWEEN ? AND ? AND (? IS NULL OR user_id=?) AND (? IS NULL OR category=?)",
        (start.isoformat(), end.isoformat(), user_id, user_id, category, category)).fetchone()[0]


def daily_earned(conn, user_id: int, start: date, end: date) -> dict[date, int]:
    """Every day in the range, zeros included."""
    out = {start + timedelta(days=i): 0 for i in range((end - start).days + 1)}
    for row in conn.execute("SELECT local_date, SUM(xp) s FROM ledger WHERE user_id=? AND local_date BETWEEN ? AND ? GROUP BY local_date",
                            (user_id, start.isoformat(), end.isoformat())):
        out[date.fromisoformat(row["local_date"])] = row["s"]
    return out


def active_days(conn, user_id: int) -> set[str]:
    """The days on which they did something."""
    marks = ",".join("?" * len(ACTIVITY))
    return {row[0] for row in conn.execute(
        f"""SELECT DISTINCT l.local_date FROM ledger l WHERE l.user_id=? AND l.category IN ({marks}) AND l.ref NOT LIKE 'undo:%'
            AND NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)""", (user_id, *ACTIVITY))}


def week_days(conn, user_ids: list[int], today: date) -> list[str]:
    """Monday to Sunday of this week: "done" if any of these people did something, "away", "next" for what is still to come, or "quiet"."""
    active, out = set().union(*(active_days(conn, uid) for uid in user_ids)), []
    for day in (clock.week_start(today) + timedelta(days=i) for i in range(7)):
        if day.isoformat() in active:
            out.append("done")
        elif all(away.is_away(conn, uid, day) for uid in user_ids):
            out.append("away")
        else:
            out.append("next" if day >= today else "quiet")
    return out


def best_streak(conn, user_id: int) -> int:
    """The longest run of active days ever. Days away neither count nor break it."""
    active = active_days(conn, user_id)
    if not active:
        return 0
    day, last, run, best = date.fromisoformat(min(active)), date.fromisoformat(max(active)), 0, 0
    while day <= last:
        if day.isoformat() in active:
            run += 1
            best = max(best, run)
        elif not away.is_away(conn, user_id, day):
            run = 0
        day += timedelta(days=1)
    return best


def streak(conn, user_id: int, today: date) -> int:
    """Consecutive active days. Today not done yet doesn't break it; days away neither count nor break it."""
    active = active_days(conn, user_id)
    if not active:
        return 0
    first, day, count = date.fromisoformat(min(active)), today, 0
    while day >= first:
        if day.isoformat() in active:
            count += 1
        elif day != today and not away.is_away(conn, user_id, day):
            break
        day -= timedelta(days=1)
    return count


def history(conn, user_id: int, limit: int = 10) -> list:
    return conn.execute("SELECT * FROM ledger WHERE user_id=? AND delta!=0 ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
