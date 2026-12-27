"""One-off, asked for by the server's owner on 2026-12-27: clear the points and logs they made while trying Wilson out.

It runs once, after saving a copy of the database that is never pruned. Delete this file when it has run.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

from . import db

DONE = "fresh_start:2026-12-27"
ASKED_AT = "2026-12-27T21:59:38+00:00"  # what was logged after this was meant


def run(conn, db_path, user_id: int) -> bool:
    """True if it cleared anything now. Raises, with nothing changed, if the copy can't be made."""
    if db.get_setting(conn, DONE):
        return False
    if not conn.execute("SELECT 1 FROM members WHERE user_id=?", (user_id,)).fetchone():
        raise RuntimeError("the server's owner isn't in the house, so nothing was cleared")
    folder = Path(db_path).parent / "backups"
    folder.mkdir(exist_ok=True)
    copy = folder / "before-fresh-start.db"
    copy.unlink(missing_ok=True)
    with closing(sqlite3.connect(copy)) as saved:
        conn.backup(saved)
        count = "SELECT COUNT(*) FROM ledger"
        if (saved.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                or saved.execute(count).fetchone()[0] != conn.execute(count).fetchone()[0]):
            raise RuntimeError("the copy of the database is not right, so nothing was cleared")
    with db.tx(conn):
        for table in ("ledger", "workouts"):
            conn.execute(f"DELETE FROM {table} WHERE user_id=? AND created_at<=?", (user_id, ASKED_AT))
        # an undo from after that time has nothing left to take back
        conn.execute("DELETE FROM ledger WHERE user_id=? AND ref LIKE 'undo:%' AND substr(ref, 6) NOT IN (SELECT ref FROM ledger)", (user_id,))
        conn.execute("DELETE FROM achievements WHERE user_id=?", (user_id,))
        conn.execute("DELETE FROM settings WHERE key=?", (f"level:{user_id}",))
        db.set_setting(conn, DONE, "done")
    return True
