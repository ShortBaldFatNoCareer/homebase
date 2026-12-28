"""What people had to eat and drink. A note to themselves: no points and no opinions, and no totals or targets unless they ask for them."""
from datetime import date, datetime, timedelta

from . import clock, db, prefs
from .errors import UserError

SLOTS = {"breakfast": 11, "lunch": 15, "snack": 17, "dinner": 21}  # the hour each one ends. After dinner it's a snack again
GROUPS = {"fruit": "Fruit", "veg": "Vegetables", "grain": "Grains", "protein": "Protein", "dairy": "Dairy"}
MOST_WHAT, MOST_GLASSES, USUAL_DAYS = 80, 30, 60
MOST = {"calories": 5000, "protein": 500, "carbs": 1000, "fat": 500}  # in one entry, and in a daily target
FEWEST_CALORIES = 1200  # in a daily target. Anything lower is for a doctor to say


def slot_for(now: datetime) -> str:
    """What someone is probably having. Before the household day rolls over it is still last night."""
    if now.hour < clock.ROLLOVER_HOUR:
        return "snack"
    return next((slot for slot, ends in SLOTS.items() if now.hour < ends), "snack")


def check(macros: dict[str, int | None], fewest: int = 0) -> None:
    """Refuse numbers nobody eats."""
    for word, value in macros.items():
        if value is not None and not fewest <= value <= MOST[word]:
            raise UserError(f"{word.capitalize()} should be between {fewest} and {MOST[word]:,}.")


def add(conn, user_id: int, what: str, now: datetime, *, slot: str | None = None, groups=(), **macros: int | None) -> None:
    """The macros (calories, protein, carbs and fat) are kept only for someone who turned them on."""
    what = " ".join(what.split())
    if not 1 <= len(what) <= MOST_WHAT:
        raise UserError(f"Say what you had in up to {MOST_WHAT} characters.")
    if not prefs.get(conn, user_id).numbers:
        macros = {}
    check(macros)
    with db.tx(conn):
        conn.execute("INSERT INTO foods(user_id,slot,what,groups,calories,protein,carbs,fat,local_date,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (user_id, slot or slot_for(now), what, ",".join(g for g in GROUPS if g in groups), *map(macros.get, MOST),
                      clock.household_day(now).isoformat(), clock.utc_text(now)))


def usuals(conn, user_id: int, today: date) -> list:
    """The newest entry of up to 25 things they often have, the most frequent first."""
    same = {}
    for row in conn.execute("SELECT * FROM foods WHERE user_id=? AND local_date>=? ORDER BY id DESC",
                            (user_id, (today - timedelta(days=USUAL_DAYS)).isoformat())):
        same.setdefault(row["what"].casefold(), []).append(row)
    return [rows[0] for rows in sorted(same.values(), key=lambda rows: (-len(rows), -rows[0]["id"]))[:25]]


def repeat(conn, user_id: int, food_id: int, now: datetime) -> None:
    """Have something again."""
    row = conn.execute("SELECT * FROM foods WHERE id=? AND user_id=?", (food_id, user_id)).fetchone()
    if row is None:
        raise UserError("I don't have that one any more. Tap ➕ Something new to add it.")
    add(conn, user_id, row["what"], now, groups=row["groups"].split(","), **{macro: row[macro] for macro in MOST})


def take_back(conn, user_id: int, food_id: int, today: date) -> None:
    if not conn.execute("DELETE FROM foods WHERE id=? AND user_id=? AND local_date=?", (food_id, user_id, today.isoformat())).rowcount:
        raise UserError("That one isn't on today's list any more.")


def day(conn, user_id: int, today: date) -> list:
    """Oldest first, so the last one is what a tap by mistake added."""
    return conn.execute("SELECT * FROM foods WHERE user_id=? AND local_date=? ORDER BY id", (user_id, today.isoformat())).fetchall()


def water(conn, user_id: int, today: date) -> int:
    row = conn.execute("SELECT glasses FROM water WHERE user_id=? AND local_date=?", (user_id, today.isoformat())).fetchone()
    return row[0] if row else 0


def drink(conn, user_id: int, glasses: int, today: date) -> None:
    """One glass more, or one less after a tap by mistake."""
    with db.tx(conn):
        conn.execute("INSERT INTO water VALUES(?,?,?) ON CONFLICT(user_id,local_date) DO UPDATE SET glasses=excluded.glasses",
                     (user_id, today.isoformat(), min(MOST_GLASSES, max(0, water(conn, user_id, today) + glasses))))


def week(conn, user_id: int, today: date) -> dict[date, dict[str, bool]]:
    """The last seven days, and which food groups were in each."""
    out = {}
    for back in range(6, -1, -1):
        that = today - timedelta(days=back)
        had = {code for row in day(conn, user_id, that) for code in row["groups"].split(",")}
        out[that] = {label: code in had for code, label in GROUPS.items()}
    return out


def totals(rows: list) -> dict[str, int | None]:
    """What the macros of some food add up to. None where none of it has that number, which isn't the same as 0."""
    out = {}
    for macro in MOST:
        known = [row[macro] for row in rows if row[macro] is not None]
        out[macro] = sum(known) if known else None
    return out


def macro_week(conn, user_id: int, today: date) -> dict[date, dict[str, int | None]]:
    days = (today - timedelta(days=back) for back in range(6, -1, -1))
    return {that: totals(day(conn, user_id, that)) for that in days}


def targets(conn, user_id: int) -> dict[str, int]:
    """The daily targets someone set for themselves. Nobody has one until then."""
    row = conn.execute("SELECT * FROM food_targets WHERE user_id=?", (user_id,)).fetchone()
    return {macro: row[macro] for macro in MOST if row[macro] is not None} if row else {}


def set_targets(conn, user_id: int, **macros: int | None) -> None:
    """Replace all of them. One that is left out goes away."""
    if not prefs.get(conn, user_id).numbers:
        raise UserError("Calories and macros are off now. Turn them on under 👀 What I share first.")
    check(macros, 1)
    if (macros.get("calories") or FEWEST_CALORIES) < FEWEST_CALORIES:
        raise UserError(f"I keep calorie targets at {FEWEST_CALORIES:,} or more. Lower ones are something to plan with a doctor.")
    with db.tx(conn):
        conn.execute("INSERT OR REPLACE INTO food_targets VALUES(?,?,?,?,?)", (user_id, *map(macros.get, MOST)))


def forget(conn, user_id: int) -> None:
    """Delete everything they logged about food and water, and their targets."""
    with db.tx(conn):
        conn.execute("DELETE FROM food_targets WHERE user_id=?", (user_id,))
        conn.execute("DELETE FROM foods WHERE user_id=?", (user_id,))
        conn.execute("DELETE FROM water WHERE user_id=?", (user_id,))
