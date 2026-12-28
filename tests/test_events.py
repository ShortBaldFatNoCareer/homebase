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
    events.mark_reminded(conn, row, day)
    assert events.due_reminders(conn, now + timedelta(minutes=5)) == []


def test_a_moved_event_is_reminded_again_and_an_unchanged_time_is_not(conn, now):
    event_id = add(conn, at="7pm")

    def told(later=0):
        found = events.due_reminders(conn, now + timedelta(minutes=later))
        for row, day in found:
            events.mark_reminded(conn, row, day)
        return [row["time"] for row, _ in found]

    assert told() == ["19:00"]
    events.edit(conn, event_id, TODAY, title="Late dinner", location="Main St")
    assert told(1) == []
    events.edit(conn, event_id, TODAY, at="7:30pm")
    events.edit(conn, event_id, TODAY, at="7pm")
    assert told(2) == []
    events.edit(conn, event_id, TODAY, at="7:30pm")
    assert told(35) == ["19:30"] and told(36) == []
    conn.execute("UPDATE settings SET value='1' WHERE key LIKE 'event_reminder:%'")  # sent before an event could be moved
    assert told(37) == []


def test_edit_changes_only_what_it_is_given(conn):
    event_id = add(conn, "Gym", rule="weekly:wed", at="6pm", location="Hall", minutes=90, countdown=True)
    before = tuple(events.get(conn, event_id))
    for same in ({}, {"day": TODAY}, {"rule": "every week"}, {"rule": "wednesdays", "at": "18:00", "title": " Gym "}):
        assert events.edit(conn, event_id, TODAY, **same)[1] == [] and tuple(events.get(conn, event_id)) == before
    old, done = events.edit(conn, event_id, TODAY, title="Swim", day=TODAY + timedelta(days=1), at="", location="")
    assert old["title"] == "Gym"
    assert done == ["Now called Swim", "Wed Jan 13, 6:00 PM → Thu Jan 14, all day", "Where: no place set", "Repeats: every week"]
    row = events.get(conn, event_id)
    assert (row["rule"], row["time"], row["minutes"], row["countdown"]) == ("weekly:thu", None, 90, 1)
    assert events.edit(conn, event_id, TODAY, rule="once")[1] == ["Repeats: once"]
    assert events.get(conn, event_id)["date"] == "2027-01-14"


def test_a_refused_edit_changes_nothing(conn):
    event_id = add(conn)
    before = tuple(events.get(conn, event_id))
    for wrong in ({"title": " "}, {"at": "soon"}, {"day": TODAY - timedelta(days=1)}, {"rule": "sometimes", "title": "New"}):
        with pytest.raises(UserError):
            events.edit(conn, event_id, TODAY, **wrong)
        assert tuple(events.get(conn, event_id)) == before
    events.remove(conn, event_id)
    with pytest.raises(UserError, match="already removed"):
        events.edit(conn, event_id, TODAY, title="New")


@pytest.mark.parametrize("rule", ["once", "daily", "every:3", "every:14", "weekly:fri", "weekly:mon,thu", "monthly:15", "monthly:31",
                                  "yearly:03-14", "yearly:02-29"])
def test_a_repeat_in_words_reads_back_as_the_same_rule(conn, rule):
    event = events.get(conn, add(conn, rule=rule))
    for ahead in (0, 40, 400):  # the form shows the next occurrence, whenever it is opened
        day = events.next_day(event, TODAY + timedelta(days=ahead))
        assert day is None or recur.parse(recur.words(rule, day), day) == rule
    assert recur.words("every:1", TODAY) == "every day" and recur.words("yearly:02-29", date(2027, 2, 28)) == "yearly on 02-29"


@pytest.mark.parametrize("rule, fits, not_fits", [("weekly:mon,thu", date(2027, 1, 18), date(2027, 1, 20)),
                                                  ("monthly:31", date(2027, 3, 31), date(2027, 2, 27))])
def test_a_series_moves_only_to_a_day_it_can_fall_on(conn, rule, fits, not_fits):
    event_id = add(conn, rule=rule)
    today = date(2027, 2, 1) if rule == "monthly:31" else TODAY
    with pytest.raises(UserError, match="doesn't fit"):
        events.edit(conn, event_id, today, day=not_fits)
    events.edit(conn, event_id, today, day=fits)
    assert (events.get(conn, event_id)["rule"], events.get(conn, event_id)["date"]) == (rule, fits.isoformat())
    events.edit(conn, event_id, today, day=not_fits, rule="every week")
    assert events.get(conn, event_id)["date"] == not_fits.isoformat()


def test_a_trip_keeps_its_last_day_when_its_time_changes(conn):
    event_id = add(conn, "Trip")
    conn.execute("UPDATE events SET date='2027-01-11', days=5")
    _, done = events.edit(conn, event_id, TODAY, at="7pm")
    assert done == ["Mon Jan 11, all day until Fri Jan 15 → Mon Jan 11, 7:00 PM until Fri Jan 15"]
    events.edit(conn, event_id, TODAY, at="")
    row = events.get(conn, event_id)
    assert row["days"] == 5 and [d.day for d, _ in events.upcoming(conn, TODAY, 5)] == [13, 14, 15]
    events.edit(conn, event_id, TODAY, at="11:30pm")
    events.edit(conn, event_id, TODAY, at="")
    assert events.get(conn, event_id)["days"] == 5
    conn.execute("UPDATE events SET date='2027-01-18', days=1, minutes=6300")  # cut to one day in Google
    assert events.edit(conn, event_id, TODAY, at="9am")[1] == ["Mon Jan 18, all day → Mon Jan 18, 9:00 AM"]


def test_a_week_that_ends_as_the_next_one_starts_is_still_reminded_of(conn):
    add(conn, "On call", date(2027, 1, 18), at="9am", rule="weekly:mon", minutes=1440)
    conn.execute("UPDATE events SET minutes=7*1440")
    (row, day), = events.due_reminders(conn, datetime(2027, 1, 25, 8, 30, tzinfo=TZ))
    assert row["time"] == "09:00" and day == date(2027, 1, 25)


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
    theirs = rrulestr(recur.to_rrule(rule), dtstart=begin).between(begin, datetime.combine(until, datetime.min.time()), inc=True)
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
