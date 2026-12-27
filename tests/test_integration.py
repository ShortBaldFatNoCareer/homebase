"""Everything together: all cogs on one tree, one simulated week, and weight staying private."""
import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path

from discord import app_commands

from homebase.bot import COGS, HomebaseBot
from homebase.cogs import dashboard
from homebase.config import Config
from homebase.core import chores, db, events, fitness, meals, points, projects, recap, store, undo

from .conftest import ANN, BEN, TZ

MONDAY = date(2027, 1, 11)
SUNDAY = MONDAY + timedelta(6)


def at(day, hour=12):
    return datetime(day.year, day.month, day.day, hour, tzinfo=TZ)


def make_bot(conn, path=Path(":memory:")):
    bot = HomebaseBot(Config("x", 1, TZ, path), conn=conn)
    bot.wait_until_ready = lambda: asyncio.Event().wait()  # never logs in, so background loops just wait
    return bot


def check_limits(node: dict):
    assert 1 <= len(node["name"]) <= 32, node["name"]
    assert 1 <= len(node.get("description", "")) <= 100, node["name"]
    assert len(node.get("options", [])) <= 25, node["name"]
    for option in node.get("options", []):
        check_limits(option)


def test_every_command_fits_discord_limits(conn):
    async def run():
        bot = make_bot(conn)
        await bot.load_cogs()
        commands = bot.tree.get_commands()
        assert len(bot.cogs) == len(COGS) and len(commands) <= 100
        for command in commands:
            if isinstance(command, app_commands.Group):
                assert len(command.commands) <= 25, command.name
            check_limits(command.to_dict(bot.tree))
        assert {"setup", "join", "me", "undo", "away", "recap"} <= {c.name for c in commands}

    asyncio.run(run())


def do_chore(conn, name, user_id, day):
    item = next(c for c in chores.due(conn, day) if c["name"] == name)
    chores.complete(conn, item["id"], item["rev"], user_id, at(day))
    return item


def simulate_week(conn):
    chores.add(conn, "Dishes", 30, "daily", MONDAY)
    chores.add(conn, "Vacuum", 30, "daily", MONDAY)
    show = store.add_reward(conn, "Pick the show", 60)
    dessert = store.add_reward(conn, "Dessert run", 100)
    for offset in range(7):
        day = MONDAY + timedelta(offset)
        chores.reconcile(conn, day)
        do_chore(conn, "Dishes", ANN, day)
        done = do_chore(conn, "Vacuum", BEN, day)
        if offset == 2:  # undo and redo must not pay twice
            assert undo.undo_last(conn, BEN, at(day, 13))
            assert points.balance(conn, BEN) == 30 * 2 + 20
            redo = do_chore(conn, "Vacuum", BEN, day)
            assert redo["id"] == done["id"] and redo["rev"] == done["rev"] + 1
        if offset < 3:
            fitness.log(conn, ANN, "Run", 30, "", at(day, 7))
        if offset == 1:
            meal = meals.plan(conn, day, "dinner", "Tacos")
            meals.cook(conn, meal, BEN, at(day, 18))
        if offset == 3:
            bought = store.buy(conn, show, ANN, at(day, 20))
            store.fulfil(conn, bought["id"], BEN, at(day, 21))
            refunded = store.buy(conn, dessert, BEN, at(day, 20))
            store.cancel(conn, refunded["id"], BEN, at(day, 21))
        if offset == 4:
            project = projects.create(conn, "Garden", "", at(day))
            task = projects.add_task(conn, project, "Dig", 10)
            projects.complete_task(conn, task, 0, BEN, at(day))


def test_full_week_ledger_totals(conn):
    simulate_week(conn)
    # Ann: 7 chores, 3 workouts, weekly target; spent 60. Ben: 7 chores, dinner, one task; refunded purchase.
    assert (points.xp(conn, ANN), points.balance(conn, ANN)) == (210 + 30 + 15, 255 - 60)
    assert (points.xp(conn, BEN), points.balance(conn, BEN)) == (240, 240)
    data = recap.week(conn, SUNDAY)
    assert (data["total"], data["toward"], data["met"]) == (495, 480, True)
    assert (data["chores"], data["workouts"], data["meals"]) == (14, 3, 1)
    assert recap.award(conn, SUNDAY, at(SUNDAY, 19)) == [ANN, BEN]
    assert recap.award(conn, SUNDAY, at(SUNDAY, 20)) == []
    assert (points.balance(conn, ANN), points.balance(conn, BEN)) == (220, 265)
    assert recap.week(conn, SUNDAY)["total"] == 495


def test_weight_never_appears_in_shared_output(conn):
    simulate_week(conn)
    for offset in range(7):
        fitness.log_weight(conn, ANN, 187.3, MONDAY + timedelta(offset))
    events.add(conn, "Dentist", SUNDAY, SUNDAY, at="15:00")

    async def run():
        bot = make_bot(conn)
        bot.now = lambda: at(SUNDAY, 19)
        cog = dashboard.Dashboard(bot)
        embeds = [dashboard.digest_embed(conn, SUNDAY)]
        for final in (True, False):
            embed, files = await cog.recap_message(SUNDAY, final)
            assert len(files) == 1
            embeds.append(embed)
        assert all(len(e) <= 6000 for e in embeds)
        return [*(e.to_dict() for e in embeds), dashboard.dashboard_view(bot, SUNDAY).to_components()]

    for shared in asyncio.run(run()):
        text = str(shared).lower()
        assert "dentist" in text or "week in review" in text or "this week" in text
        assert "187" not in text and "weight" not in text


def test_every_scheduled_job_runs_on_a_real_week(tmp_path, postcards):
    path = tmp_path / "home.db"
    conn = db.connect(path)
    for user_id, name in ((ANN, "Ann"), (BEN, "Ben")):
        conn.execute("INSERT INTO members(user_id,name,joined_at) VALUES(?,?,'2027-01-01')", (user_id, name))
    simulate_week(conn)
    posts = []

    async def run():
        bot = make_bot(conn, path)
        clock = [at(SUNDAY, 19)]
        bot.now = lambda: clock[0]

        async def post(channel, text=None, **kwargs):
            posts.append((channel, text, kwargs))

        bot.post = post
        await bot.load_cogs()
        for hour in (3, 4, 8, 9, 19):
            clock[0] = at(SUNDAY, hour)
            await bot.run_due_jobs(clock[0])
        await asyncio.sleep(0)

    asyncio.run(run())
    states = {(r["job"], r["state"]) for r in conn.execute("SELECT job, state FROM job_runs")}
    assert not [s for s in states if s[1] == "failed"]
    assert {"day_rollover", "backup", "digest", "recap"} <= {job for job, state in states if state == "sent"}
    titles = [e.title for _, _, k in posts for e in k.get("embeds", [k.get("embed")]) if e]
    assert any("Good morning" in t for t in titles) and any("Week in review" in t for t in titles)
    assert titles.count("🌙 Wilson's dream") == 1
    assert list((tmp_path / "backups").glob("homebase-*.db"))
    conn.close()
