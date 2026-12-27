import asyncio
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest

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
    assert text.index("Together") < text.index("Ann") and "winner" not in text.lower()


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


@pytest.fixture
def quiet_modules(monkeypatch):
    """Stand-ins for the other features, so these tests only cover the dashboard."""
    state = SimpleNamespace(due=[], goal=None)
    monkeypatch.setattr(dashboard.chores, "reconcile", lambda conn, today: None)
    monkeypatch.setattr(dashboard.bills, "reconcile", lambda conn, today: None)
    monkeypatch.setattr(dashboard.chores, "due", lambda conn, today: state.due)
    for module in (dashboard.chores, dashboard.meals, dashboard.bills, dashboard.events, dashboard.projects,
                   dashboard.fitness):
        monkeypatch.setattr(module, "summary", lambda conn, today: ["x" * 250] * 40)
    monkeypatch.setattr(dashboard.groceries, "open_count", lambda conn: 3)
    monkeypatch.setattr(dashboard.store, "active_goal", lambda conn: state.goal)
    return state


def chore(i):
    return {"id": i, "rev": 0, "name": "Scrub " * 30, "points": 5, "due": TODAY, "assignee": None, "overdue": False}


def custom_ids(view):
    return [item.custom_id for item in view.children]


def test_full_dashboard_stays_inside_discord_limits(conn, quiet_modules):
    quiet_modules.due = [chore(i) for i in range(30)]
    quiet_modules.goal = {"id": 1, "name": "Trip " * 80, "target": 2000, "total": 500}

    async def run():
        return dashboard.dashboard_embed(conn, TODAY), dashboard.dashboard_view(conn, TODAY)

    embed, view = asyncio.run(run())
    assert len(embed) <= 6000 and all(len(f.value) <= 1024 and len(f.name) <= 256 for f in embed.fields)
    rows = view.to_components()
    assert len(view.children) == 22 and len(rows) == 5 and len(rows[3]["components"]) == 5


def test_household_away_hides_chores(conn, quiet_modules):
    quiet_modules.due = [chore(1)]
    away.add(conn, None, TODAY, TODAY, TODAY)

    async def run():
        return dashboard.dashboard_embed(conn, TODAY), dashboard.dashboard_view(conn, TODAY)

    embed, view = asyncio.run(run())
    assert not any("Chores" in f.name for f in embed.fields) and len(view.children) == 7
    assert not any("chore:done" in i for i in custom_ids(view))


class FakeMessage:
    def __init__(self, channel, id_):
        self.channel, self.id = channel, id_

    async def edit(self, **kwargs):
        if self.id not in self.channel.messages:
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "gone")
        self.channel.edits += 1

    async def pin(self):
        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "no")


class FakeChannel:
    def __init__(self):
        self.messages, self.edits, self.sent = set(), 0, 0

    def get_partial_message(self, id_):
        return FakeMessage(self, id_)

    async def send(self, **kwargs):
        self.sent += 1
        self.messages.add(self.sent)
        return FakeMessage(self, self.sent)


def test_refresh_edits_one_message_and_reposts_when_deleted(conn, quiet_modules):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        channel = FakeChannel()
        bot.home_channel = lambda name: channel
        cog = dashboard.Dashboard(bot)
        await asyncio.gather(cog.refresh(), cog.refresh())
        assert (channel.sent, channel.edits, db.get_setting(conn, "dashboard:message")) == (1, 1, "1")
        channel.messages.clear()
        await cog.refresh()
        assert (channel.sent, db.get_setting(conn, "dashboard:message")) == (2, "2")

    asyncio.run(run())


def test_digest_pings_only_people_at_home(conn, quiet_modules):
    posts = []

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
