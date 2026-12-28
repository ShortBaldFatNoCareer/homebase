"""The shared grocery list. "Cleared" rows are bought and gone; only the rest are on the list."""
import re
from datetime import datetime

from . import clock, db
from .errors import UserError

_LEADING = re.compile(r"^(\d+(?:[./]\d+)?)\s*[x×]?\s+(.+)$", re.IGNORECASE)
_TRAILING = re.compile(r"^(.+?)\s+[x×]\s*(\d+)$", re.IGNORECASE)


def split(text: str) -> list[str]:
    """Comma or newline separated text into tidy, non-empty pieces."""
    return [" ".join(part.split()) for part in re.split(r"[,\n]", text) if part.strip()]


def parse(text: str) -> list[tuple[str, str]]:
    """(name, quantity) pairs. "2 milk" and "eggs x12" carry a quantity."""
    out = []
    for part in split(text):
        name, qty = part, ""
        if match := _LEADING.match(part):
            qty, name = match[1], match[2]
        elif match := _TRAILING.match(part):
            name, qty = match[1], match[2]
        out.append((name[:80], qty[:10]))
    return out


def add(conn, text: str, user_id: int, now: datetime) -> dict[str, list[str]]:
    wanted = parse(text)
    if not wanted:
        raise UserError("Tell me what to add, like: milk, 2 avocados, eggs x12.")
    return add_items(conn, wanted, user_id, now)


def add_items(conn, wanted: list[tuple[str, str]], user_id: int, now: datetime) -> dict[str, list[str]]:
    """Returns the names put on the list ("added") and those that were already waiting ("already")."""
    result = {"added": [], "already": []}
    with db.tx(conn):
        for name, qty in wanted:
            row = conn.execute("SELECT * FROM groceries WHERE name=? AND cleared=0", (name,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO groceries(name,qty,added_by,created_at) VALUES(?,?,?,?)",
                             (name, qty, user_id, clock.utc_text(now)))
                result["added"].append(name)
                continue
            # a bought item coming back starts over; a waiting one keeps its quantity unless a new one is given
            conn.execute("UPDATE groceries SET checked=0, qty=? WHERE id=?",
                         (qty if row["checked"] else qty or row["qty"], row["id"]))
            result["added" if row["checked"] else "already"].append(row["name"])
    return result


def items(conn) -> list:
    return conn.execute("SELECT * FROM groceries WHERE cleared=0 ORDER BY id").fetchall()


def set_checked(conn, item_id: int, state: bool) -> None:
    """Set, not toggle, so two people tapping the same button agree."""
    cur = conn.execute("UPDATE groceries SET checked=? WHERE id=? AND cleared=0", (int(state), item_id))
    if not cur.rowcount:
        raise UserError("That item is no longer on the list.")


def clear_checked(conn) -> int:
    return conn.execute("UPDATE groceries SET cleared=1 WHERE checked=1 AND cleared=0").rowcount


def open_count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM groceries WHERE checked=0 AND cleared=0").fetchone()[0]


def summary(conn, today) -> list[str]:
    count = open_count(conn)
    return [f"🛒 {count} {'thing' if count == 1 else 'things'} on the grocery list"] if count else []
