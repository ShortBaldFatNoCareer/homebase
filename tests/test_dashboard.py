import asyncio
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from homebase.bot import HomebaseBot
from homebase.cogs import dashboard
from homebase.config import Config
from homebase.core import away, backup, db, points, recap

from .conftest import ANN, BEN, TZ

TODAY = date(2027, 1, 13)
MONDAY = date(2027, 1, 11)


def at(day, hour=12):
    return datetime(day.year, day.month, day.day, hour, tzinfo=TZ)


def earn(conn, user_id, amount, day, ref, category="chore"):
    points.earn(conn, user_id, amount, category, ref, "", at(day))


def test_recap_compares_each_person_with_their_own_past(conn, now):
    earn(conn, ANN, 40, MONDAY - timedelta(weeks=2), "a")
    earn(conn, ANN, 20, MONDAY - timedelta(weeks=1), "b")
    earn(conn, ANN, 50, MONDAY, "c")
    earn(conn, ANN, 25, MONDAY, f"team:{MONDAY}:{ANN}", "bonus")  # not part of the week it rewards
    data = recap.week(conn, TODAY)
    ann, ben = data["people"]
    assert (data["start"], data["end"]) == (MONDAY, MONDAY + timedelta(6))
    assert (data["total"], ann["points"], ann["usual"], ben["usual"]) == (50, 50, 30, None)
    text = "\n".join(recap.lines(data, final=True))
    assert "Ann" not in text and "points" not in text  # she did no chore, workout or meal, and points are only ever counted together
    title, toward, target, days, counts, usual = recap.card(data)
    assert (toward, days[0], counts, usual) == (50, "done", [], 30)


def test_team_bonus_pays_both_once_and_ignores_bonus_rows(conn, now):
    earn(conn, ANN, 399, MONDAY, "a")
    earn(conn, BEN, 100, MONDAY, "bonus", "bonus")
    assert recap.award(conn, TODAY, now) == []
    earn(conn, BEN, 1, MONDAY, "b")
    assert recap.award(conn, TODAY, now) == [ANN, BEN]
    assert recap.award(conn, TODAY, now) == []
    assert points.balance(conn, ANN) == 399 + 25


def test_team_target_shrinks_with_days_away(conn, now):
    away.add(conn, BEN, MONDAY, MONDAY + timedelta(6), MONDAY)
    assert recap.team_target(conn, MONDAY) == 200
    away.add(conn, None, MONDAY, MONDAY + timedelta(6), MONDAY)
    assert recap.team_target(conn, MONDAY) is None
    assert recap.award(conn, TODAY, now) == []


def test_backup_copies_keeps_newest_and_never_overwrites(tmp_path):
    path = tmp_path / "home.db"
    conn = db.connect(path)
    db.set_setting(conn, "k", "good")
    for i in range(20):
        backup.backup(path, TODAY + timedelta(i))
    files = sorted((tmp_path / "backups").iterdir())
    assert len(files) == 14 and files[0].name == f"homebase-{TODAY + timedelta(6)}.db"
    db.set_setting(conn, "k", "changed")
    copy = sqlite3.connect(backup.backup(path, TODAY + timedelta(19)))
    assert copy.execute("SELECT value FROM settings WHERE key='k'").fetchone()[0] == "good"
    copy.close()
    conn.close()


def test_backup_skips_memory_and_missing(tmp_path):
    assert backup.backup(Path(":memory:"), TODAY) is None
    assert backup.backup(tmp_path / "nope.db", TODAY) is None


def test_digest_pings_only_people_at_home(conn, monkeypatch):
    posts = []
    for module in (dashboard.chores, dashboard.meals, dashboard.bills, dashboard.events):
        monkeypatch.setattr(module, "summary", lambda conn, today: ["x" * 250] * 40)

    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)

        async def post(channel, text=None, **kwargs):
            posts.append((channel, kwargs))

        bot.post = post
        away.add(conn, BEN, bot.today(), bot.today(), bot.today())
        await dashboard.Dashboard(bot).digest(bot.today())

    asyncio.run(run())
    assert [(c, k["ping"]) for c, k in posts] == [("home", [ANN])] and len(posts[0][1]["embeds"][0]) <= 6000


def test_weekly_target_bonus_shows_as_points_but_not_toward_the_team_goal(conn):
    earn(conn, ANN, 10, MONDAY, "workout", "workout")
    earn(conn, ANN, 15, MONDAY, "target", "bonus")
    data = recap.week(conn, TODAY)
    assert (data["total"], data["toward"]) == (25, 10)
