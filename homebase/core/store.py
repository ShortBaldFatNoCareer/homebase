"""Rewards bought with points, and the one shared goal both people pay into."""
import sqlite3
from datetime import date, datetime, timedelta

from . import clock, db, points
from .errors import UserError

MAX_REWARDS = 25  # one Discord select menu
EXPIRY_DAYS = 14
STARTERS = (
    ("Pick tonight's show", 60), ("Dessert run", 120), ("Skip one chore", 150), ("Sleep in", 200),
    ("Breakfast in bed", 250), ("20-minute massage", 300), ("Partner cooks your chosen dinner", 350),
    ("Date night partner plans", 600))


def rewards(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM rewards WHERE active=1 ORDER BY cost, name").fetchall()


def reward(conn, reward_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM rewards WHERE id=? AND active=1", (reward_id,)).fetchone()
    if row is None:
        raise UserError("That reward isn't in the store any more.")
    return row


def _check(name: str, cost: int) -> str:
    name = name.strip()
    if not name:
        raise UserError("It needs a name.")
    if not 1 <= cost <= 100000:
        raise UserError("The cost has to be between 1 and 100000 points.")
    return name


def add_reward(conn, name: str, cost: int, note: str = "") -> int:
    name = _check(name, cost)
    with db.tx(conn):
        if len(rewards(conn)) >= MAX_REWARDS:
            raise UserError(f"The store holds {MAX_REWARDS} rewards. Remove one first.")
        try:
            return conn.execute("INSERT INTO rewards(name,cost,note) VALUES(?,?,?)", (name, cost, note.strip())).lastrowid
        except sqlite3.IntegrityError:
            raise UserError(f"There's already a reward called {name}.") from None


def edit_reward(conn, reward_id: int, name: str | None = None, cost: int | None = None, note: str | None = None) -> sqlite3.Row:
    with db.tx(conn):
        old = reward(conn, reward_id)
        cost = old["cost"] if cost is None else cost
        name = _check(old["name"] if name is None else name, cost)
        note = old["note"] if note is None else note.strip()
        try:
            conn.execute("UPDATE rewards SET name=?, cost=?, note=? WHERE id=?", (name, cost, note, reward_id))
        except sqlite3.IntegrityError:
            raise UserError(f"There's already a reward called {name}.") from None
        return reward(conn, reward_id)


def remove_reward(conn, reward_id: int) -> str:
    """Hide a reward. Pending redemptions of it stay as they are."""
    with db.tx(conn):
        name = reward(conn, reward_id)["name"]
        conn.execute("UPDATE rewards SET active=0 WHERE id=?", (reward_id,))
    return name


def starter(conn) -> int:
    """Fill an empty store. Returns how many rewards were added."""
    with db.tx(conn):
        if rewards(conn):
            return 0
        for name, cost in STARTERS:
            add_reward(conn, name, cost)
    return len(STARTERS)


def redemption(conn, rid: int) -> dict:
    row = conn.execute("SELECT * FROM redemptions WHERE id=?", (rid,)).fetchone()
    if row is None:
        raise UserError("I can't find that purchase.")
    return dict(row)


def buy(conn, reward_id: int, user_id: int, now: datetime, cost: int | None = None) -> dict:
    """Take the points and open a pending redemption. `cost` is the price the buyer agreed to."""
    with db.tx(conn):
        item = reward(conn, reward_id)
        if cost is not None and cost != item["cost"]:
            raise UserError(f"The price of {item['name']} just changed to {item['cost']}. Open the store again.")
        rid = conn.execute(
            "INSERT INTO redemptions(reward_id,name,cost,buyer,created_on,created_at) VALUES(?,?,?,?,?,?)",
            (reward_id, item["name"], item["cost"], user_id, clock.household_day(now).isoformat(), clock.utc_text(now))).lastrowid
        points.spend(conn, user_id, item["cost"], "store", f"buy:{rid}", item["name"], now)
    return redemption(conn, rid)


def _resolve(conn, rid: int, status: str, by: int | None, now: datetime) -> dict:
    with db.tx(conn):
        changed = conn.execute(
            "UPDATE redemptions SET status=?, resolved_by=?, resolved_at=? WHERE id=? AND status='pending'",
            (status, by, clock.utc_text(now), rid)).rowcount
        row = redemption(conn, rid)
        if not changed:
            raise UserError(f"{row['name']} was already {row['status']}.")
        if status != "fulfilled":
            points.reverse(conn, f"buy:{rid}", f"Refund: {row['name']}", now)
    return row


def _check_other(conn, rid: int, user_id: int) -> None:
    if redemption(conn, rid)["buyer"] == user_id and len(db.members(conn)) > 1:
        raise UserError("That one's for your partner to answer. You can cancel it instead.")


def fulfil(conn, rid: int, user_id: int, now: datetime) -> dict:
    _check_other(conn, rid, user_id)
    return _resolve(conn, rid, "fulfilled", user_id, now)


def decline(conn, rid: int, user_id: int, now: datetime) -> dict:
    _check_other(conn, rid, user_id)
    return _resolve(conn, rid, "declined", user_id, now)


def cancel(conn, rid: int, user_id: int, now: datetime) -> dict:
    if redemption(conn, rid)["buyer"] != user_id:
        raise UserError("Only the person who bought it can cancel it.")
    return _resolve(conn, rid, "cancelled", user_id, now)


def expire(conn, now: datetime) -> list[dict]:
    """Refund anything still pending after 14 days."""
    cutoff = clock.utc_text(now - timedelta(days=EXPIRY_DAYS))
    with db.tx(conn):
        old = conn.execute("SELECT id FROM redemptions WHERE status='pending' AND created_at<=? ORDER BY id", (cutoff,)).fetchall()
        return [_resolve(conn, row["id"], "expired", None, now) for row in old]


def pending(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM redemptions WHERE status='pending' ORDER BY id")]


def summary(conn, today: date) -> list[str]:
    out = [f"🎁 {db.member_name(conn, r['buyer'])} is waiting on: {r['name']}" for r in pending(conn)]
    goal = active_goal(conn)
    if goal:
        out.append(f"🎯 {goal['name']}: {goal['total']}/{goal['target']} points")
    return out


# ---- shared goal

def _goal(conn, goal_id: int) -> dict:
    return dict(conn.execute(
        """SELECT g.id, g.name, g.target, g.status, COALESCE(SUM(c.amount),0) total FROM goals g
           LEFT JOIN goal_contributions c ON c.goal_id=g.id WHERE g.id=? GROUP BY g.id""", (goal_id,)).fetchone())


def active_goal(conn) -> dict | None:
    row = conn.execute("SELECT id FROM goals WHERE status='active'").fetchone()
    return _goal(conn, row["id"]) if row else None


def _require_goal(conn) -> dict:
    goal = active_goal(conn)
    if goal is None:
        raise UserError("There's no shared goal right now. Start one with /store goal_create.")
    return goal


def create_goal(conn, name: str, target: int, now: datetime) -> dict:
    name = name.strip()
    if not name or target <= 0:
        raise UserError("A goal needs a name and a target above zero.")
    with db.tx(conn):
        goal = active_goal(conn)
        if goal:
            raise UserError(f"You're already saving for {goal['name']}. Finish or cancel it first.")
        goal_id = conn.execute("INSERT INTO goals(name,target,created_at) VALUES(?,?,?)", (name, target, clock.utc_text(now))).lastrowid
    return _goal(conn, goal_id)


def contribute(conn, user_id: int, amount: int, now: datetime, goal_id: int | None = None) -> dict:
    """Pay into the goal, never past its target. `goal_id` is the one they were shown. Returns the goal plus `added`."""
    if amount <= 0:
        raise UserError("Add at least 1 point.")
    with db.tx(conn):
        goal = _require_goal(conn)
        if goal_id not in (None, goal["id"]):
            raise UserError(f"You're saving for {goal['name']} now. Open Shared goal again to add to it.")
        added = min(amount, goal["target"] - goal["total"])
        cid = conn.execute("INSERT INTO goal_contributions(goal_id,user_id,amount,created_at) VALUES(?,?,?,?)",
                           (goal["id"], user_id, added, clock.utc_text(now))).lastrowid
        points.spend(conn, user_id, added, "goal", f"goal:{cid}", goal["name"], now)
        if goal["total"] + added >= goal["target"]:
            conn.execute("UPDATE goals SET status='reached' WHERE id=? AND status='active'", (goal["id"],))
        return {**_goal(conn, goal["id"]), "added": added}


def contributors(conn, goal_id: int) -> list[int]:
    return [r[0] for r in conn.execute("SELECT DISTINCT user_id FROM goal_contributions WHERE goal_id=? ORDER BY user_id", (goal_id,))]


def cancel_goal(conn, now: datetime) -> dict:
    """Close the goal and give everyone their points back."""
    with db.tx(conn):
        goal = _require_goal(conn)
        conn.execute("UPDATE goals SET status='cancelled' WHERE id=? AND status='active'", (goal["id"],))
        for row in conn.execute("SELECT id FROM goal_contributions WHERE goal_id=?", (goal["id"],)).fetchall():
            points.reverse(conn, f"goal:{row['id']}", f"Refund: {goal['name']}", now)
    return goal
