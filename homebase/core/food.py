"""What people had to eat and drink. A note to themselves: no points, no targets, no totals and no opinions."""
from datetime import date, datetime, timedelta

from . import clock, db, prefs
from .errors import UserError

SLOTS = {"breakfast": 11, "lunch": 15, "snack": 17, "dinner": 21}  # the hour each one ends. After dinner it's a snack again
GROUPS = {"fruit": "Fruit", "veg": "Vegetables", "grain": "Grains", "protein": "Protein", "dairy": "Dairy"}
MOST_WHAT, MOST_GLASSES, USUAL_DAYS = 80, 30, 60
MOST = {"calories": 5000, "protein": 500}


def slot_for(now: datetime) -> str:
    """What someone is probably having. Before the household day rolls over it is still last night."""
    if now.hour < clock.ROLLOVER_HOUR:
        return "snack"
    return next((slot for slot, ends in SLOTS.items() if now.hour < ends), "snack")


def add(conn, user_id: int, what: str, now: datetime, *, slot: str | None = None, groups=(), calories: int | None = None,
        protein: int | None = None) -> None:
    """Calories and protein are kept only for someone who turned them on."""
    what = " ".join(what.split())
    if not 1 <= len(what) <= MOST_WHAT:
        raise UserError(f"Say what you had in up to {MOST_WHAT} characters.")
    if not prefs.get(conn, user_id).numbers:
        calories = protein = None
    for word, value in (("calories", calories), ("protein", protein)):
        if value is not None and not 0 <= value <= MOST[word]:
            raise UserError(f"{word.capitalize()} should be between 0 and {MOST[word]}.")
    with db.tx(conn):
        conn.execute("INSERT INTO foods(user_id,slot,what,groups,calories,protein,local_date,created_at) VALUES(?,?,?,?,?,?,?,?)",
                     (user_id, slot or slot_for(now), what, ",".join(g for g in GROUPS if g in groups), calories, protein,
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
    add(conn, user_id, row["what"], now, groups=row["groups"].split(","), calories=row["calories"], protein=row["protein"])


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


def forget(conn, user_id: int) -> None:
    """Delete everything they logged about food and water."""
    with db.tx(conn):
        conn.execute("DELETE FROM foods WHERE user_id=?", (user_id,))
        conn.execute("DELETE FROM water WHERE user_id=?", (user_id,))
