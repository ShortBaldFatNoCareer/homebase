import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest
from dateutil.rrule import rrulestr

from homebase.bot import HomebaseBot
from homebase.config import Config
from homebase.core import events, recur
from homebase.core.errors import UserError

from .conftest import ANN, TZ

TODAY = date(2027, 1, 13)


def add(conn, title="Dinner", day=TODAY, **kwargs):
    return events.add(conn, title, day, TODAY, **kwargs)


def test_parse_time():
    assert [events.parse_time(t) for t in ("7pm", "7:30 PM", "19:00", "12am", "12 p.m.")] == [
        "19:00", "19:30", "19:00", "00:00", "12:00"]
    for bad in ("7", "25:00", "13pm", "7:75pm", "soon"):
        with pytest.raises(UserError):
            events.parse_time(bad)


def test_add_validates_and_snaps_series_to_rule(conn):
    for kwargs in ({"title": " "}, {"day": TODAY - timedelta(days=1)}, {"minutes": 0}, {"at": "nope"}):
        with pytest.raises(UserError):
            add(conn, **kwargs)
    event_id = add(conn, rule="weekly:fri")
    assert events.get(conn, event_id)["date"] == "2027-01-15"


def test_recurrence_summary_and_remove(conn):
    add(conn, "Trash", rule="daily")
    dinner = add(conn, at="7pm", location="Home")
    assert events.summary(conn, TODAY) == ["📅 All day Trash", "📅 7:00 PM Dinner · Home", "📅 Tomorrow: All day Trash"]
    assert [d.day for d, r in events.upcoming(conn, TODAY, 3)] == [13, 13, 14, 15]
    events.remove(conn, dinner)
    with pytest.raises(UserError):
        events.remove(conn, dinner)
    assert len(events.upcoming(conn, TODAY, 1)) == 1


def test_next_occurrence_skips_started(conn, now):
    event = events.get(conn, add(conn, at="17:00", rule="weekly:wed"))
    assert events.next_occurrence(event, now) == TODAY + timedelta(days=7)
    once = events.get(conn, add(conn, at="17:00"))
    assert events.next_occurrence(once, now) is None


def test_reminder_an_hour_before_once(conn, now):
    event_id = add(conn, at="7pm")
    assert events.due_reminders(conn, now - timedelta(minutes=1)) == []
    ((row, day),) = events.due_reminders(conn, now)
    assert (row["id"], day) == (event_id, TODAY)
    events.mark_reminded(conn, event_id, day)
    assert events.due_reminders(conn, now + timedelta(minutes=5)) == []


def test_reminder_across_midnight(conn):
    add(conn, day=TODAY + timedelta(days=1), at="0:30")
    assert len(events.due_reminders(conn, datetime(2027, 1, 13, 23, 45, tzinfo=TZ))) == 1


def test_ics_escapes_folds_and_repeats(conn, now):
    add(conn, "Tea, cake; and \\ more\nlines " + "é" * 60, at="7pm", rule="weekly:wed", location="A, B")
    add(conn, "Party")
    text = events.to_ics(conn, now)
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    assert "\n" not in text.replace("\r\n", "")
    flat = text.replace("\r\n ", "")
    assert "SUMMARY:Tea\\, cake\\; and \\\\ more\\nlines " + "é" * 60 in flat
    assert "DTSTART;TZID=America/New_York:20270113T190000" in flat
    assert "RRULE:FREQ=WEEKLY;BYDAY=WE" in flat and "DTSTART;VALUE=DATE:20270113" in flat
    assert "BEGIN:VTIMEZONE" in flat and "DTSTART:20270314T020000" in flat and "TZOFFSETTO:-0400" in flat


@pytest.mark.parametrize("rule,start", [("monthly:31", date(2027, 1, 31)), ("monthly:29", date(2027, 1, 29)),
                                        ("yearly:02-29", date(2027, 2, 28)), ("every:14", date(2027, 1, 1)),
                                        ("weekly:mon,thu", date(2027, 1, 4))])
def test_ics_rrule_matches_our_expansion(rule, start):
    until = start + timedelta(days=800)
    ours = [start + timedelta(days=i) for i in range(801) if recur.occurs_on(rule, start, start + timedelta(days=i))]
    begin = datetime.combine(start, datetime.min.time())
    theirs = rrulestr(events._rrule(rule), dtstart=begin).between(begin, datetime.combine(until, datetime.min.time()), inc=True)
    assert [d.date() for d in theirs] == ours


class FakeGuild:
    def __init__(self):
        self.created, self.deleted, self.fail = [], [], None

    async def create_scheduled_event(self, **kwargs):
        if self.fail:
            raise self.fail
        self.created.append(kwargs)
        return SimpleNamespace(id=len(self.created))

    async def fetch_scheduled_event(self, event_id):
        async def delete():
            self.deleted.append(event_id)
        if self.fail:
            raise self.fail
        return SimpleNamespace(delete=delete)


def test_cog_loads_and_mirrors_without_ever_breaking_events(conn, now):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.events")
        cog = bot.get_cog("Events")
        cog.ticker.cancel()
        guild = FakeGuild()
        bot.get_guild = lambda _: guild
        bot.now = lambda: now
        assert bot.tree.get_command("event").get_command("export")

        event_id = add(conn, at="7pm", user_id=ANN)
        await cog.mirror(event_id)
        await cog.mirror(event_id)
        (made,) = guild.created
        assert made["location"] == "Home" and made["privacy_level"] is discord.PrivacyLevel.guild_only
        assert made["end_time"] - made["start_time"] == timedelta(hours=1) and made["start_time"].tzinfo
        await cog.unmirror(event_id)
        assert guild.deleted == [1]

        guild.fail = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
        await cog.unmirror(event_id)
        guild.fail = RuntimeError("no permission")
        other = add(conn, at="8pm")
        await cog.mirror(other)
        assert events.get(conn, other)["discord_event_id"] is None and events.get(conn, other)["active"]
        await bot.unload_extension("homebase.cogs.events")

    asyncio.run(run())
