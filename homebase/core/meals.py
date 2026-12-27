"""The meal plan and recipes. Only a dinner dated today or yesterday pays, once."""
import json
import random
from datetime import date, datetime, timedelta

from . import chores, clock, db, groceries, points
from .errors import UserError

SLOTS = ("breakfast", "lunch", "dinner")
DINNER_POINTS = 20


def get(conn, meal_id: int):
    row = conn.execute("SELECT * FROM meals WHERE id=?", (meal_id,)).fetchone()
    if row is None:
        raise UserError("That meal isn't on the plan any more.")
    return row


def find(conn, day: date, slot: str):
    return conn.execute("SELECT * FROM meals WHERE date=? AND slot=?", (day.isoformat(), slot)).fetchone()


def plan(conn, day: date, slot: str, title: str, recipe_id: int | None = None, cook: int | None = None) -> int:
    """Plan or replace the meal in one date+slot. Returns its id."""
    with db.tx(conn):
        recipe = get_recipe(conn, recipe_id) if recipe_id is not None else None
        title = title.strip() or (recipe["name"] if recipe else "")
        if not title:
            raise UserError("Give the meal a title or pick a recipe.")
        old = find(conn, day, slot)
        if old:
            cur = conn.execute("UPDATE meals SET title=?, recipe_id=?, cook=? WHERE id=? AND cooked_by IS NULL",
                               (title, recipe_id, cook, old["id"]))
            if not cur.rowcount:
                raise UserError(f"That {slot} is already marked cooked, so I'm leaving it as it is.")
            return old["id"]
        # never reuse an id that has ledger rows, or its ref would already be taken
        new_id = 1 + conn.execute(
            """SELECT MAX(COALESCE((SELECT MAX(id) FROM meals), 0),
                          COALESCE((SELECT MAX(CAST(substr(ref, 6) AS INTEGER)) FROM ledger WHERE ref LIKE 'meal:%'), 0))""").fetchone()[0]
        conn.execute("INSERT INTO meals(id,date,slot,title,recipe_id,cook) VALUES(?,?,?,?,?,?)",
                     (new_id, day.isoformat(), slot, title, recipe_id, cook))
        return new_id


def clear(conn, day: date, slot: str) -> str:
    """Take a meal off the plan. Returns its title."""
    with db.tx(conn):
        row = find(conn, day, slot)
        if row is None:
            raise UserError(f"Nothing is planned for that {slot}.")
        if not conn.execute("DELETE FROM meals WHERE id=? AND cooked_by IS NULL", (row["id"],)).rowcount:
            raise UserError(f"That {slot} is already marked cooked, so it stays on the plan.")
        return row["title"]


def week(conn, today: date) -> list:
    """Planned meals from today through six days ahead, in eating order."""
    rows = conn.execute("SELECT * FROM meals WHERE date BETWEEN ? AND ?",
                        (today.isoformat(), (today + timedelta(days=6)).isoformat())).fetchall()
    return sorted(rows, key=lambda r: (r["date"], SLOTS.index(r["slot"])))


def cook(conn, meal_id: int, user_id: int, now: datetime) -> dict:
    """Mark a meal cooked. Returns id, rev, title, slot, date and the points paid."""
    today = clock.household_day(now)
    with db.tx(conn):
        row = get(conn, meal_id)
        day = date.fromisoformat(row["date"])
        if day > today:
            raise UserError("That meal is planned for later. Mark it cooked on the day.")
        cur = conn.execute("UPDATE meals SET cooked_by=? WHERE id=? AND cooked_by IS NULL AND rev=?", (user_id, meal_id, row["rev"]))
        if not cur.rowcount:
            raise UserError("That one is already marked cooked.")
        paid = DINNER_POINTS if row["slot"] == "dinner" and day >= today - timedelta(days=1) else 0
        points.earn(conn, user_id, paid, "meal", f"meal:{meal_id}:{row['rev']}", f"Cooked {row['title']}", now)
    return {"id": meal_id, "rev": row["rev"], "title": row["title"], "slot": row["slot"], "date": day, "points": paid}


def uncook(conn, meal_id: int, now: datetime, rev: int | None = None) -> str:
    """Take back a cooked meal within 48 hours. `rev` guards stale buttons. Returns its title."""
    with db.tx(conn):
        row = get(conn, meal_id)
        ref = f"meal:{meal_id}:{row['rev']}"
        if row["cooked_by"] is None or rev not in (None, row["rev"]):
            raise UserError("That one was already undone.")
        paid = conn.execute("SELECT created_at FROM ledger WHERE ref=?", (ref,)).fetchone()
        if now - datetime.fromisoformat(paid["created_at"]) > chores.UNDO_WINDOW:
            raise UserError("It's been more than 48 hours, so that one stays as it is.")
        conn.execute("UPDATE meals SET cooked_by=NULL, rev=rev+1 WHERE id=?", (meal_id,))
        points.reverse(conn, ref, f"Undid cooking {row['title']}", now)
    return row["title"]


def add_recipe(conn, name: str, ingredients: str, link: str = "") -> int:
    name, link = name.strip(), link.strip()
    if not name:
        raise UserError("A recipe needs a name.")
    if link and not link.startswith(("http://", "https://")):
        raise UserError("The link should start with http:// or https://.")
    with db.tx(conn):
        if conn.execute("SELECT 1 FROM recipes WHERE name=?", (name,)).fetchone():
            raise UserError("There's already a recipe with that name.")
        return conn.execute("INSERT INTO recipes(name,ingredients,link) VALUES(?,?,?)",
                            (name, json.dumps(groceries.split(ingredients)), link)).lastrowid


def get_recipe(conn, recipe_id: int):
    row = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that recipe.")
    return row


def recipes(conn) -> list:
    return conn.execute("SELECT * FROM recipes ORDER BY name").fetchall()


def suggestions(conn) -> list:
    """Every recipe, cooked longest ago first (never cooked before all), ties in random order."""
    rows = conn.execute("""SELECT r.*, COALESCE((SELECT MAX(date) FROM meals WHERE recipe_id=r.id AND cooked_by IS NOT NULL), '') AS last
                           FROM recipes r""").fetchall()
    random.shuffle(rows)
    return sorted(rows, key=lambda r: r["last"])


def remove_recipe(conn, recipe_id: int) -> str:
    with db.tx(conn):
        name = get_recipe(conn, recipe_id)["name"]
        conn.execute("DELETE FROM recipes WHERE id=?", (recipe_id,))
    return name


def add_ingredients(conn, meal_id: int, user_id: int, now: datetime) -> list[str]:
    """Put a meal's recipe ingredients on the grocery list. Returns the names newly on it."""
    row = get(conn, meal_id)
    if row["recipe_id"] is None:
        raise UserError("That meal has no recipe attached.")
    ingredients = json.loads(get_recipe(conn, row["recipe_id"])["ingredients"])
    if not ingredients:
        return []
    return groceries.add(conn, "\n".join(ingredients), user_id, now)["added"]


def shop(conn, user_id: int, now: datetime) -> list[str]:
    """Ingredients for every uncooked recipe meal in the coming week."""
    planned = [r for r in week(conn, clock.household_day(now)) if r["recipe_id"] is not None and r["cooked_by"] is None]
    if not planned:
        raise UserError("No meals with recipes are planned this week.")
    added = []
    with db.tx(conn):
        for row in planned:
            added += add_ingredients(conn, row["id"], user_id, now)
    return added


def summary(conn, today: date) -> list[str]:
    row = find(conn, today, "dinner")
    if row is None:
        return []
    if row["cooked_by"] is not None:
        note = f" (cooked by {db.member_name(conn, row['cooked_by'])})"
    elif row["cook"] is not None:
        note = f" ({db.member_name(conn, row['cook'])} cooking)"
    else:
        note = ""
    return [f"🍽️ Dinner: {row['title']}{note}"]
