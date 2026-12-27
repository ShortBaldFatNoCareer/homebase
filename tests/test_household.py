import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from homebase.bot import HomebaseBot
from homebase.config import Config
from homebase.core import achievements, db, household, points
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def test_join_rules(conn, now):
    conn.execute("DELETE FROM members")
    with pytest.raises(UserError):
        household.join(conn, ANN, ANN, "Ann", now, can_manage=False)
    with pytest.raises(UserError):
        household.join(conn, ANN, BEN, "Ben", now, can_manage=True)
    household.join(conn, ANN, ANN, "Ann", now, can_manage=True)
    with pytest.raises(UserError):  # a second person can't add themselves, even with the permission
        household.join(conn, BEN, BEN, "Ben", now, can_manage=True)
    household.join(conn, ANN, BEN, "Ben", now)
    for target in (BEN, 3):
        with pytest.raises(UserError):
            household.join(conn, ANN, target, "x", now)
    assert len(db.members(conn)) == 2


def test_achievements_once_and_undone_chores_do_not_count(conn, now):
    today = now.date()
    points.earn(conn, ANN, 10, "chore", "chore:1:0", "Dishes", now)
    points.reverse(conn, "chore:1:0", "undo", now)
    assert achievements.check(conn, ANN, today) == []
    for back in range(7):
        points.earn(conn, ANN, 0, "chore", f"c{back}", "", now - timedelta(days=back))
    titles = [t for t, _ in achievements.check(conn, ANN, today)]
    assert titles == ["🧹 First chore", "🔥 One week streak"]
    assert achievements.check(conn, ANN, today) == []


def test_profile(conn, now):
    points.earn(conn, ANN, 150, "chore", "a", "Dishes", now)
    points.spend(conn, ANN, 20, "store", "b", "Tea", now)
    info = household.profile(conn, ANN, now.date())
    assert (info["level"], info["into_level"], info["level_size"], info["balance"]) == (2, 50, 200, 130)
    assert [r["delta"] for r in info["history"]] == [-20, 150]


def test_cog_loads_and_announces_each_level_once(conn, now):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.household")
        for name in ("setup", "join", "me", "away"):
            assert bot.tree.get_command(name)
        assert bot.tree.get_command("setup").default_permissions.manage_guild
        posted = []

        async def post(channel, text, **kwargs):
            posted.append(text)

        bot.post = post
        announce = bot.extensions["homebase.cogs.household"].announce
        points.earn(conn, ANN, 150, "bonus", "a", "", now)
        await announce(bot, ANN)
        points.reverse(conn, "a", "", now)
        await announce(bot, ANN)
        points.earn(conn, ANN, 150, "bonus", "b", "", now)
        await announce(bot, ANN)
        assert len([t for t in posted if "level 2" in t]) == 1

    asyncio.run(run())
