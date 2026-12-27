import warnings
from datetime import date, timedelta
from functools import partial

import pytest

from homebase import charts
from homebase.core import food

DAY = date(2027, 1, 11)
LONG = "Alexandria Montgomery-Vandersloot with a $5 and $10 name 🌱" * 3


def is_png(buffer):
    return buffer.getvalue()[:8] == b"\x89PNG\r\n\x1a\n"


@pytest.mark.parametrize("chart,data", [
    (charts.points_by_day, {}),
    (charts.points_by_day, {LONG: {DAY: 0}}),
    (charts.points_by_day, {"_ann": {DAY: 10}}),
    (charts.points_by_day, {LONG: {DAY + timedelta(i): i for i in range(40)}, "Ben": {}}),
    (charts.workout_minutes, {}),
    (charts.workout_minutes, {LONG: {DAY: 30}}),
    (charts.bill_spend, {}),
    (charts.bill_spend, {"2027-01": {}}),
    (charts.bill_spend, {"2027-01": {f"$cat {i}": 100 * i for i in range(12)} | {"Other": 5}}),
    (charts.weight_trend, []),
    (charts.weight_trend, [(DAY, 180.0)]),
    (charts.weight_trend, [(DAY, 180.0), (DAY + timedelta(1), 180.0)]),
    (charts.food_week, {}),
    (charts.food_week, {DAY + timedelta(i): {"Fruit": False} for i in range(7)}),
    (charts.food_week, {DAY + timedelta(i): {"Fruit": True, LONG: i == 2} for i in range(7)}),
    (partial(charts.macro_week, targets={}), {}),
    (partial(charts.macro_week, targets={"fat": 60}), {DAY + timedelta(i): dict.fromkeys(food.MOST) for i in range(7)}),
    (partial(charts.macro_week, targets={"calories": 5000, "fat": 1}), {DAY + timedelta(i): dict.fromkeys(food.MOST, 200000 * (i % 2)) for i in range(7)}),
    (charts.project_progress, []),
    (charts.project_progress, [(LONG, 0, 0)] * 25),
    (charts.earnings_mix, {}),
    (charts.earnings_mix, {"chore": 0}),
    (charts.earnings_mix, {f"kind{i}": i for i in range(20)}),
])
def test_edge_cases_render(chart, data):
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)  # missing glyphs and collapsed layouts
        assert is_png(chart(data))


@pytest.mark.parametrize("title", ["Dinner with Sam", LONG, "", "🎉🎉", "👨‍👩‍👧", "寿司", "$5 and $10", "$x^2$", "_snake_case_", "\\frac{", "a\nb", "x" * 100, "ünï çødé"])
def test_the_month_draws_any_title(title):
    first = date(2027, 1, 10)
    items = {first + timedelta(days=n): [(kind, title) for kind in ("event", "bill", "away")[:n % 4]] * (1 + n % 3) for n in range(28)}
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)  # missing glyphs
        assert is_png(charts.month("January 2027", first, 4, DAY, items))


@pytest.mark.parametrize("name", ["Goblet squat", LONG, "", "🏋️", "寿司", "$x^2$", "\\frac{", "_snake_"])
@pytest.mark.parametrize("unit,points", [
    ("lb", []), ("lb", [(DAY, 22.5)]), ("reps", [(DAY + timedelta(i), i % 7 + 1) for i in range(200)]), ("sec", [(DAY, 600)]), ("min", [(DAY, 1), (DAY + timedelta(900), 300)])])
def test_an_exercise_draws_under_any_name(name, unit, points):
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        assert is_png(charts.exercise_trend(name, unit, points))


def test_targets():
    assert is_png(charts.workout_minutes({"Ann": {DAY: 30}}, {"Ann": 90}))
