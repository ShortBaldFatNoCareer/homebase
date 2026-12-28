"""The meal plan and recipes. Only a dinner dated today or yesterday pays, once."""
import json
import random
from datetime import date, datetime, timedelta

from . import chores, clock, db, food, groceries, ingredients, lookup, points
from .errors import UserError

SLOTS = ("breakfast", "lunch", "dinner")
DINNER_POINTS = 20
MOST_INGREDIENTS = 25  # what fits on one menu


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


def _recipe(name: str, text: str, link: str, servings: int | None) -> tuple:
    name, link, lines = " ".join(name.split()), link.strip(), ingredients.split(text)
    if not name:
        raise UserError("A recipe needs a name.")
    if link and not link.startswith(("http://", "https://")):
        raise UserError("The link should start with http:// or https://.")
    if servings is not None and not 1 <= servings <= 50:
        raise UserError("A recipe makes 1 to 50 servings.")
    if len(lines) > MOST_INGREDIENTS or any(len(line) > 100 for line in lines):
        raise UserError(f"I can keep up to {MOST_INGREDIENTS} ingredients, each up to 100 characters long.")
    return name, json.dumps(lines), link, servings


def add_recipe(conn, name: str, text: str, link: str = "", servings: int | None = None) -> int:
    row = _recipe(name, text, link, servings)
    with db.tx(conn):
        if conn.execute("SELECT 1 FROM recipes WHERE name=?", row[:1]).fetchone():
            raise UserError("There's already a recipe with that name.")
        last = max(int(db.get_setting(conn, "last_recipe", "0")), conn.execute("SELECT COALESCE(MAX(id), 0) FROM recipes").fetchone()[0])
        return conn.execute("INSERT INTO recipes(name,ingredients,link,servings,id) VALUES(?,?,?,?,?)", (*row, last + 1)).lastrowid


def change_recipe(conn, recipe_id: int, name: str, text: str, link: str, servings: int | None) -> None:
    """Macros that were typed by hand belong to the ingredients and servings from before, so they go when those change."""
    row = _recipe(name, text, link, servings)
    with db.tx(conn):
        old = get_recipe(conn, recipe_id)
        if conn.execute("SELECT 1 FROM recipes WHERE name=? AND id<>?", (row[0], recipe_id)).fetchone():
            raise UserError("There's already a recipe with that name.")
        conn.execute("UPDATE recipes SET name=?, ingredients=?, link=?, servings=? WHERE id=?", (*row, recipe_id))
        if (old["ingredients"], old["servings"]) != (row[1], row[3]):
            conn.execute("UPDATE recipes SET calories=NULL, protein=NULL, carbs=NULL, fat=NULL WHERE id=?", (recipe_id,))


def set_recipe_macros(conn, recipe_id: int, **macros: int | None) -> None:
    """For one serving, by hand. All of them empty goes back to what the ingredients say."""
    food.check(macros)
    get_recipe(conn, recipe_id)
    conn.execute("UPDATE recipes SET calories=?, protein=?, carbs=?, fat=? WHERE id=?", (*map(macros.get, food.MOST), recipe_id))


def serving(row) -> tuple[dict[str, int | None], list[ingredients.Weighed] | None]:
    """The macros of one serving, and how each ingredient was read. The second is None when they were typed by hand."""
    typed = {macro: row[macro] for macro in food.MOST}
    if any(value is not None for value in typed.values()):
        return typed, None
    weighed = [ingredients.weigh(line) for line in json.loads(row["ingredients"])]
    return ingredients.per_serving(weighed, row["servings"]) if row["servings"] else dict.fromkeys(food.MOST), weighed


def eat(conn, user_id: int, recipe_id: int, servings, now: datetime, *, slot: str | None = None) -> None:
    """Write down that someone had some of a recipe."""
    if not 0 < servings <= 20:
        raise UserError("Tell me how many servings you had, up to 20.")
    row = get_recipe(conn, recipe_id)
    amount = f"{float(servings):.4g} serving{'' if servings == 1 else 's'}"
    macros = {macro: None if value is None else round(value * float(servings)) for macro, value in serving(row)[0].items()}
    if any(value is not None and value > food.MOST[macro] for macro, value in macros.items()):
        raise UserError("That comes to more than one person can eat. Check how many servings the recipe makes.")
    food.add(conn, user_id, f"{row['name'][:food.MOST_WHAT - len(amount) - 2]}, {amount}", now, slot=slot, **macros)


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
        if recipe_id > int(db.get_setting(conn, "last_recipe", "0")):  # its number is never given out again, so an old button can't find another recipe
            db.set_setting(conn, "last_recipe", recipe_id)
    return name


def _waiting(conn) -> set[tuple[str, ...]]:
    return {lookup.words(item["name"]) for item in groceries.items(conn) if not item["checked"]}


def to_buy(conn, recipe_id: int) -> list[tuple[str, str, bool]]:
    """(name, how many, already on the grocery list) of what a recipe needs. Nobody buys water, and the same thing twice is one thing."""
    waiting, out, bought = _waiting(conn), {}, {**ingredients.MASS, **ingredients.PACKS, None: ""}
    for line in json.loads(get_recipe(conn, recipe_id)["ingredients"]):
        need = ingredients.read(line)
        key = lookup.words(need.name) or (need.name,)
        if key == ("water",):
            continue
        count = need.count if need.unit in bought else None
        if key in out:
            name, unit, before = out[key]
            out[key] = name, unit, before + count if before and count and unit == need.unit else None
        else:
            out[key] = need.name[:80], need.unit, count
    needs = []
    for key, (name, unit, count) in out.items():
        plural = "" if unit not in ingredients.PACKS or count == 1 else "es" if unit.endswith(("x", "ch")) else "s"
        many = f"{count:g} {unit or ''}{plural}".strip() if count else ""
        needs.append((name, many if len(many) <= 10 else "", key in waiting))
    return needs


def buy(conn, recipe_id: int, names: list[str], user_id: int, now: datetime) -> list[str]:
    """Put some of a recipe's ingredients on the grocery list. What is waiting there already stays as it is. Returns the names newly on it."""
    with db.tx(conn):
        wanted = [(name, many) for name, many, waiting in to_buy(conn, recipe_id) if name in names and not waiting]
        return groceries.add_items(conn, wanted, user_id, now)["added"]


def add_ingredients(conn, meal_id: int, user_id: int, now: datetime) -> list[str]:
    """Put a meal's recipe ingredients on the grocery list. Returns the names newly on it."""
    row = get(conn, meal_id)
    if row["recipe_id"] is None:
        raise UserError("That meal has no recipe attached.")
    return buy(conn, row["recipe_id"], [name for name, _, _ in to_buy(conn, row["recipe_id"])], user_id, now)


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
