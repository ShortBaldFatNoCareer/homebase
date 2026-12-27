import asyncio
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest

from homebase.bot import HomebaseBot
from homebase.config import Config

from .conftest import ANN, TZ


def make(conn):
    return HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)


def test_jobs_run_once_catch_up_skip_and_retry(conn):
    async def main():
        bot, ran, broken = make(conn), [], [True]

        async def digest(day):
            if broken[0]:
                raise RuntimeError
            ran.append(("digest", day.isoformat()))

        async def recap(day):
            ran.append(("recap", day.isoformat()))

        bot.add_job("digest", time(8), digest, grace=timedelta(hours=6))
        bot.add_job("recap", time(19), recap, grace=timedelta(hours=28, minutes=59), weekday=6)
        monday = datetime(2027, 1, 18, 9, 0, tzinfo=TZ)
        await bot.run_due_jobs(monday)
        assert ran == [("recap", "2027-01-17")]
        broken[0] = False
        await bot.run_due_jobs(monday + timedelta(minutes=1))
        await bot.run_due_jobs(monday + timedelta(minutes=2))
        assert ran[1:] == [("digest", "2027-01-18")]
        await bot.run_due_jobs(datetime(2027, 1, 19, 14, 1, tzinfo=TZ))  # past the window
        assert len(ran) == 2

    asyncio.run(main())


def test_jobs_survive_clock_changes(conn):
    async def main():
        bot, ran = make(conn), []

        async def job(day):
            ran.append(day.isoformat())

        bot.add_job("j", time(2, 30), job, grace=timedelta(hours=20))
        for start in (datetime(2027, 3, 14, 0, 0, tzinfo=TZ), datetime(2027, 11, 7, 0, 0, tzinfo=TZ)):
            ran.clear()
            for minute in range(0, 26 * 60, 10):
                await bot.run_due_jobs((start.astimezone(tz=None) + timedelta(minutes=minute)).astimezone(TZ))
            assert ran.count(start.date().isoformat()) == 1

    asyncio.run(main())


def test_gate(conn):
    async def main():
        bot, replies = make(conn), []

        async def send_message(**kwargs):
            replies.append(kwargs)

        def who(user, guild):
            return SimpleNamespace(guild_id=guild, user=SimpleNamespace(id=user), type=discord.InteractionType.component,
                                   response=SimpleNamespace(is_done=lambda: False, send_message=send_message))

        assert await bot.allowed(who(ANN, 1))
        assert not await bot.allowed(who(ANN, 2))
        assert not await bot.allowed(who(5, 1))
        assert len(replies) == 2 and all(r["ephemeral"] for r in replies)

    asyncio.run(main())


def test_wrong_server_id_explains_itself(conn, monkeypatch):
    async def main():
        bot = make(conn)

        async def refuse(**kwargs):
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), {"code": 50001, "message": "Missing Access"})

        monkeypatch.setattr(bot.tree, "sync", refuse)
        await bot._async_setup_hook()
        with pytest.raises(SystemExit, match="Check GUILD_ID"):
            await bot.setup_hook()

    asyncio.run(main())
