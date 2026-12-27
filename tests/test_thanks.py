from datetime import timedelta

from homebase.core import achievements, db, evening, thanks

from .conftest import ANN, BEN


def test_a_post_is_thanked_once_and_the_tuck_in_counts_the_day(conn, now):
    thanks.record(conn, 1, ANN, now)
    thanks.record(conn, 1, ANN, now)
    assert evening.lines(conn, now.date()) == ["Today at home: 💛 1 thank-you"]
    thanks.record(conn, 1, BEN, now + timedelta(hours=8))  # 2 AM still belongs to the same day
    assert evening.lines(conn, now.date()) == ["Today at home: 💛 2 thank-yous"]
    assert evening.lines(conn, now.date() + timedelta(days=1)) == []


def test_ten_thanks_is_an_achievement_for_the_one_saying_it(conn, now):
    for message in range(9):
        thanks.record(conn, message, ANN, now)
    assert achievements.check(conn, ANN, now.date()) == []
    thanks.record(conn, 9, ANN, now)
    assert achievements.check(conn, ANN, now.date()) == ["thanks10"]
    assert achievements.check(conn, ANN, now.date()) == [] == achievements.check(conn, BEN, now.date())


def test_thanks_said_before_an_update_are_kept(tmp_path, monkeypatch, now):
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:db.MIGRATIONS.index(db.THANKS_SCHEMA)])
        old = db.connect(tmp_path / "x.db")
        thanks.record(old, 1, ANN, now)
        old.close()
    conn = db.connect(tmp_path / "x.db")
    thanks.record(conn, 1, BEN, now)
    assert [tuple(row)[:2] for row in conn.execute("SELECT * FROM thanks ORDER BY sender")] == [(1, ANN), (1, BEN)]
