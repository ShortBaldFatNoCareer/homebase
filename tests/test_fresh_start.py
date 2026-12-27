import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from homebase.core import achievements, chores, db, fitness, fresh_start, points

from .conftest import ANN, BEN

ASKED = datetime.fromisoformat(fresh_start.ASKED_AT)


@pytest.fixture
def house(tmp_path):
    conn = db.connect(tmp_path / "homebase.db")
    for uid in (ANN, BEN):
        conn.execute("INSERT INTO members(user_id,name,joined_at) VALUES(?,?,'2026-12-27')", (uid, str(uid)))
    yield conn, tmp_path
    conn.close()


def test_it_clears_one_person_once_and_keeps_a_copy(house):
    conn, folder = house
    before, after = ASKED - timedelta(hours=1), ASKED + timedelta(hours=1)
    today = before.date()
    chores.add(conn, "Dishes", 5, "daily", today)
    item = chores.due(conn, today)[0]
    chores.complete(conn, item["id"], item["rev"], ANN, before)
    chores.undo(conn, item["id"], before)
    for uid in (ANN, BEN):
        fitness.log(conn, uid, "Gym", 30, "", before)
        achievements.check(conn, uid, today)
        db.set_setting(conn, f"level:{uid}", 2)
    points.earn(conn, ANN, 7, "chore", "early", "", before)
    points.reverse(conn, "early", "undo", after)
    others = [dict(r) for r in conn.execute("SELECT * FROM ledger WHERE user_id=?", (BEN,))]

    assert fresh_start.run(conn, folder / "homebase.db", ANN)
    assert points.balance(conn, ANN) == points.xp(conn, ANN) == 0 == points.streak(conn, ANN, today)
    assert not conn.execute("SELECT 1 FROM workouts WHERE user_id=?", (ANN,)).fetchone() and not achievements.earned(conn, ANN)
    assert db.get_setting(conn, f"level:{ANN}") is None and db.get_setting(conn, f"level:{BEN}") == "2"
    assert [dict(r) for r in conn.execute("SELECT * FROM ledger WHERE user_id=?", (BEN,))] == others and others
    assert [c["chore_id"] for c in chores.due(conn, today)] == [item["chore_id"]]

    saved = sqlite3.connect(folder / "backups" / "before-fresh-start.db")
    assert saved.execute("SELECT COUNT(*) FROM workouts").fetchone()[0] == 2
    saved.close()

    fitness.log(conn, ANN, "Gym", 30, "", after)
    assert not fresh_start.run(conn, folder / "homebase.db", ANN) and points.balance(conn, ANN) == 10


def test_what_was_logged_after_asking_stays(house):
    conn, folder = house
    points.earn(conn, ANN, 5, "chore", "meant", "", ASKED.astimezone(timezone.utc) + timedelta(seconds=1))
    fresh_start.run(conn, folder / "homebase.db", ANN)
    assert points.balance(conn, ANN) == 5


def test_nothing_is_cleared_without_a_copy(house):
    conn, folder = house
    points.earn(conn, ANN, 5, "chore", "one", "", ASKED - timedelta(hours=1))
    with pytest.raises(RuntimeError, match="isn't in the house"):
        fresh_start.run(conn, folder / "homebase.db", None)
    (folder / "backups").write_text("in the way")
    with pytest.raises(OSError):
        fresh_start.run(conn, folder / "homebase.db", ANN)
    assert points.balance(conn, ANN) == 5 and db.get_setting(conn, fresh_start.DONE) is None
