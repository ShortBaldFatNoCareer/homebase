"""The sync against the real Google: python -m tests.live_google, with GOOGLE_SERVICE_ACCOUNT set.

The robot makes a calendar of its own for this and deletes it at the end, so nobody's calendar is touched. Prints step names and where a step failed. Google's own words and the robot's address stay out, because the log is public.
"""
import asyncio
import os
import sys
import traceback
from datetime import datetime, timedelta

from homebase.core import db, events, google
from homebase.google import Google

from .conftest import TZ

API = "https://www.googleapis.com/calendar/v3"


class Pair:
    """Our calendar in a throwaway database, and the temporary one on Google."""

    def __init__(self, client: Google):
        self.client, self.conn = client, db.connect(":memory:")
        self.today = datetime.now(TZ).date()

    async def round(self) -> list[google.Push]:
        client = self.client
        found = google.snapshot(await client.events(), TZ)
        result = google.compare(self.conn, client.calendar, found, self.today, TZ)
        for push in result.pushes:
            answer = await {"insert": lambda: client.insert(push.body), "patch": lambda: client.patch(push.google_id, push.body, push.etag),
                            "delete": lambda: client.delete(push.google_id), "check": lambda: client.get(push.google_id)}[push.kind]()
            assert answer or push.kind != "patch", "Google didn't take the change"
            google.done(self.conn, push, google.read(answer, TZ) if answer else None, self.today)
        return result.pushes

    async def settle(self) -> None:
        """Until both agree. Google's list can lag a little."""
        for _ in range(10):
            before = [tuple(row) for row in events.active(self.conn)]
            if not await self.round() and before == [tuple(row) for row in events.active(self.conn)]:
                return
            await asyncio.sleep(2)
        raise AssertionError("the two calendars never agree")

    async def theirs(self, event_id: int) -> dict:
        link = self.conn.execute("SELECT google_id FROM google_events WHERE event_id=?", (event_id,)).fetchone()
        return await self.client.get(link[0])


async def every_kind_of_repeat_survives(pair):
    for rule in ("once", "daily", "every:3", "every:14", "weekly:mon,thu", "monthly:15", "monthly:31", "yearly:02-29"):
        for at in ("7pm", None):
            events.add(pair.conn, f"{rule} {at}", pair.today + timedelta(days=1), pair.today, at=at, rule=rule, location="Main St")
    before = {row["id"]: google.content(row) for row in events.active(pair.conn)}
    await pair.settle()
    assert before == {row["id"]: google.content(row) for row in events.active(pair.conn)}, "Google changed an event on its way"
    assert len(await pair.client.events()) == len(before)


async def our_changes_arrive(pair):
    event_id = events.add(pair.conn, "Changing", pair.today + timedelta(days=2), pair.today, at="9am")
    await pair.settle()
    for change in ({"title": "Changed"}, {"at": ""}, {"rule": "every week"}, {"at": "8pm"}, {"rule": "once"}, {"location": "Park"},
                   {"day": pair.today + timedelta(days=5)}, {"location": ""}):
        events.edit(pair.conn, event_id, pair.today, **change)
        ours = google.content(events.get(pair.conn, event_id))
        await pair.settle()
        assert google.read(await pair.theirs(event_id), TZ).content == ours == google.content(events.get(pair.conn, event_id)), str(list(change))
    events.remove(pair.conn, event_id)
    await pair.settle()
    assert "Changed" not in [item.get("summary") for item in await pair.client.events()]


async def one_day_of_a_series(pair):
    start = pair.today + timedelta(days=1)
    event_id = events.add(pair.conn, "Series", start, pair.today, at="6pm", rule="daily")
    await pair.settle()
    series = (await pair.theirs(event_id))["id"]
    found = (await pair.client._call("GET", f"/{series}/instances", params={"maxResults": "3"}))["items"]
    await pair.client.delete(found[1]["id"])
    await pair.client.patch(found[2]["id"], {"summary": "Moved one"}, found[2]["etag"])
    await asyncio.sleep(2)
    await pair.settle()
    rows = {row["title"]: row for row in events.active(pair.conn)}
    assert rows["Series"]["skips"] == ",".join((start + timedelta(days=n)).isoformat() for n in (1, 2)), "the left-out days are wrong"
    assert rows["Moved one"]["date"] == (start + timedelta(days=2)).isoformat()
    events.edit(pair.conn, event_id, pair.today, at="7pm")
    await pair.settle()
    events.remove(pair.conn, event_id)
    await pair.settle()
    assert not [item for item in await pair.client.events() if item.get("summary") in ("Series", "Moved one")]


async def an_old_etag_and_a_known_id_are_noticed(pair):
    body = {"id": "abc0123456789", "summary": "Twice", "start": {"date": "2030-01-01"}, "end": {"date": "2030-01-02"}}
    first = await pair.client.insert(body)
    assert (await pair.client.insert(body))["id"] == first["id"]
    assert await pair.client.patch(first["id"], {"summary": "New"}, first["etag"])
    assert await pair.client.patch(first["id"], {"summary": "Late"}, first["etag"]) is None
    await pair.client.delete(first["id"])
    await pair.client.delete(first["id"])
    assert await pair.client.get(first["id"]) is None


async def main() -> int:
    client = Google(os.environ["GOOGLE_SERVICE_ACCOUNT"], "", scope="https://www.googleapis.com/auth/calendar.app.created")
    failed, calendar = 0, None
    try:
        headers = {"Authorization": f"Bearer {await client._sign_in()}"}
        status, calendar = await client._request("POST", f"{API}/calendars", headers=headers, json={"summary": "Wilson test", "timeZone": str(TZ)})
        assert status == 200, f"making a calendar answered {status}"
        for step in (every_kind_of_repeat_survives, our_changes_arrive, one_day_of_a_series, an_old_etag_and_a_known_id_are_noticed):
            client.calendar, client._events = calendar["id"], f"{API}/calendars/{calendar['id']}/events"
            pair = Pair(client)
            try:
                await step(pair)
                for item in await client.events():
                    if "recurringEventId" not in item:
                        await client.delete(item["id"])
                print(f"PASS {step.__name__}", flush=True)
            except Exception as error:
                failed += 1
                why = str(error) if isinstance(error, AssertionError) else ""
                print(f"FAIL {step.__name__}: {type(error).__name__} {why}\n{''.join(traceback.format_tb(error.__traceback__, -6))}", flush=True)
    finally:
        if calendar and "id" in calendar:
            await client._request("DELETE", f"{API}/calendars/{calendar['id']}", headers=headers)
            print("Test calendar deleted.", flush=True)
        await client.close()
    return failed


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
