"""Bills: a rule per bill, one open instance at a time, reminders, what was paid and who owes whom. No points."""
import re
import sqlite3
from datetime import date, datetime, timedelta

from . import clock, db, recur
from .errors import UserError

CATEGORIES = ("Housing", "Utilities", "Subscriptions", "Insurance", "Transport", "Other")
STAGES = (0, 1, 3)  # days before the due date, most urgent first
UNPAY_WINDOW = timedelta(hours=48)
MAX_CENTS = 100_000_000
EVEN = (None, 50)  # a split is (whose part, percent)


def parse_money(text: str) -> int:
    """'$1,234.56' or '45' -> cents."""
    match = re.fullmatch(r"\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?", text.strip())
    if match:
        cents = int(match[1].replace(",", "")) * 100 + int((match[2] or "").ljust(2, "0"))
        if cents <= MAX_CENTS:
            return cents
    raise UserError(f"I can't read the amount \"{text}\". Try 45 or $1,234.56.")


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


_OPEN = """SELECT i.id, i.bill_id, i.due, i.cents, i.rev, b.name, b.category, b.payer, b.autopay, b.rule,
           b.split_user, b.split_pct
           FROM bill_instances i JOIN bills b ON b.id=i.bill_id WHERE i.status='open' AND b.active=1"""


def open_instances(conn) -> list:
    return conn.execute(f"{_OPEN} ORDER BY i.due, b.name").fetchall()


def active_bills(conn) -> list:
    return conn.execute("SELECT * FROM bills WHERE active=1 ORDER BY name").fetchall()


def instance(conn, instance_id: int):
    row = conn.execute("""SELECT i.*, b.name, b.payer, b.autopay, b.active, b.split_user, b.split_pct FROM bill_instances i
                          JOIN bills b ON b.id=i.bill_id WHERE i.id=?""", (instance_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that bill any more.")
    return row


def get(conn, bill_id: int):
    row = conn.execute("SELECT * FROM bills WHERE id=? AND active=1", (bill_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that bill any more.")
    return row


def _category(conn, text: str) -> str:
    text = text.strip()[:40] or "Other"
    used = [r[0] for r in conn.execute("SELECT DISTINCT category FROM bills")]
    return next((c for c in [*CATEGORIES, *used] if c.lower() == text.lower()), text)


def _check(conn, name: str, cents: int, payer: int | None) -> None:
    if not name:
        raise UserError("The bill needs a name.")
    if not 0 <= cents <= MAX_CENTS:
        raise UserError("That amount is out of range.")
    if payer is not None:
        _check_member(conn, payer)


def _check_member(conn, user_id: int) -> None:
    if not conn.execute("SELECT 1 FROM members WHERE user_id=?", (user_id,)).fetchone():
        raise UserError("The payer needs to be someone in the household.")


def _split(conn, split: tuple[int | None, int]) -> tuple[int | None, int]:
    user_id, percent = split
    if not 0 <= percent <= 100:
        raise UserError("A part is between 0 and 100 percent.")
    if percent == 50 or user_id is None:
        return EVEN
    _check_member(conn, user_id)
    return split


def add(conn, name: str, cents: int, rule: str, start: date, *, category: str = "Other",
        payer: int | None = None, autopay: bool = False, split: tuple[int | None, int] = EVEN) -> int:
    """The first due date is on or after `start`."""
    name, rule = name.strip()[:60], recur.parse(rule, start)
    _check(conn, name, cents, payer)
    with db.tx(conn):
        try:
            bill_id = conn.execute("INSERT INTO bills(name,cents,category,rule,payer,autopay,split_user,split_pct) VALUES(?,?,?,?,?,?,?,?)",
                                   (name, cents, _category(conn, category), rule, payer, int(autopay), *_split(conn, split))).lastrowid
        except sqlite3.IntegrityError:
            raise UserError(f"There's already a bill called {name}.") from None
        conn.execute("INSERT INTO bill_instances(bill_id,due,cents) VALUES(?,?,?)",
                     (bill_id, recur.on_or_after(rule, start).isoformat(), cents))
    return bill_id


def edit(conn, bill_id: int, today: date, *, name: str | None = None, cents: int | None = None, rule: str | None = None,
         start: date | None = None, category: str | None = None, payer: int | None = None, autopay: bool | None = None,
         split: tuple[int | None, int] | None = None) -> None:
    """None leaves a field as it is. A new rule or start date moves the open instance."""
    with db.tx(conn):
        old = get(conn, bill_id)
        new_name = old["name"] if name is None else name.strip()[:60]
        new_cents = old["cents"] if cents is None else cents
        new_rule = old["rule"] if rule is None else recur.parse(rule, start or today)
        new_payer = old["payer"] if payer is None else payer
        _check(conn, new_name, new_cents, new_payer)
        try:
            conn.execute("UPDATE bills SET name=?, cents=?, category=?, rule=?, payer=?, autopay=?, split_user=?, split_pct=? WHERE id=?",
                         (new_name, new_cents, old["category"] if category is None else _category(conn, category), new_rule,
                          new_payer, old["autopay"] if autopay is None else int(autopay),
                          *((old["split_user"], old["split_pct"]) if split is None else _split(conn, split)), bill_id))
        except sqlite3.IntegrityError:
            raise UserError(f"There's already a bill called {new_name}.") from None
        row = conn.execute("SELECT * FROM bill_instances WHERE bill_id=? AND status='open'", (bill_id,)).fetchone()
        if row:
            due = date.fromisoformat(row["due"])
            if start is not None or new_rule != old["rule"]:
                due = recur.on_or_after(new_rule, start or due)
            try:
                conn.execute("UPDATE bill_instances SET due=?, cents=? WHERE id=? AND status='open'",
                             (due.isoformat(), new_cents, row["id"]))
            except sqlite3.IntegrityError:
                raise UserError("That bill already has a record for that date. Pick another day.") from None
        elif start is not None:
            conn.execute("INSERT OR IGNORE INTO bill_instances(bill_id,due,cents) VALUES(?,?,?)",
                         (bill_id, recur.on_or_after(new_rule, start).isoformat(), new_cents))
        reconcile(conn, today)


def remove(conn, bill_id: int) -> str:
    """History stays; the open instance is closed."""
    with db.tx(conn):
        name = get(conn, bill_id)["name"]
        conn.execute("UPDATE bills SET active=0 WHERE id=?", (bill_id,))
        conn.execute("UPDATE bill_instances SET status='skipped', rev=rev+1 WHERE bill_id=? AND status='open'", (bill_id,))
    return name


def reconcile(conn, today: date) -> None:
    with db.tx(conn):
        rows = conn.execute("""SELECT id, rule, cents FROM bills b WHERE active=1
                               AND NOT EXISTS (SELECT 1 FROM bill_instances WHERE bill_id=b.id AND status='open')""").fetchall()
        for bill in rows:
            last = conn.execute("SELECT MAX(due) FROM bill_instances WHERE bill_id=?", (bill["id"],)).fetchone()[0]
            if last:
                # counted from the due date, so paying early or late never shifts the schedule
                due = recur.next_after(bill["rule"], date.fromisoformat(last), date.fromisoformat(last))
            else:
                due = recur.on_or_after(bill["rule"], today)
            if due:
                conn.execute("INSERT OR IGNORE INTO bill_instances(bill_id,due,cents) VALUES(?,?,?)",
                             (bill["id"], due.isoformat(), bill["cents"]))


def pay(conn, instance_id: int, rev: int, user_id: int, cents: int | None, now: datetime, bill_id: int | None = None) -> dict:
    """Mark paid by `user_id`. `cents` None means the expected amount. A form that was open a while says which bill it was for,
    because an undo can hand its instance id to another one."""
    if cents is not None and not 0 <= cents <= MAX_CENTS:
        raise UserError("That amount is out of range.")
    today = clock.household_day(now)
    with db.tx(conn):
        _check_member(conn, user_id)
        done = conn.execute(
            """UPDATE bill_instances SET status='paid', paid_cents=COALESCE(?,cents), paid_by=?, paid_on=?, rev=rev+1
               WHERE id=? AND status='open' AND rev=? AND bill_id=COALESCE(?,bill_id)""",
            (cents, user_id, today.isoformat(), instance_id, rev, bill_id)).rowcount
        if not done:
            raise UserError("That one is already taken care of.")
        _owe(conn, instance_id)
        db.set_setting(conn, f"bill_paid_at:{instance_id}", clock.utc_text(now))
        reconcile(conn, today)
        row = instance(conn, instance_id)
        nxt = conn.execute("SELECT due FROM bill_instances WHERE bill_id=? AND status='open'", (row["bill_id"],)).fetchone()
    return {"id": instance_id, "bill_id": row["bill_id"], "rev": row["rev"], "name": row["name"], "cents": row["paid_cents"],
            "due": date.fromisoformat(row["due"]), "next_due": date.fromisoformat(nxt[0]) if nxt else None}


def _owe(conn, instance_id: int) -> None:
    """Note what the one who didn't pay owes for this payment."""
    row = instance(conn, instance_id)
    other = next((m["user_id"] for m in db.members(conn) if m["user_id"] != row["paid_by"]), None)
    if other is None:
        return
    percent = row["split_pct"] if row["split_user"] in (None, other) else 100 - row["split_pct"]
    conn.execute("UPDATE bill_instances SET owed_by=?, owed_cents=? WHERE id=?", (other, row["paid_cents"] * percent // 100, instance_id))


def owed(conn) -> tuple[int, int, int] | None:
    """(who owes, who is owed, cents) over every payment and payback so far, or None when it's even."""
    people = [m["user_id"] for m in db.members(conn)]
    if len(people) < 2:
        return None
    first, second = people
    owes = dict(conn.execute("SELECT owed_by, SUM(owed_cents) FROM bill_instances WHERE status='paid' GROUP BY owed_by").fetchall())
    gave = dict(conn.execute("SELECT from_user, SUM(cents) FROM paybacks WHERE undone=0 GROUP BY from_user").fetchall())
    total = owes.get(first, 0) - gave.get(first, 0) - owes.get(second, 0) + gave.get(second, 0)
    if not total:
        return None
    return (first, second, total) if total > 0 else (second, first, -total)


def pay_back(conn, cents: int, now: datetime, owes: int) -> int:
    """Record that `owes` paid the other person back. Only as much as is owed, so a form left open can't turn it around."""
    with db.tx(conn):
        now_owed = owed(conn)
        if now_owed is None or now_owed[0] != owes:
            raise UserError("That's settled already.")
        if not 0 < cents <= now_owed[2]:
            raise UserError(f"It can be anything up to {money(now_owed[2])}.")
        return conn.execute("INSERT INTO paybacks(from_user,cents,created_at) VALUES(?,?,?)", (owes, cents, clock.utc_text(now))).lastrowid


def undo_pay_back(conn, payback_id: int, now: datetime) -> int:
    """Take a payback back within 48 hours. Returns its cents."""
    with db.tx(conn):
        row = conn.execute("SELECT * FROM paybacks WHERE id=? AND undone=0", (payback_id,)).fetchone()
        if row is None:
            raise UserError("That one is already undone.")
        if now - datetime.fromisoformat(row["created_at"]) > UNPAY_WINDOW:
            raise UserError("Paying back can only be undone for 48 hours.")
        conn.execute("UPDATE paybacks SET undone=1 WHERE id=?", (payback_id,))
    return row["cents"]


def recent(conn, count: int) -> list:
    return conn.execute("""SELECT i.paid_on, i.paid_by, i.paid_cents, i.owed_by, i.owed_cents, b.name FROM bill_instances i
                           JOIN bills b ON b.id=i.bill_id WHERE i.status='paid' ORDER BY i.paid_on DESC, i.id DESC LIMIT ?""", (count,)).fetchall()


def unpay(conn, instance_id: int, now: datetime) -> str:
    with db.tx(conn):
        row = instance(conn, instance_id)
        if row["status"] != "paid":
            raise UserError("There's no payment to undo there.")
        paid_at = db.get_setting(conn, f"bill_paid_at:{instance_id}")
        if not paid_at or now - datetime.fromisoformat(paid_at) > UNPAY_WINDOW:
            raise UserError("Payments can only be undone for 48 hours.")
        conn.execute("DELETE FROM bill_instances WHERE bill_id=? AND status='open'", (row["bill_id"],))  # this one takes its place
        conn.execute("""UPDATE bill_instances SET status=?, paid_cents=NULL, paid_by=NULL, paid_on=NULL, owed_by=NULL, owed_cents=0, rev=rev+1
                        WHERE id=? AND status='paid'""", ("open" if row["active"] else "skipped", instance_id))
    return row["name"]


def skip(conn, instance_id: int, rev: int, today: date) -> str:
    with db.tx(conn):
        if not conn.execute("UPDATE bill_instances SET status='skipped', rev=rev+1 WHERE id=? AND status='open' AND rev=?",
                            (instance_id, rev)).rowcount:
            raise UserError("That one is already taken care of.")
        reconcile(conn, today)
        return instance(conn, instance_id)["name"]


def summary(conn, today: date, skip: int | None = None) -> list[str]:
    """`skip` is an instance already shown elsewhere."""
    overdue, soon = [], []
    for row in open_instances(conn):
        if row["id"] == skip:
            continue
        due = date.fromisoformat(row["due"])
        if due < today:
            overdue.append(f"{row['name']} ({due:%b} {due.day})")
        elif due <= today + timedelta(days=7):
            when = "today" if due == today else "tomorrow" if due == today + timedelta(days=1) else f"{due:%a %b} {due.day}"
            soon.append(f"🧾 {row['name']} {money(row['cents'])}, due {when}")
    return ([f"🧾 Still open: {', '.join(overdue)}"] if overdue else []) + soon


def monthly_by_category(conn, today: date, months: int = 6) -> dict[str, dict[str, int]]:
    out = {}
    for back in range(months - 1, -1, -1):
        year, month = divmod(today.year * 12 + today.month - 1 - back, 12)
        out[f"{year}-{month + 1:02d}"] = {}
    rows = conn.execute("""SELECT substr(i.paid_on,1,7) m, b.category c, SUM(i.paid_cents) s FROM bill_instances i
                           JOIN bills b ON b.id=i.bill_id WHERE i.status='paid' GROUP BY m, c""")
    for row in rows:
        if row["m"] in out:
            out[row["m"]][row["c"]] = row["s"]
    return out


def _sent_key(reminder: dict) -> str:
    return f"bill_reminder:{reminder['bill_id']}:{reminder['instance_id']}:{reminder['due'].isoformat()}:{reminder['stage']}"


def reminders(conn, today: date) -> list[dict]:
    """Unsent reminders. Only the most urgent stage reached counts, so downtime never causes a burst."""
    out = []
    for row in open_instances(conn):
        due = date.fromisoformat(row["due"])
        left = (due - today).days
        stage = next((s for s in STAGES if left <= s), None)
        if left < 0 or stage is None or (row["autopay"] and stage != 0):
            continue
        reminder = {"instance_id": row["id"], "bill_id": row["bill_id"], "rev": row["rev"], "name": row["name"],
                    "cents": row["cents"], "due": due, "stage": stage, "payer": row["payer"], "autopay": bool(row["autopay"])}
        if db.get_setting(conn, _sent_key(reminder)) is None:
            out.append(reminder)
    return out


def mark_reminded(conn, reminder: dict) -> None:
    db.set_setting(conn, _sent_key(reminder), 1)
