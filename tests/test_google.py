"""The calendar and a shared Google calendar, kept the same. Everything goes over HTTP to tests/fake_google.py."""
import asyncio
import itertools
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from homebase.bot import HomebaseBot
from homebase.cogs.google import IN_STEP, NO_ANSWER, PATIENCE
from homebase.config import Config
from homebase.core import agenda, db, events, google, recur
from homebase.core.errors import UserError

from .conftest import TZ
from .fake_google import CALENDAR, KEY, FakeGoogle, all_day, timed

TODAY = date(2027, 1, 13)


@pytest.fixture
def sync(conn, now):
    """sync(scenario): a bot with the calendar cogs, connected to a fake Google. `told` collects what it says in the chat."""

    def go(scenario):
        async def main():
            fake = FakeGoogle()
            client = await fake.start()
            bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:"), KEY, CALENDAR), conn=conn)
            bot.wait_until_ready = lambda: asyncio.Event().wait()
            bot.now, bot.refresh_dashboard = lambda: now, lambda: None
            told = []

            async def post(channel, text, **kwargs):
                assert channel == "home" and not kwargs.get("ping")
                told.append(text)

            bot.post = post
            for name in ("events", "calendar", "google"):
                await bot.load_extension(f"homebase.cogs.{name}")
            cog = bot.get_cog("Google")
            await cog.client.close()
            cog.client = client
            try:
                await scenario(fake, cog, told)
            finally:
                for name in list(bot.cogs):
                    await bot.remove_cog(name)
                await fake.server.close()

        asyncio.run(main())

    return go


def add(conn, title="Dentist", day=TODAY, **kwargs):
    return events.add(conn, title, day, TODAY, **kwargs)


def ours(conn):
    """title -> the row, for what is on Wilson's calendar."""
    return {row["title"]: row for row in events.active(conn)}


def listed(conn, days=60):
    return [f"{day:%b} {day.day} {line}" for day, line in agenda.ahead(conn, TODAY, TODAY, TODAY + timedelta(days=days))]


async def settle(fake, cog):
    """Sync, then check that nothing is left to do: another round only reads."""
    for _ in range(3):
        await cog.sync()
    fake.calls.clear()
    await cog.sync()
    assert set(fake.calls) == {"GET"} and not google.pending(cog.bot.conn, TODAY), fake.calls


def test_the_first_meeting_joins_both_calendars_without_a_word(conn, sync):
    async def scenario(fake, cog, told):
        add(conn, "Dentist", at="9am", location="Main St", minutes=30)
        add(conn, "Yoga", rule="weekly:mon,thu", at="6pm")
        add(conn, "Dinner", at="7pm", location="Luigi's")
        conn.execute("INSERT INTO events(title,date) VALUES('Long ago','2020-01-01')")
        fake.add("dinner", timed("2027-01-13", "19:00", 120))
        fake.add("Concert", timed("2027-01-20", "20:00", 150), location="Hall")
        fake.add("Last year", timed("2026-01-20", "20:00"))
        await settle(fake, cog)
        assert sorted(ours(conn)) == ["Concert", "Dentist", "Dinner", "Long ago", "Yoga"]
        assert sorted(fake.shows()) == ["Concert", "Dentist", "Last year", "Yoga", "dinner"]
        assert (ours(conn)["Concert"]["minutes"], ours(conn)["Dinner"]["location"], ours(conn)["Dinner"]["minutes"]) == (150, "Luigi's", 120)
        yoga = fake.shows()["Yoga"]
        assert yoga["recurrence"] == ["RRULE:FREQ=WEEKLY;BYDAY=MO,TH"]
        assert yoga["start"] == {"dateTime": "2027-01-14T18:00:00-05:00", "timeZone": "America/New_York"}
        assert not told and db.get_setting(conn, "google:note") == IN_STEP

    sync(scenario)


def test_what_we_change_reaches_google(conn, sync):
    async def scenario(fake, cog, told):
        event_id = add(conn, at="9am", location="Main St")
        await settle(fake, cog)
        google_id = fake.shows()["Dentist"]["id"]
        fake.change(google_id, description="bring the card", reminders={"useDefault": True})
        for change, start in (({"title": "Vet"}, "2027-01-13T09:00:00-05:00"),
                              ({"day": TODAY + timedelta(days=1), "at": "10am"}, "2027-01-14T10:00:00-05:00"),
                              ({"at": ""}, "2027-01-14"),
                              ({"rule": "every week"}, "2027-01-14"),
                              ({"at": "8pm"}, "2027-01-14T20:00:00-05:00"),
                              ({"rule": "once", "location": ""}, "2027-01-14T20:00:00-05:00")):
            events.edit(conn, event_id, TODAY, **change)
            await cog.after_change()
            theirs = fake.events[google_id]
            assert start in theirs["start"].values() and theirs["description"] == "bring the card"
            await settle(fake, cog)
        assert theirs["summary"] == "Vet" and not theirs["location"] and not theirs.get("recurrence")
        events.remove(conn, event_id)
        await cog.after_change()
        assert not fake.shows()
        await settle(fake, cog)
        assert not told and not conn.execute("SELECT * FROM google_events").fetchall()

    sync(scenario)


def test_what_changes_in_google_reaches_us_and_is_told_once(conn, sync):
    async def scenario(fake, cog, told):
        await settle(fake, cog)
        dentist = fake.add("Dentist *new*", timed("2027-01-14", "09:00"), location="Main St")
        await cog.sync()
        fake.add("Movie", timed("2027-01-15", "19:00"))
        await cog.sync()
        assert not told  # still busy over there
        await cog.sync()
        assert told == ["**From Google Calendar**\n📅 Thu Jan 14, 9:00 AM: Dentist \\*new\\*\n📅 Fri Jan 15, 7:00 PM: Movie"]
        fake.change(dentist, summary="Vet", **timed("2027-01-14", "10:30"))
        await settle(fake, cog)
        assert told[1:] == ["**From Google Calendar**\n✏️ Dentist \\*new\\*: Now called Vet, Thu Jan 14, 9:00 AM → Thu Jan 14, 10:30 AM"]
        fake.remove(dentist)
        await settle(fake, cog)
        assert told[2:] == ["**From Google Calendar**\n🗑️ Removed Vet"] and list(ours(conn)) == ["Movie"]
        fake.events[dentist]["status"] = "confirmed"  # taken back out of Google's bin
        await settle(fake, cog)
        assert sorted(ours(conn)) == ["Movie", "Vet"]

    sync(scenario)


def test_a_change_on_each_side_keeps_both_and_on_the_same_thing_googles(conn, sync):
    async def scenario(fake, cog, told):
        event_id = add(conn, at="9am")
        await settle(fake, cog)
        google_id = fake.shows()["Dentist"]["id"]
        events.edit(conn, event_id, TODAY, location="Main St", at="11am")
        fake.change(google_id, summary="Dentist (Ann)", **timed("2027-01-13", "10:00"))
        await settle(fake, cog)
        row, theirs = events.get(conn, event_id), fake.events[google_id]
        assert (row["title"], row["time"], row["location"]) == ("Dentist (Ann)", "10:00", "Main St")
        assert (theirs["summary"], theirs["location"], theirs["start"]["dateTime"][11:16]) == ("Dentist (Ann)", "Main St", "10:00")

        events.edit(conn, event_id, TODAY, title="Too late")  # removed there meanwhile
        fake.remove(google_id)
        await settle(fake, cog)
        assert not ours(conn) and not fake.shows()

    sync(scenario)


def test_a_change_during_a_round_is_not_lost(conn, sync):
    async def scenario(fake, cog, told):
        event_id = add(conn, at="9am")
        send = cog._send

        async def meanwhile(push):
            answer = await send(push)
            events.edit(conn, event_id, TODAY, title=f"After {push.kind}")
            return answer

        cog._send = meanwhile
        await cog.sync()
        await cog.sync()
        cog._send = send
        await settle(fake, cog)
        assert list(fake.shows()) == ["After patch"] == list(ours(conn))

        fake.fail["PATCH"] = [(412, "conditionNotMet")]
        events.edit(conn, event_id, TODAY, title="Third time")
        await settle(fake, cog)
        assert list(fake.shows()) == ["Third time"]

        async def removed(push):
            answer = await send(push)
            if push.kind == "insert":
                events.remove(conn, push.event_id)
            return answer

        cog._send = removed
        add(conn, "Gone at once")
        await settle(fake, cog)
        assert list(fake.shows()) == ["Third time"] == list(ours(conn))

    sync(scenario)


def test_a_lost_answer_or_an_old_list_changes_nothing(conn, sync):
    async def scenario(fake, cog, told):
        fake.lose_answer = True
        event_id = add(conn, at="9am")
        await cog.sync()
        assert len(fake.shows()) == 1 and google.pending(conn, TODAY) is False
        fake.stale = []  # the list doesn't have it yet, so it's sent again under the same id
        await cog.sync()
        assert len(fake.events) == 1
        await cog.sync()  # now it is known to be there, only not in the list
        assert list(ours(conn)) == ["Dentist"]
        fake.stale = None
        await settle(fake, cog)

        fake.stale = fake.visible()
        events.edit(conn, event_id, TODAY, title="Vet")
        await cog.sync()
        await cog.sync()  # the list still says Dentist
        assert list(ours(conn)) == ["Vet"] == list(fake.shows())
        events.remove(conn, event_id)
        await cog.sync()
        await cog.sync()
        assert not ours(conn) and not fake.shows()
        fake.stale = None
        await settle(fake, cog)
        assert not told

    sync(scenario)


def test_an_empty_or_unreachable_google_never_empties_our_calendar(conn, sync):
    async def scenario(fake, cog, told):
        for number in range(5):
            add(conn, f"Plan {number}", at="9am")
        await settle(fake, cog)
        note = lambda: db.get_setting(conn, "google:note")  # noqa: E731
        for status, reason, said in ((404, "notFound", "can't find the Google calendar"), (403, "accessNotConfigured", "API is still off"),
                                     (403, "requiredAccessLevel", "wilson@example"), (403, "rateLimitExceeded", None), (500, "x", None)):
            fake.fail["GET"] = (status, reason)
            db.set_setting(conn, "google:note", IN_STEP)
            await cog.sync()
            assert (said in note()) if said else note() == IN_STEP
            assert len(ours(conn)) == 5
        for _ in range(PATIENCE):
            await cog.sync()
        assert note() == NO_ANSWER
        events.edit(conn, 1, TODAY, title="Changed while away")
        fake.fail.clear()
        await settle(fake, cog)
        assert note() == IN_STEP and "Changed while away" in fake.shows()

        cog.client._token, fake.fail["TOKEN"] = "", 400
        await cog.sync()
        assert "doesn't accept my key" in note() and len(ours(conn)) == 5
        fake.fail.clear()

        fake.fail["PATCH"] = [(400, "invalid")]  # one that Google won't have doesn't hold up the others
        for event_id in (2, 3):
            events.edit(conn, event_id, TODAY, title=f"New {event_id}")
        await cog.sync()
        assert len([title for title in fake.shows() if title.startswith("New")]) == 1

    sync(scenario)


def test_another_google_calendar_starts_over_instead_of_removing_everything(conn, sync):
    async def scenario(fake, cog, told):
        add(conn, at="9am")
        await settle(fake, cog)
        db.set_setting(conn, "google:calendar", "the one before")
        fake.events.clear()
        await settle(fake, cog)
        assert list(ours(conn)) == ["Dentist"] == list(fake.shows())

    sync(scenario)


def test_things_google_can_do_that_we_could_not(conn, sync):
    async def scenario(fake, cog, told):
        fake.add("Japan", all_day("2027-01-11", "2027-01-16"))
        fake.add("Camping", timed("2027-01-22", "17:00", 51 * 60))
        fake.add("Party", timed("2027-01-23", "21:00", 300))
        fake.add("Book club", timed("2027-01-01", "18:00"), recurrence=["RRULE:FREQ=MONTHLY;BYDAY=1FR"])
        fake.add("Class", timed("2027-01-05", "18:00"), recurrence=["RRULE:FREQ=WEEKLY;WKST=SU;UNTIL=20270127T045959Z;BYDAY=TU"])
        fake.add("Trash", all_day("2027-01-04", "2027-01-05"), recurrence=["EXDATE;VALUE=DATE:20270118", "RRULE:FREQ=WEEKLY;INTERVAL=2"])
        fake.add("Secret", timed("2027-01-14", "18:00"), visibility="private")
        fake.add("Odd", timed("2027-01-14", "18:00"), recurrence=["RDATE:20270120T230000Z"])
        yoga = fake.add("Yoga", timed("2027-01-06", "18:00"), recurrence=["RRULE:FREQ=WEEKLY;BYDAY=WE"])
        fake.one_day(yoga, timed("2027-01-13", "18:00")["start"], status="cancelled")
        moved = fake.one_day(yoga, timed("2027-01-20", "18:00")["start"], **timed("2027-01-21", "19:00"))
        await settle(fake, cog)
        assert listed(conn, 14) == [
            "Jan 13 Japan until Fri Jan 15",
            "Jan 19 6:00 PM Class · every week on Tue until Jan 26, 2027",
            "Jan 21 7:00 PM Yoga",
            "Jan 22 5:00 PM Camping until Sun Jan 24",
            "Jan 23 9:00 PM Party",
            "Jan 27 6:00 PM Yoga · every week"]
        rows = ours(conn)
        assert rows["Trash"]["rule"] == "every:14" and events.next_day(rows["Trash"], TODAY) == date(2027, 2, 1)
        assert events.next_day(rows["Book club"], TODAY) == date(2027, 2, 5) and recur.describe(rows["Book club"]["rule"]) == "every month on first Fri"
        assert events.next_day(rows["Class"], date(2027, 1, 27)) is None
        assert "Camping" in [t for _, t in agenda.by_day(conn, TODAY, date(2027, 1, 31))[date(2027, 1, 24)]]
        assert events.due_reminders(conn, datetime(2027, 1, 23, 16, 30, tzinfo=TZ)) == []  # the second day of the trip

        # our own changes to one of these leave the rest of it alone
        events.edit(conn, rows["Book club"]["id"], TODAY, title="Book night", at="7pm")
        one = next(row for row in events.active(conn) if row["title"] == "Yoga" and row["rule"] == "once")
        events.edit(conn, one["id"], TODAY, location="Park")
        with pytest.raises(UserError, match="can't repeat"):
            events.edit(conn, one["id"], TODAY, rule="every week")
        with pytest.raises(UserError, match="Google Calendar"):
            events.edit(conn, rows["Class"]["id"], TODAY, day=date(2027, 1, 20))
        await settle(fake, cog)
        book = fake.shows()["Book night"]
        assert book["recurrence"] == ["RRULE:FREQ=MONTHLY;BYDAY=1FR"] and book["start"]["dateTime"] == "2027-01-01T19:00:00-05:00"
        assert fake.events[moved]["location"] == "Park"

        # moving the whole series in Google forgets the changed days there, so here too
        fake.change(yoga, **timed("2027-01-06", "20:00"))
        await settle(fake, cog)
        assert [line for line in listed(conn, 14) if "Yoga" in line] == ["Jan 13 8:00 PM Yoga · every week"]
        assert len([row for row in events.active(conn) if row["title"] == "Yoga"]) == 1

        fake.change(book["id"], visibility="private")
        await settle(fake, cog)
        assert "Book night" not in ours(conn) and "Book night" in fake.shows()

    sync(scenario)


def test_a_long_address_from_google_stays_whole_there(conn, sync):
    async def scenario(fake, cog, told):
        place = "x" * 99 + " and more"
        google_id = fake.add("Class", timed("2027-01-14", "18:00"), location=place)
        await settle(fake, cog)
        row = ours(conn)["Class"]
        assert events.edit(conn, row["id"], TODAY, location=row["location"].strip())[1] == []
        events.edit(conn, row["id"], TODAY, title="Dance class")
        await settle(fake, cog)
        assert fake.events[google_id]["location"] == place

    sync(scenario)


def test_a_moved_series_of_ours_forgets_its_left_out_days(conn, sync):
    async def scenario(fake, cog, told):
        event_id = add(conn, "Yoga", rule="weekly:wed", at="6pm")
        await settle(fake, cog)
        yoga = fake.shows()["Yoga"]["id"]
        fake.one_day(yoga, timed("2027-01-20", "18:00")["start"], status="cancelled")
        await settle(fake, cog)
        assert events.get(conn, event_id)["skips"] == "2027-01-20"
        assert events.next_day(events.get(conn, event_id), date(2027, 1, 14)) == date(2027, 1, 27)
        assert "EXDATE;TZID=America/New_York:20270120T180000" in events.to_ics(conn, cog.bot.now())
        events.edit(conn, event_id, TODAY, day=TODAY + timedelta(days=1))
        await settle(fake, cog)
        assert events.get(conn, event_id)["skips"] == "" and fake.events[yoga]["recurrence"] == ["RRULE:FREQ=WEEKLY;BYDAY=TH"]
        events.remove(conn, event_id)
        await settle(fake, cog)
        assert not fake.shows() and not ours(conn)

    sync(scenario)


@pytest.mark.parametrize("rule", ["daily", "every:3", "every:14", "weekly:fri", "weekly:mon,thu", "monthly:15", "monthly:31", "monthly:29",
                                  "yearly:03-14", "yearly:02-29"])
def test_our_rules_survive_the_trip_to_google(rule):
    start = recur.on_or_after(rule, TODAY)
    assert recur.from_rrule(recur.to_rrule(rule), start) == rule


@pytest.mark.parametrize("text, start, rule", [
    ("FREQ=WEEKLY", TODAY, "weekly:wed"), ("FREQ=WEEKLY;WKST=SU;INTERVAL=2;BYDAY=WE", TODAY, "every:14"),
    ("FREQ=MONTHLY", TODAY, "monthly:13"), ("FREQ=YEARLY", TODAY, "yearly:01-13"),
    ("FREQ=MONTHLY", date(2027, 1, 31), "rrule:FREQ=MONTHLY"),  # Google leaves out February, and our monthly:31 doesn't
    ("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE", TODAY, "rrule:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE"),
    ("FREQ=YEARLY;BYMONTHDAY=5", date(2027, 1, 5), "rrule:FREQ=YEARLY;BYMONTHDAY=5"), ("FREQ=YEARLY;BYMONTH=1,7", TODAY, "rrule:FREQ=YEARLY;BYMONTH=1,7"), ("FREQ=DAILY;COUNT=3", TODAY, "rrule:FREQ=DAILY;COUNT=3")])
def test_googles_rules_become_ours_only_when_they_mean_the_same(text, start, rule):
    assert recur.from_rrule(text, start) == rule
    assert len(recur.describe(rule)) <= 60  # Discord's limit for the box in the form


@pytest.mark.parametrize("text", ["FREQ=HOURLY", "FREQ=DAILY;BYHOUR=9", "FREQ=WEEKLY;BYDAY=XX", "nonsense", "FREQ=DAILY;INTERVAL=0"])
def test_a_rule_we_cannot_follow_is_refused(text):
    with pytest.raises(ValueError):
        recur.from_rrule(text, TODAY)


def test_a_wrong_secret_never_stops_the_bot(conn):
    async def load(key, calendar):
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:"), key, calendar), conn=conn)
        bot.refresh_dashboard = lambda: None
        await bot.load_extension("homebase.cogs.google")
        assert not bot.refreshers
        await bot.remove_cog("Google")
        return db.get_setting(conn, "google:note")

    assert not asyncio.run(load("", ""))
    assert "one is missing" in asyncio.run(load("", CALENDAR))
    assert "can't read the key" in asyncio.run(load("oops", CALENDAR))
    assert asyncio.run(load("", "")) == ""  # disconnected again


def test_our_own_words_coming_back_never_beat_a_newer_edit(conn, sync):
    async def scenario(fake, cog, told):
        event_id = add(conn, at="9am")
        await settle(fake, cog)
        events.edit(conn, event_id, TODAY, title="Vet")
        fake.lose_answer = True
        await cog.sync()
        events.edit(conn, event_id, TODAY, title="Vet for Wilson")
        await settle(fake, cog)
        assert list(ours(conn)) == ["Vet for Wilson"] == list(fake.shows())

        fake.lose_answer = True
        add(conn, "Movie", at="8pm")
        await cog.sync()
        fake.change(fake.shows()["Movie"]["id"], summary="Movie night")
        await settle(fake, cog)
        assert sorted(ours(conn)) == ["Movie night", "Vet for Wilson"]

    sync(scenario)


@pytest.mark.parametrize("change_there", [False, True])
def test_a_lost_answer_and_a_lagging_list_together(conn, sync, change_there):
    async def scenario(fake, cog, told):
        fake.lose_answer = True
        event_id = add(conn, at="9am")
        await cog.sync()
        if change_there:
            fake.change(fake.shows()["Dentist"]["id"], summary="Vet", **timed("2027-01-13", "11:00"))
        else:
            events.edit(conn, event_id, TODAY, title="Vet", at="11am")
        fake.stale = []
        await cog.sync()
        fake.stale = None
        await settle(fake, cog)
        assert ours(conn)["Vet"]["time"] == "11:00" and "T11:00" in fake.shows()["Vet"]["start"]["dateTime"] and len(fake.events) == 1

        fake.stale, fake.lose_answer = fake.visible(), True
        events.edit(conn, event_id, TODAY, title="Vet again")
        await cog.sync()
        events.edit(conn, event_id, TODAY, title="Vet for Wilson")
        await cog.sync()
        fake.stale = None
        await settle(fake, cog)
        assert list(ours(conn)) == ["Vet for Wilson"] == list(fake.shows())

        request = cog.client._request

        async def garbled(method, url, **kwargs):
            status, found = await request(method, url, **kwargs)
            return status, {} if method == "PATCH" else found

        cog.client._request = garbled
        events.edit(conn, event_id, TODAY, title="Still here")
        await cog.sync()
        cog.client._request = request
        await settle(fake, cog)
        assert list(ours(conn)) == ["Still here"] == list(fake.shows())

    sync(scenario)


def test_twins_share_a_place_and_a_series_is_no_twin_of_one_evening(conn, sync):
    async def scenario(fake, cog, told):
        for title, more in (("Yoga", {"rule": "weekly:wed"}), ("Dinner", {}), ("Show", {"location": "Hall"})):
            add(conn, title, at="6pm", **more)
        for title, place in (("Yoga", ""), ("Dinner", "Luigi's"), ("Show", "")):
            fake.add(title, timed("2027-01-13", "18:00"), location=place)
        await settle(fake, cog)
        assert sorted((row["title"], row["rule"], row["location"]) for row in events.active(conn)) == [
            ("Dinner", "once", "Luigi's"), ("Show", "once", "Hall"), ("Yoga", "once", ""), ("Yoga", "weekly:wed", "")]
        assert fake.shows()["Show"]["location"] == "Hall" and len(fake.visible()) == 4

    sync(scenario)


def test_a_list_that_lags_brings_nothing_back_and_takes_nothing_away(conn, sync):
    async def scenario(fake, cog, told):
        event_id = add(conn, at="9am")
        yoga = fake.add("Yoga", timed("2027-01-14", "18:00"), recurrence=["RRULE:FREQ=WEEKLY"])
        moved = fake.one_day(yoga, timed("2027-01-21", "18:00")["start"], **timed("2027-01-22", "18:00"))
        await settle(fake, cog)
        kept = {row["id"] for row in events.active(conn)} - {event_id}
        events.remove(conn, event_id)
        fake.stale = [item for item in fake.visible() if item["id"] == yoga]
        await cog.sync()
        fake.stale = None
        await settle(fake, cog)
        assert {row["id"] for row in events.active(conn)} == kept and len(kept) == 2 and not told

        del fake.events[moved]  # the day fell back to its series, and asking for it answers with an ordinary one
        plain = {k: v for k, v in fake.events[yoga].items() if k != "recurrence"}
        fake.answers[moved] = plain | {"id": moved, "recurringEventId": yoga, **timed("2027-01-21", "18:00")}
        await settle(fake, cog)
        assert [row["skips"] for row in events.active(conn)] == [""]

    sync(scenario)


def test_series_from_elsewhere_and_with_an_end(conn, sync):
    async def scenario(fake, cog, told):
        call = fake.add("Call", timed("2027-03-03", "13:00", zone="Europe/London", offset="+00:00"), recurrence=["RRULE:FREQ=WEEKLY;BYDAY=WE"])
        fake.one_day(call, {"dateTime": "2027-03-17T09:00:00-04:00", "timeZone": "Europe/London"}, status="cancelled")
        fake.one_day(call, {"dateTime": "2027-03-10T08:00:00-05:00", "timeZone": "Europe/London"}, colorId="3",
                     end={"dateTime": "2027-03-10T09:00:00-05:00"})  # only another colour
        fake.add("Class", timed("2027-01-19", "18:00"), recurrence=["RRULE:FREQ=WEEKLY;UNTIL=20270302T045959Z;BYDAY=TU"])
        await settle(fake, cog)
        assert ours(conn)["Call"]["skips"] == "2027-03-17" and len(events.active(conn)) == 2
        events.edit(conn, ours(conn)["Class"]["id"], TODAY, at="")
        await settle(fake, cog)
        assert fake.shows()["Class"]["recurrence"] == ["RRULE:FREQ=WEEKLY;UNTIL=20270301;BYDAY=TU"]

        request = cog.client._request

        async def garbled(method, url, **kwargs):
            return 200, {}

        cog.client._request = garbled
        await cog.sync()
        cog.client._request = request
        assert len(ours(conn)) == 2

    sync(scenario)


@pytest.mark.parametrize("seed", range(40))
def test_whatever_both_sides_do_they_end_up_the_same(conn, sync, seed):
    """Random edits on both sides, also in the middle of a round, while Google fails, loses answers and lags behind."""
    async def scenario(fake, cog, told):
        pick, send = random.Random(seed), cog._send
        names, removed, twins = itertools.count(), set(), {}  # ids on either side, and which belong together

        def here():
            title, rows = f"L{next(names)}", events.active(conn)
            what = pick.choice(["add", "title", "location", "at", "day", "remove"])
            if what == "add" or not rows:
                return add(conn, title, TODAY + timedelta(days=pick.randint(1, 20)), at=pick.choice(["", "9am"]), rule=pick.choice(["once", "weekly:mon"]))
            row = pick.choice(rows)
            if what == "remove":
                removed.add(row["id"])
                return events.remove(conn, row["id"])
            day = recur.on_or_after(row["rule"], TODAY + timedelta(days=pick.randint(1, 20)))
            events.edit(conn, row["id"], TODAY, **{what: {"title": title, "location": title, "at": pick.choice(["", "8pm"]), "day": day}[what]})

        def there():
            title, live = f"G{next(names)}", list(fake.shows().values())
            when = timed((TODAY + timedelta(days=pick.randint(1, 20))).isoformat(), f"{pick.randint(8, 20):02d}:00")
            what = pick.choice(["add", "summary", "location", "when", "remove"])
            if what == "add" or not live:
                return fake.add(title, when)
            event_id = pick.choice(live)["id"]
            if what == "remove":
                removed.add(event_id)
                return fake.remove(event_id)
            fake.change(event_id, **(when if what == "when" else {what: title}))

        async def meanwhile(push):
            for _ in range(pick.randint(0, 1)):
                pick.choice([here, there])()
            answer = await send(push)
            for _ in range(pick.randint(0, 1)):
                here()
            return answer

        cog._send, before = meanwhile, []
        for _ in range(15):
            for _ in range(pick.randint(0, 2)):
                pick.choice([here, there])()
            fake.fail = {pick.choice(["GET", "POST", "PATCH", "DELETE"]): [(500, "x")]} if pick.random() < 0.2 else {}
            fake.lose_answer = pick.random() < 0.2
            fake.stale = before if pick.random() < 0.2 else None
            before = fake.visible()
            await cog.sync()
            twins.update(tuple(row) for row in conn.execute("SELECT event_id, google_id FROM google_events"))
        cog._send, fake.fail, fake.lose_answer, fake.stale = send, {}, False, None
        for _ in range(3):
            await settle(fake, cog)
        said = [sorted((google.content(row) for row in events.active(conn)), key=str),
                sorted((google.read(item, TZ).content for item in fake.shows().values()), key=str)]
        assert said[0] == said[1]
        gone = {row[0] for row in conn.execute("SELECT id FROM events WHERE active=0")}
        removed |= {twins.get(event_id) for event_id in removed}  # a lagging list can show a removed one again for a round
        assert not [event_id for event_id in gone if not {event_id, twins.get(event_id)} & removed]

    sync(scenario)
