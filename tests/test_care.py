from datetime import timedelta

import pytest

from homebase.core import care, points, undo, wilson
from homebase.core.errors import UserError

from .conftest import ANN, BEN


def test_summary_shows_who_and_when_and_stays_neutral(conn, now):
    assert care.day_lines(conn, now.date()) == ["No meals, walks or grooming logged yet today"]
    morning = now.replace(hour=7, minute=10)
    care.log(conn, "fed", ANN, morning)
    care.log(conn, "walk", ANN, morning.replace(hour=8), together=True)
    care.log(conn, "fed", BEN, morning.replace(hour=17, minute=40))
    assert care.day_lines(conn, now.date()) == [
        "🍽️ Fed 7:10 AM (Ann), 5:40 PM (Ben)", "🦮 Walked 8:10 AM (Ann and Ben)"]
    assert wilson.summary(conn, now.date())[1].startswith("🍽️ Fed")


def test_second_meal_within_four_hours_needs_a_yes(conn, now):
    care.log(conn, "fed", ANN, now)
    with pytest.raises(care.RecentlyFed, match="Ann fed him at"):
        care.log(conn, "fed", BEN, now + timedelta(hours=3, minutes=59))
    care.log(conn, "fed", BEN, now + timedelta(hours=1), again=True)
    care.log(conn, "fed", BEN, now + timedelta(hours=5, minutes=1))


def test_paid_limits_are_per_household(conn, now):
    walks = [care.log(conn, "walk", who, now + timedelta(minutes=i))[1] for i, who in enumerate((ANN, BEN, ANN, BEN))]
    assert walks == [5, 5, 5, 0]
    assert [care.log(conn, "fed", ANN, now + timedelta(minutes=i), again=True)[1] for i in range(3)] == [2, 2, 0]
    monday = now - timedelta(days=now.weekday())
    assert [care.log(conn, "groom", ANN, monday + timedelta(days=d))[1] for d in (0, 6, 7)] == [10, 0, 10]


def test_walking_together_pays_both_and_undo_takes_both_back(conn, now):
    care_id, amount = care.log(conn, "walk", ANN, now, together=True)
    assert amount == 5 and points.balance(conn, ANN) == points.balance(conn, BEN) == 5
    assert points.streak(conn, BEN, now.date()) == 1
    assert care.undo(conn, care_id, now) == "Wilson's walk"
    assert points.balance(conn, ANN) == points.balance(conn, BEN) == 0
    assert care.day_lines(conn, now.date()) == ["No meals, walks or grooming logged yet today"]
    with pytest.raises(UserError):
        care.undo(conn, care_id, now)
    # the undone walk gives its paid slot back
    assert care.log(conn, "walk", ANN, now + timedelta(minutes=1))[1] == 5


def test_slash_undo_covers_care_for_48_hours(conn, now):
    care_id, _ = care.log(conn, "walk", ANN, now)
    with pytest.raises(UserError):
        care.undo(conn, care_id, now + timedelta(hours=49))
    assert undo.undo_last(conn, ANN, now + timedelta(hours=47)) == "↩️ Undid Wilson's walk."
    assert points.balance(conn, ANN) == 0


def test_dinner_nudge_only_when_care_is_a_habit(conn, now):
    today = now.date()
    for back in (1, 2):
        care.log(conn, "walk", ANN, now - timedelta(days=back))
    assert not care.dinner_unlogged(conn, today)
    care.log(conn, "fed", ANN, now.replace(hour=8))
    assert care.dinner_unlogged(conn, today)
    conn.execute("INSERT INTO away(user_id,start,end) VALUES(NULL,?,?)", (today.isoformat(), today.isoformat()))
    assert not care.dinner_unlogged(conn, today)
    conn.execute("DELETE FROM away")
    care.log(conn, "fed", BEN, now.replace(hour=17))
    assert not care.dinner_unlogged(conn, today)
