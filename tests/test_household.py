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
    assert achievements.check(conn, ANN, today) == ["first_chore", "streak7"]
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


def test_team_bonus_follows_undo_and_redo(conn, now):
    from datetime import timedelta

    from homebase.core import chores, points, recap

    today = now.date()
    done = []
    for n in range(8):
        chores.add(conn, f"c{n}", 50, "once", today)
        item = next(i for i in chores.listing(conn, today) if i["name"] == f"c{n}")
        user = 1001 if n < 4 else 1002
        chores.complete(conn, item["id"], 0, user, now)
        done.append(item["id"])
    assert recap.award(conn, today, now) == [1001, 1002]
    later = now + timedelta(hours=1)
    chores.undo(conn, done[0], later)
    assert (points.balance(conn, 1001), points.balance(conn, 1002)) == (150, 200)
    chores.complete(conn, done[0], 1, 1001, later)
    assert (points.balance(conn, 1001), points.balance(conn, 1002)) == (225, 225)
    assert recap.award(conn, today, later) == []
    assert [p["points"] for p in recap.week(conn, today)["people"]] == [200, 200]


def test_a_week_of_days_the_best_streak_and_the_next_badge(conn, now):
    from datetime import timedelta

    from homebase.core import achievements, household, points

    today = now.date()
    monday = today - timedelta(days=today.weekday())
    assert (points.best_streak(conn, 1001), set(points.week_days(conn, [1001], monday))) == (0, {"next"})
    for days in (0, 1, 2, 5, 6, 14):  # two days away in between, then a real gap
        points.earn(conn, 1001, 1, "chore", f"d{days}", "", now - timedelta(days=20 - days))
    conn.execute("INSERT INTO away(user_id,start,end) VALUES(1001,?,?)",
                 tuple((today - timedelta(days=20 - n)).isoformat() for n in (3, 4)))
    assert points.best_streak(conn, 1001) == 5
    points.earn(conn, 1002, 1, "chore", "ben", "", now)
    sunday = monday + timedelta(days=6)
    week = points.week_days(conn, [1001, 1002], sunday)
    assert week[today.weekday()] == "done" and week[6] == "next" and week.count("done") == 1
    info = household.profile(conn, 1001, today)
    code, title, done, need = info["upcoming"]
    assert code in achievements.ACHIEVEMENTS and done < need and not code.startswith("streak") and title.isascii()
