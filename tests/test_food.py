from datetime import timedelta

import pytest

from homebase.core import food, points, prefs
from homebase.core.errors import UserError

from .conftest import ANN, BEN
from .test_fitness import DAY


def names(rows):
    return [row["what"] for row in rows]


def test_the_time_of_day_is_guessed(now):
    hours = {hour: food.slot_for(now.replace(hour=hour, minute=59)) for hour in range(24)}
    assert [h for h, s in hours.items() if s == "breakfast"] == list(range(3, 11))
    assert [h for h, s in hours.items() if s == "lunch"] == [11, 12, 13, 14]
    assert [h for h, s in hours.items() if s == "dinner"] == [17, 18, 19, 20]
    assert [h for h, s in hours.items() if s == "snack"] == [0, 1, 2, 15, 16, 21, 22, 23]


def test_food_is_written_down_repeated_and_taken_back(conn, now):
    today = now.date()
    food.add(conn, ANN, "  Oatmeal   and berries ", now - DAY, slot="breakfast", groups=("grain", "fruit", "nonsense"))
    food.add(conn, ANN, "toast", now)
    first, = food.usuals(conn, ANN, today)[1:]
    food.repeat(conn, ANN, first["id"], now)
    rows = food.day(conn, ANN, today)
    assert names(rows) == ["toast", "Oatmeal and berries"]
    assert (rows[1]["slot"], rows[1]["groups"]) == ("dinner", "fruit,grain") and food.day(conn, BEN, today) == []
    food.take_back(conn, ANN, rows[1]["id"], today)
    for user_id, food_id in ((ANN, rows[1]["id"]), (BEN, rows[0]["id"]), (ANN, first["id"])):  # gone, not theirs, yesterday's
        with pytest.raises(UserError):
            food.take_back(conn, user_id, food_id, today)
    with pytest.raises(UserError):
        food.repeat(conn, BEN, rows[0]["id"], now)
    assert names(food.day(conn, ANN, today)) == ["toast"] and points.balance(conn, ANN) == 0
    for bad in ("", "   ", "x" * 81):
        with pytest.raises(UserError):
            food.add(conn, ANN, bad, now)


def test_the_day_ends_at_three_in_the_morning(conn, now):
    late = now.replace(hour=2) + DAY
    food.add(conn, ANN, "toast", late)
    food.add(conn, ANN, "oatmeal", late + timedelta(hours=1))
    assert names(food.day(conn, ANN, now.date())) == ["toast"] and names(food.day(conn, ANN, late.date())) == ["oatmeal"]


def test_usuals_are_the_frequent_then_the_new(conn, now):
    for what, days in (("Old", 61), ("Coffee", 60), ("coffee", 3), ("Egg", 2), ("Rice", 1)):
        food.add(conn, ANN, what, now - days * DAY)
    assert names(food.usuals(conn, ANN, now.date())) == ["coffee", "Rice", "Egg"]
    for n in range(30):
        food.add(conn, ANN, f"thing {n}", now)
    assert len(food.usuals(conn, ANN, now.date())) == 25 and food.usuals(conn, BEN, now.date()) == []


def test_macros_are_kept_only_when_turned_on(conn, now):
    def last():
        return tuple(food.day(conn, ANN, now.date())[-1][macro] for macro in food.MOST)

    food.add(conn, ANN, "Toast", now, calories=99999, protein=5)
    assert last() == (None,) * 4
    prefs.change(conn, ANN, numbers=True)
    food.add(conn, ANN, "Toast", now, calories=200, protein=0, fat=3)
    assert last() == (200, 0, None, 3)
    food.repeat(conn, ANN, food.day(conn, ANN, now.date())[-1]["id"], now)
    assert last() == (200, 0, None, 3)
    for wrong in ({"calories": 5001}, {"protein": 501}, {"carbs": 1001}, {"fat": 501}, {"calories": -1}):
        with pytest.raises(UserError):
            food.add(conn, ANN, "Toast", now, **wrong)
    prefs.change(conn, ANN, numbers=False)
    food.repeat(conn, ANN, food.day(conn, ANN, now.date())[-1]["id"], now)
    assert last() == (None,) * 4


def test_a_day_adds_up_only_what_is_known(conn, now):
    prefs.change(conn, ANN, numbers=True)
    food.add(conn, ANN, "Soup", now)
    assert set(food.totals(food.day(conn, ANN, now.date())).values()) == {None}
    food.add(conn, ANN, "Toast", now, calories=200, protein=0)
    food.add(conn, ANN, "Egg", now - DAY, calories=70, protein=6)
    food.add(conn, ANN, "Egg", now, calories=70, protein=6)
    week = food.macro_week(conn, ANN, now.date())
    assert len(week) == 7 and list(week.values())[-2:] == [{"calories": 70, "protein": 6, "carbs": None, "fat": None},
                                                         {"calories": 270, "protein": 6, "carbs": None, "fat": None}]
    assert set(food.macro_week(conn, BEN, now.date())[now.date()].values()) == {None}


def test_targets_are_their_own_and_never_very_low(conn, now):
    with pytest.raises(UserError, match="are off"):
        food.set_targets(conn, ANN, calories=2000)
    prefs.change(conn, ANN, numbers=True)
    assert food.targets(conn, ANN) == {}
    food.set_targets(conn, ANN, calories=2000, protein=120)
    food.set_targets(conn, ANN, calories=1200, carbs=None, fat=60)
    assert food.targets(conn, ANN) == {"calories": 1200, "fat": 60} and food.targets(conn, BEN) == {}
    for wrong in ({"calories": 1199}, {"calories": 0}, {"calories": 5001}, {"protein": 0}, {"fat": -5}):
        with pytest.raises(UserError):
            food.set_targets(conn, ANN, **wrong)
    assert food.targets(conn, ANN) == {"calories": 1200, "fat": 60}
    food.forget(conn, ANN)
    assert food.targets(conn, ANN) == {}


def test_water_goes_up_and_down_but_never_below_nothing(conn, now):
    today = now.date()
    food.drink(conn, ANN, -1, today)
    assert food.water(conn, ANN, today) == 0
    for _ in range(31):
        food.drink(conn, ANN, 1, today)
    food.drink(conn, ANN, -1, today)
    assert (food.water(conn, ANN, today), food.water(conn, ANN, today + DAY), food.water(conn, BEN, today)) == (29, 0, 0)


def test_a_week_of_food_groups(conn, now):
    food.add(conn, ANN, "Salad", now, groups=("veg", "protein"))
    food.add(conn, ANN, "Apple", now, groups=("fruit",))
    food.add(conn, ANN, "Rice", now - 6 * DAY, groups=("grain",))
    food.add(conn, ANN, "Milk", now - 7 * DAY, groups=("dairy",))
    week = food.week(conn, ANN, now.date())
    had = [[label for label, yes in groups.items() if yes] for groups in week.values()]
    assert had == [["Grains"], [], [], [], [], [], ["Fruit", "Vegetables", "Protein"]] and list(week)[-1] == now.date()


def test_deleting_leaves_the_other_persons_food(conn, now):
    for user_id in (ANN, BEN):
        food.add(conn, user_id, "Toast", now)
        food.drink(conn, user_id, 2, now.date())
    food.forget(conn, ANN)
    assert food.day(conn, ANN, now.date()) == [] == food.usuals(conn, ANN, now.date()) and food.water(conn, ANN, now.date()) == 0
    assert names(food.day(conn, BEN, now.date())) == ["Toast"] and food.water(conn, BEN, now.date()) == 2


def test_food_is_private_until_someone_says_otherwise(conn):
    assert prefs.get(conn, ANN) == prefs.Prefs(share_plan=True, share_food=None, numbers=False)
    prefs.change(conn, ANN, share_food=True)
    prefs.change(conn, ANN, numbers=True)
    assert prefs.get(conn, ANN) == prefs.Prefs(True, True, True) and prefs.get(conn, BEN).share_food is None
