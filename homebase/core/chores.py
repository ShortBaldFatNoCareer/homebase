"""Chores: a template per chore plus one open instance at a time. Refs are chore:{instance}:{rev}:{user}."""
from datetime import date, datetime, timedelta

from . import away, clock, db, points, recur
from .errors import UserError

DAILY_CAP = 200
UNDO_WINDOW = timedelta(hours=48)

STARTER = (
    ("Dishes", "daily", 10), ("Wipe counters", "daily", 5), ("Trash", "weekly:mon,thu", 10), ("Laundry", "weekly:wed,sat", 30),
    ("Vacuum", "weekly:sat", 20), ("Mop", "weekly:sun", 20), ("Bathroom", "weekly:sun", 35), ("Grocery run", "weekly:sat", 30),
    ("Change sheets", "every:14", 20), ("Clean out fridge", "every:14", 25), ("Water plants", "every:3", 5),
)


# ---- templates

def add(conn, name: str, points_: int, rule: str, today: date, assign: str = "anyone",
        assignee: int | None = None, first_due: date | None = None) -> int:
    name, rule = _name(name), recur.parse(rule, first_due or today)
    _check_points(points_)
    if first_due is not None and first_due < today:
        raise UserError("That first date has already passed.")
    due = first_due or recur.on_or_after(rule, today)
    with db.tx(conn):
        _check_free(conn, name)
        assignee = _check_assign(conn, assign, assignee)
        chore_id = conn.execute("INSERT INTO chores(name,points,rule,assign,assignee) VALUES(?,?,?,?,?)",
                                (name, points_, rule, assign, assignee)).lastrowid
        if assign == "rotate":
            assignee = _turn(conn, assignee, due, advance=False)
        _open(conn, chore_id, due, assignee)
    return chore_id


def edit(conn, chore_id: int, today: date, *, name: str | None = None, points_: int | None = None, rule: str | None = None,
         assign: str | None = None, assignee: int | None = None) -> None:
    """Change what was given. The open instance follows a new schedule or a new owner."""
    with db.tx(conn):
        old = active(conn, chore_id)
        new_name = old["name"] if name is None else _name(name)
        new_points = old["points"] if points_ is None else points_
        new_rule = old["rule"] if rule is None else recur.parse(rule, today)
        _check_points(new_points)
        if new_name.lower() != old["name"].lower():
            _check_free(conn, new_name)
        if assign is None:
            assign = old["assign"] if assignee is None else "person"
        owner_changed = assign != old["assign"] or assignee is not None
        if assignee is None and assign == old["assign"]:
            assignee = old["assignee"]
        assignee = _check_assign(conn, assign, assignee)
        conn.execute("UPDATE chores SET name=?, points=?, rule=?, assign=?, assignee=? WHERE id=?",
                     (new_name, new_points, new_rule, assign, assignee, chore_id))
        row = conn.execute("SELECT * FROM chore_instances WHERE chore_id=? AND status='open'", (chore_id,)).fetchone()
        if row is None:
            return
        if owner_changed:
            turn = _turn(conn, assignee, date.fromisoformat(row["due"]), advance=False) if assign == "rotate" else assignee
            conn.execute("UPDATE chore_instances SET assignee=? WHERE id=?", (turn, row["id"]))
        if new_rule != old["rule"]:
            # Never pull it back onto a day it was already done, or an edit would let it pay twice.
            done_today = conn.execute("SELECT 1 FROM chore_instances WHERE chore_id=? AND status='done' AND done_on=?",
                                      (chore_id, today.isoformat())).fetchone()
            due = recur.on_or_after(new_rule, today + timedelta(days=1 if done_today else 0))
            conn.execute("UPDATE chore_instances SET due=? WHERE id=?", (due.isoformat(), row["id"]))


def remove(conn, chore_id: int) -> str:
    with db.tx(conn):
        chore = active(conn, chore_id)
        conn.execute("UPDATE chores SET active=0 WHERE id=?", (chore_id,))
        conn.execute("UPDATE chore_instances SET status='cancelled' WHERE chore_id=? AND status='open'", (chore_id,))
    return chore["name"]


def starter(conn, today: date) -> int:
    """Add the starter set when there are no chores yet. Returns how many were added."""
    with db.tx(conn):
        if conn.execute("SELECT 1 FROM chores WHERE active=1").fetchone():
            return 0
        for name, rule, value in STARTER:
            # the occasional ones start partway through their cycle, so day one stays short
            first = today + timedelta(days=int(rule[6:]) // 2) if rule.startswith("every:") else None
            add(conn, name, value, rule, today, first_due=first)
    return len(STARTER)


# ---- reading

def listing(conn, today: date) -> list[dict]:
    """Every open chore, soonest first."""
    rows = conn.execute(
        """SELECT i.id, i.rev, i.due, i.assignee, c.id chore_id, c.name, c.points, c.rule, c.assign
           FROM chore_instances i JOIN chores c ON c.id=i.chore_id
           WHERE i.status='open' AND c.active=1 ORDER BY i.due, c.name""").fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["due"] = date.fromisoformat(row["due"])
        item["overdue"] = item["due"] < today
        if item["assignee"] is not None and away.is_away(conn, item["assignee"], today):
            item["assignee"] = None
        out.append(item)
    return out


def due(conn, today: date) -> list[dict]:
    """Due today or waiting from before. Empty while the household is away."""
    if away.household_away(conn, today):
        return []
    return [item for item in listing(conn, today) if item["due"] <= today]


def pick(conn, user_id: int, today: date, seed: int, last: int | None = None) -> dict | None:
    """One due chore for someone who would rather not choose. Their partner's only come up when nothing else is left.

    `last` is the one just shown: asking again walks on through the others. `only` says there are no others."""
    items = due(conn, today)
    pool = [item for item in items if item["assignee"] in (None, user_id)] or items
    if not pool:
        return None
    ids = [item["id"] for item in pool]
    return {**pool[(ids.index(last) + 1 if last in ids else seed) % len(pool)], "only": len(pool) == 1}


def upcoming(conn, today: date, days: int = 7) -> list[dict]:
    if away.household_away(conn, today):
        return []
    return [item for item in listing(conn, today) if today < item["due"] <= today + timedelta(days=days)]


def summary(conn, today: date) -> list[str]:
    items = due(conn, today)
    lines = []
    waiting = [item["name"] for item in items if item["overdue"]]
    if waiting:
        more = f" and {len(waiting) - 5} more" if len(waiting) > 5 else ""
        lines.append(f"🕓 Still waiting: {', '.join(waiting[:5])}{more}")
    for item in items:
        if not item["overdue"]:
            who = f" · {db.member_name(conn, item['assignee'])}" if item["assignee"] else ""
            lines.append(f"🧹 {item['name']} · {item['points']} pts{who}")
    return lines


# ---- doing

def complete(conn, instance_id: int, rev: int, user_id: int, now: datetime, split: bool = False) -> dict:
    """Mark done, pay (within the daily cap) and schedule the next one."""
    today = clock.household_day(now)
    with db.tx(conn):
        row = _instance(conn, instance_id)
        due_day = date.fromisoformat(row["due"])
        if row["status"] == "open" and row["rule"] != "once":
            early = 0 if row["rule"] in ("daily", "every:1") else 1
            if today < due_day - timedelta(days=early):
                raise UserError(f"{row['name']} isn't due until {due_day:%a %b} {due_day.day}. "
                                f"{'Come back that day.' if not early else 'It can be done from the day before.'}")
        # working ahead is once a day, or an every-day weekly rule (or an edit) would pay twice
        if row["status"] == "open" and due_day > today and conn.execute(
                "SELECT 1 FROM chore_instances WHERE chore_id=? AND status='done' AND done_on=?",
                (row["chore_id"], today.isoformat())).fetchone():
            raise UserError(f"{row['name']} was already done today. Come back tomorrow.")
        people = [m["user_id"] for m in db.members(conn)] if split else [user_id]
        if split and len(people) != 2:
            raise UserError("Doing it together needs both of you to have joined.")
        _close(conn, instance_id, rev, "done", user_id, now, split)
        share = (row["points"] + 1) // 2 if split else row["points"]
        paid = {}
        for person in people:
            room = max(0, DAILY_CAP - points.earned(conn, today, today, person, "chore"))
            paid[person] = min(share, room)
            points.earn(conn, person, paid[person], "chore", f"chore:{instance_id}:{rev}:{person}", row["name"], now)
        next_due, next_assignee = _schedule_next(conn, row, today, rotate=True)
    return {"id": instance_id, "rev": rev, "name": row["name"], "paid": paid, "split": split,
            "next_due": next_due, "next_assignee": next_assignee}


def skip(conn, instance_id: int, rev: int, user_id: int, now: datetime) -> dict:
    """Not needed this time: no points, and whoever's turn it was keeps it."""
    today = clock.household_day(now)
    with db.tx(conn):
        row = _instance(conn, instance_id)
        _close(conn, instance_id, rev, "skipped", user_id, now, False)
        next_due, next_assignee = _schedule_next(conn, row, today, rotate=False)
    return {"name": row["name"], "next_due": next_due, "next_assignee": next_assignee}


def undo(conn, instance_id: int, now: datetime, rev: int | None = None) -> str:
    """Reverse a completion within 48 hours and reopen it. `rev` guards stale buttons. Returns the chore name."""
    with db.tx(conn):
        row = _instance(conn, instance_id)
        if row["status"] != "done" or (rev is not None and row["rev"] != rev):
            raise UserError("That one was already undone.")
        if now - datetime.fromisoformat(row["done_at"]) > UNDO_WINDOW:
            raise UserError("It's been more than 48 hours, so that one stays as it is.")
        if row["next_id"]:
            after = conn.execute("SELECT status FROM chore_instances WHERE id=?", (row["next_id"],)).fetchone()["status"]
            if after in ("done", "skipped"):
                hint = " Undo that one first." if after == "done" else ""
                raise UserError(f"The next {row['name']} was already {after}, so this one can't be undone.{hint}")
            conn.execute("UPDATE chore_instances SET status='cancelled' WHERE id=? AND status='open'", (row["next_id"],))

        status = "open"
        if not row["active"]:
            finished_once = row["rule"] == "once" and row["next_id"] is None
            taken = conn.execute("SELECT 1 FROM chores WHERE active=1 AND name=?", (row["name"],)).fetchone()
            if finished_once and not taken:
                conn.execute("UPDATE chores SET active=1 WHERE id=?", (row["chore_id"],))
            else:
                status = "cancelled"  # the chore is gone; only take the points back
        changed = conn.execute(
            """UPDATE chore_instances SET status=?, rev=rev+1, done_by=NULL, split=0, done_at=NULL, done_on=NULL, next_id=NULL
               WHERE id=? AND status='done' AND rev=?""", (status, instance_id, row["rev"])).rowcount
        if not changed:
            raise UserError("That one was already undone.")
        for entry in conn.execute("SELECT ref FROM ledger WHERE ref LIKE ?", (f"chore:{instance_id}:{row['rev']}:%",)).fetchall():
            points.reverse(conn, entry["ref"], f"undo {row['name']}", now)
    return row["name"]


def together(conn, instance_id: int, rev: int, now: datetime) -> dict:
    """Turn a solo completion into a shared one, keeping when it was done."""
    with db.tx(conn):
        row = _instance(conn, instance_id)
        if row["status"] != "done" or row["rev"] != rev or row["split"]:
            raise UserError("That one has already changed.")
        done_at = datetime.fromisoformat(row["done_at"]).astimezone(now.tzinfo)
        undo(conn, instance_id, now, rev)
        return complete(conn, instance_id, rev + 1, row["done_by"], done_at, split=True)


# ---- upkeep

def reconcile(conn, today: date) -> None:
    """Give every active chore an open instance and move ones that fall in household time away."""
    with db.tx(conn):
        missing = conn.execute("""SELECT * FROM chores c WHERE active=1 AND NOT EXISTS
            (SELECT 1 FROM chore_instances i WHERE i.chore_id=c.id AND i.status='open')""").fetchall()
        for chore in missing:
            last = conn.execute("SELECT * FROM chore_instances WHERE chore_id=? AND status IN ('done','skipped') ORDER BY id DESC",
                                (chore["id"],)).fetchone()
            day = None
            if last:
                day = recur.next_after(chore["rule"], date.fromisoformat(last["due"]), date.fromisoformat(last["done_on"]))
            day = day or recur.on_or_after(chore["rule"], today)
            person = chore["assignee"]
            if chore["assign"] == "rotate":
                person = _turn(conn, person, day, advance=False)
            _open(conn, chore["id"], day, person)

        trips = conn.execute("SELECT start, end FROM away WHERE user_id IS NULL AND start<=? ORDER BY start", (today.isoformat(),)).fetchall()
        for row in conn.execute("SELECT id, due FROM chore_instances WHERE status='open'").fetchall():
            # Remember where a moved chore came from, so coming home early moves it back.
            key = f"chore_moved:{row['id']}"
            original, _, moved_to = (db.get_setting(conn, key) or "").partition("|")
            base = original if moved_to == row["due"] else row["due"]
            target = base
            for trip in trips:
                if trip["start"] <= target <= trip["end"]:
                    target = (date.fromisoformat(trip["end"]) + timedelta(days=1)).isoformat()
            if target != row["due"]:
                conn.execute("UPDATE chore_instances SET due=? WHERE id=?", (target, row["id"]))
            if target != base:
                db.set_setting(conn, key, f"{base}|{target}")
            else:
                conn.execute("DELETE FROM settings WHERE key=?", (key,))


# ---- helpers

def _name(name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 60:
        raise UserError("Give the chore a name of up to 60 characters.")
    return name


def _check_points(value: int) -> None:
    if not 1 <= value <= 50:
        raise UserError("Chores are worth 1 to 50 points.")


def _check_free(conn, name: str) -> None:
    if conn.execute("SELECT 1 FROM chores WHERE active=1 AND name=?", (name,)).fetchone():
        raise UserError(f"There's already a chore called {name}.")


def _check_assign(conn, assign: str, assignee: int | None) -> int | None:
    """Validate the pair and return the assignee to store."""
    if assign == "anyone":
        return None
    ids = [m["user_id"] for m in db.members(conn)]
    if assign == "rotate" and assignee is None and ids:
        return ids[0]
    if assign not in ("person", "rotate") or assignee not in ids:
        raise UserError("Pick someone who has joined the household.")
    return assignee


def _turn(conn, current: int | None, day: date, *, advance: bool) -> int | None:
    """Whose turn: `current` (or the one after, when advancing), skipping anyone away that day."""
    ids = [m["user_id"] for m in db.members(conn)]
    if not ids:
        return None
    start = ids.index(current) + advance if current in ids else 0
    order = [ids[(start + i) % len(ids)] for i in range(len(ids))]
    return next((i for i in order if not away.is_away(conn, i, day)), order[0])


def every(conn) -> list:
    """Every chore on the list, whether or not it is due."""
    return conn.execute("SELECT * FROM chores WHERE active=1 ORDER BY name").fetchall()


def active(conn, chore_id: int):
    row = conn.execute("SELECT * FROM chores WHERE id=? AND active=1", (chore_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that chore. It may have been removed.")
    return row


def _instance(conn, instance_id: int):
    row = conn.execute("""SELECT i.*, c.name, c.points, c.rule, c.assign, c.active
                          FROM chore_instances i JOIN chores c ON c.id=i.chore_id WHERE i.id=?""", (instance_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that chore.")
    return row


def _open(conn, chore_id: int, day: date, assignee: int | None) -> int:
    return conn.execute("INSERT INTO chore_instances(chore_id,due,assignee) VALUES(?,?,?)",
                        (chore_id, day.isoformat(), assignee)).lastrowid


def _close(conn, instance_id: int, rev: int, status: str, user_id: int, now: datetime, split: bool) -> None:
    changed = conn.execute(
        """UPDATE chore_instances SET status=?, done_by=?, split=?, done_at=?, done_on=?
           WHERE id=? AND status='open' AND rev=?""",
        (status, user_id, int(split), clock.utc_text(now), clock.household_day(now).isoformat(), instance_id, rev)).rowcount
    if not changed:
        raise UserError("That one is already taken care of.")


def _schedule_next(conn, row, today: date, *, rotate: bool) -> tuple[date | None, int | None]:
    """After `row` closed: open the following instance, or retire a one-off."""
    day = recur.next_after(row["rule"], date.fromisoformat(row["due"]), today)
    if day is None:
        conn.execute("UPDATE chores SET active=0 WHERE id=?", (row["chore_id"],))
        return None, None
    chore = active(conn, row["chore_id"])
    person = chore["assignee"]
    if chore["assign"] == "rotate":
        person = _turn(conn, row["assignee"], day, advance=rotate)
    next_id = _open(conn, row["chore_id"], day, person)
    conn.execute("UPDATE chore_instances SET next_id=? WHERE id=?", (next_id, row["id"]))
    return day, person
