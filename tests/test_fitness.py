import asyncio
from datetime import date, timedelta
from pathlib import Path

import pytest

from homebase.bot import HomebaseBot
from homebase.cogs.fitness import LogWorkoutButton
from homebase.config import Config
from homebase.core import fitness, points
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ

DAY = timedelta(days=1)


def monday(now):
    return now - 2 * DAY


def test_short_workouts_record_but_only_one_payment_per_day(conn, now):
    assert fitness.log(conn, ANN, "Walk", 9, "", now)["points"] == 0
    assert fitness.log(conn, ANN, "Walk", 10, "", now)["points"] == 10
    assert fitness.log(conn, ANN, "Gym", 60, "", now)["points"] == 0
    assert conn.execute("SELECT COUNT(*) FROM workouts").fetchone()[0] == 3
    assert fitness.week_count(conn, ANN, now.date()) == 1
    for bad in (0, 601):
        with pytest.raises(UserError):
            fitness.log(conn, ANN, "Walk", bad, "", now)


def test_week_cap_target_bonus_and_streak(conn, now):
    results = [fitness.log(conn, ANN, "Run", 20, "", monday(now) + i * DAY) for i in range(6)]
    assert [r["points"] for r in results] == [10, 10, 25, 10, 10, 0]
    assert [r["bonus"] for r in results] == [False, False, True, False, False, False]
    assert points.streak(conn, ANN, (monday(now) + 5 * DAY).date()) == 6


def test_undo_reverses_and_relogging_cannot_farm(conn, now):
    for i in range(3):
        fitness.log(conn, ANN, "Run", 20, "", monday(now) + i * DAY)
    for _ in range(4):
        assert fitness.undo_last(conn, ANN, now)["points"] == -25
        assert points.balance(conn, ANN) == 20
        assert fitness.log(conn, ANN, "Run", 20, "", now)["points"] == 25
    assert points.balance(conn, ANN) == points.xp(conn, ANN) == 45


def test_undo_keeps_payment_while_another_workout_qualifies(conn, now):
    fitness.log(conn, ANN, "Walk", 30, "", now)
    fitness.log(conn, ANN, "Walk", 30, "", now)
    assert fitness.undo_last(conn, ANN, now)["points"] == 0
    assert fitness.undo_last(conn, ANN, now)["points"] == -10
    with pytest.raises(UserError):
        fitness.undo_last(conn, ANN, now)


def test_undo_leaves_earlier_weeks(conn, now):
    fitness.log(conn, ANN, "Walk", 30, "", now)
    with pytest.raises(UserError):
        fitness.undo_last(conn, ANN, now + 7 * DAY)


def test_target_changes_next_monday(conn, now):
    today = now.date()
    assert fitness.set_target(conn, ANN, 5, today) == date(2027, 1, 18)
    assert fitness.target(conn, ANN, today) == 3
    assert fitness.target(conn, ANN, date(2027, 1, 18)) == 5
    fitness.set_target(conn, ANN, 2, date(2027, 1, 19))
    assert fitness.target(conn, ANN, date(2027, 1, 19)) == 5
    assert fitness.target(conn, ANN, date(2027, 1, 25)) == 2
    with pytest.raises(UserError):
        fitness.set_target(conn, ANN, 6, today)


def test_weekly_minutes_and_summary(conn, now):
    assert fitness.summary(conn, now.date()) == []
    fitness.log(conn, ANN, "Walk", 30, "", now - 7 * DAY)
    fitness.log(conn, ANN, "Walk", 40, "", now)
    weeks = fitness.weekly_minutes(conn, ANN, now.date(), weeks=3)
    assert list(weeks.values()) == [0, 30, 40]
    assert fitness.summary(conn, now.date()) == ["💪 Ann: 1 of 3 workout days this week"]


def test_weight_is_private_replaceable_and_deletable(conn, now):
    today = now.date()
    fitness.log_weight(conn, ANN, 180.04, today - DAY)
    fitness.log_weight(conn, ANN, 181, today)
    assert fitness.log_weight(conn, ANN, 179.55, today) == 179.6
    fitness.log_weight(conn, BEN, 200, today)
    assert fitness.weight_history(conn, ANN) == [(today - DAY, 180.0), (today, 179.6)]
    assert fitness.summary(conn, today) == [] and points.balance(conn, ANN) == 0
    for bad in (0, 2000, float("nan")):
        with pytest.raises(UserError):
            fitness.log_weight(conn, ANN, bad, today)
    assert fitness.delete_weights(conn, ANN) == 2
    assert fitness.weight_history(conn, BEN) == [(today, 200.0)]


def test_cog_loads_and_button_round_trips(conn):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.fitness")
        assert bot.tree.get_command("fit").get_command("delete_weight")
        custom_id = LogWorkoutButton().item.custom_id
        match = LogWorkoutButton.__discord_ui_compiled_template__.fullmatch(custom_id)
        assert (await LogWorkoutButton.from_custom_id(None, LogWorkoutButton().item, match)).item.custom_id == custom_id

    asyncio.run(run())
