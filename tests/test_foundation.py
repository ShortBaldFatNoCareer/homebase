from datetime import date, datetime, timedelta

import pytest

from homebase.core import away, clock, db, points, recur
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def test_nested_tx_rolls_back_whole_outer_block(conn):
    with pytest.raises(RuntimeError):
        with db.tx(conn):
            with db.tx(conn):
                db.set_setting(conn, "a", 1)
            raise RuntimeError
    assert db.get_setting(conn, "a") is None


def test_inner_failure_keeps_outer(conn):
    with db.tx(conn):
        db.set_setting(conn, "a", 1)
        with pytest.raises(RuntimeError):
            with db.tx(conn):
                db.set_setting(conn, "b", 1)
                raise RuntimeError
    assert db.get_setting(conn, "a") == "1" and db.get_setting(conn, "b") is None


def test_ledger_is_idempotent_and_undo_loops_do_not_farm(conn, now):
    for rev in range(10):
        assert points.earn(conn, ANN, 10, "chore", f"chore:1:{rev}", "x", now)
        assert not points.earn(conn, ANN, 10, "chore", f"chore:1:{rev}", "x", now)
        if rev < 9:
            assert points.reverse(conn, f"chore:1:{rev}", "undo", now)
            assert not points.reverse(conn, f"chore:1:{rev}", "undo", now)
    assert points.balance(conn, ANN) == points.xp(conn, ANN) == 10


def test_spending_keeps_xp_and_cannot_overdraw(conn, now):
    points.earn(conn, ANN, 100, "chore", "c", "", now)
    points.spend(conn, ANN, 60, "store", "s", "", now)
    assert (points.balance(conn, ANN), points.xp(conn, ANN)) == (40, 100)
    with pytest.raises(UserError):
        points.spend(conn, ANN, 41, "store", "s2", "", now)
    points.reverse(conn, "c", "", now)
    assert points.balance(conn, ANN) == -60


def test_levels():
    assert [points.level(x) for x in (0, 99, 100, 299, 300)] == [1, 1, 2, 2, 3]


def test_streak_rollover_gap_and_away(conn):
    today = date(2027, 1, 13)
    for back in (1, 2, 5):
        day = today - timedelta(days=back)
        points.earn(conn, ANN, 0, "chore", f"c{back}", "", datetime(day.year, day.month, day.day, 23, 30, tzinfo=TZ))
    assert points.streak(conn, ANN, today) == 2
    away.add(conn, ANN, today - timedelta(days=3), today - timedelta(days=3), today)
    conn.execute("INSERT INTO away(user_id,start,end) VALUES(NULL,'2027-01-09','2027-01-09')")
    assert points.streak(conn, ANN, today) == 3
    assert points.streak(conn, BEN, today) == 0
    assert clock.household_day(datetime(2027, 1, 14, 2, 59, tzinfo=TZ)) == today


@pytest.mark.parametrize("rule,due,done,want", [
    ("once", (2027, 1, 1), (2027, 1, 1), None),
    ("daily", (2027, 1, 1), (2027, 1, 5), (2027, 1, 6)),
    ("every:14", (2027, 1, 1), (2027, 1, 5), (2027, 1, 19)),
    ("weekly:mon,thu", (2027, 1, 11), (2027, 1, 12), (2027, 1, 14)),
    ("weekly:mon", (2027, 1, 11), (2027, 1, 10), (2027, 1, 18)),
    ("monthly:31", (2027, 1, 31), (2027, 1, 31), (2027, 2, 28)),
    ("monthly:31", (2028, 1, 31), (2028, 1, 31), (2028, 2, 29)),
    ("monthly:31", (2027, 2, 28), (2027, 2, 28), (2027, 3, 31)),
    ("monthly:1", (2026, 12, 1), (2026, 12, 9), (2027, 1, 1)),
    ("yearly:02-29", (2027, 2, 28), (2027, 2, 28), (2028, 2, 29)),
])
def test_next_after(rule, due, done, want):
    assert recur.next_after(rule, date(*due), date(*done)) == (date(*want) if want else None)


def test_rule_parsing():
    assert recur.parse(" Weekly: Thursday, mon ") == "weekly:mon,thu"
    for bad in ("", "every:0", "every:x", "weekly:", "weekly:foo", "monthly:32", "yearly:02-30", "daily:3", "sometimes"):
        with pytest.raises(UserError):
            recur.parse(bad)


def test_schedules_in_plain_words():
    wednesday = date(2027, 1, 13)
    for said, rule in (("every day", "daily"), ("Every Week", "weekly:wed"), ("weekly", "weekly:wed"), ("every 3 days", "every:3"),
                       ("every 2 weeks", "every:14"), ("mondays", "weekly:mon"), ("every Tuesday and Thurs", "weekly:tue,thu"),
                       ("monthly", "monthly:13"), ("monthly on the 1st", "monthly:1"), ("yearly", "yearly:01-13"),
                       ("just once", "once"), ("weekly:mon,thu", "weekly:mon,thu")):
        assert recur.parse(said, wednesday) == rule, said
    for said in ("every", "monster", "every 0 days", "every 60 weeks", "monthly on the 40th", ""):
        with pytest.raises(UserError):
            recur.parse(said, wednesday)
    with pytest.raises(UserError):  # nothing to hang "monthly" on
        recur.parse("monthly")
