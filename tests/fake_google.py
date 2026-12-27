"""A small Google Calendar on localhost: real HTTP, real signatures, and the parts of its behaviour the sync leans on."""
import itertools
import json
import re
from datetime import datetime, timedelta, timezone

import jwt
from aiohttp import web
from aiohttp.test_utils import TestServer
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from homebase.google import Google

SECRET = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KEY = json.dumps({"type": "service_account", "client_email": "wilson@example.iam.gserviceaccount.com", "private_key": SECRET.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()})
CALENDAR = "home+1@group.calendar.google.com"


def timed(day, clock, minutes=60, zone="America/New_York", offset="-05:00"):
    start = datetime.fromisoformat(f"{day}T{clock}:00{offset}")
    return {name: {"dateTime": at.isoformat(), "timeZone": zone} for name, at in (("start", start), ("end", start + timedelta(minutes=minutes)))}


def all_day(first, after_last):
    return {"start": {"date": first}, "end": {"date": after_last}}


class FakeGoogle:
    def __init__(self):
        self.events, self.stamps, self.calls = {}, itertools.count(1), []
        self.fail = {}  # method -> status, or a list of (status, reason) used up one by one
        self.lose_answer = False  # do what was asked, then drop the line
        self.stale = None  # a list from earlier, handed out instead of the current one
        self.answers = {}  # what asking for one event says, for an ordinary day of a series
        self.page = 2

    async def start(self) -> Google:
        app = web.Application()
        app.router.add_post("/token", self.token)
        app.router.add_route("*", "/calendars/{calendar}/events", self.handle)
        app.router.add_route("*", "/calendars/{calendar}/events/{id}", self.handle)
        self.server = TestServer(app)
        await self.server.start_server()
        root = str(self.server.make_url("")).rstrip("/")
        return Google(KEY, CALENDAR, api=root, tokens=f"{root}/token")

    # ---- what people do in Google's own app
    def save(self, event):
        number = next(self.stamps)
        event |= {"kind": "calendar#event", "updated": f"2027-01-01T00:{number // 60:02d}:{number % 60:02d}.000Z", "etag": f'"{number}"', "status": event.get("status", "confirmed")}
        self.events[event["id"]] = event
        return event

    def add(self, title, when, **more):
        return self.save({"id": f"g{next(self.stamps)}abc", "summary": title, **when, **more})["id"]

    def change(self, event_id, **fields):
        if "start" in fields:
            self.forget_changed_days(event_id)
        self.save(self.events[event_id] | fields)

    def forget_changed_days(self, series):
        """What Google does when a whole series moves."""
        self.events = {k: e for k, e in self.events.items() if e.get("recurringEventId") != series}

    def remove(self, event_id):
        for event in [e for e in self.events.values() if event_id in (e["id"], e.get("recurringEventId"))]:
            self.save(event | {"status": "cancelled"})

    def one_day(self, series, original, **fields):
        """Change or cancel a single occurrence."""
        stamp = re.sub(r"[-:]", "", original.get("date") or datetime.fromisoformat(original["dateTime"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        base = {k: v for k, v in self.events[series].items() if k != "recurrence"}
        return self.save(base | {"id": f"{series}_{stamp}", "recurringEventId": series, "originalStartTime": original, "start": original,
                                 "end": original, "status": "confirmed"} | fields)["id"]

    def shows(self):
        """title -> the live event."""
        return {e["summary"]: e for e in self.events.values() if e["status"] != "cancelled"}

    def visible(self):
        live = {e["id"] for e in self.events.values() if e["status"] != "cancelled"}
        return [dict(e) for e in self.events.values() if e["id"] in live or e.get("recurringEventId") in live]

    # ---- the API
    async def token(self, request):
        form = await request.post()
        claim = jwt.decode(form["assertion"], SECRET.public_key(), ["RS256"], audience=str(request.url))
        assert claim["scope"].endswith("calendar.events") and claim["exp"] - claim["iat"] == 3600
        if "TOKEN" in self.fail:
            return web.json_response({"error": "invalid_grant"}, status=self.fail["TOKEN"])
        return web.json_response({"access_token": "sesame", "expires_in": 3600})

    async def handle(self, request):
        self.calls.append(request.method)
        assert request.headers["Authorization"] == "Bearer sesame"
        fail = self.fail.get(request.method)
        if isinstance(fail, list):
            fail = fail.pop(0) if fail else None
        if fail:
            return self.error(*fail) if isinstance(fail, tuple) else self.error(fail)
        if request.match_info["calendar"] != CALENDAR:
            return self.error(404)
        answer = await getattr(self, f"do_{request.method.lower()}")(request, request.match_info.get("id"))
        if self.lose_answer and request.method != "GET":
            self.lose_answer = False
            request.transport.close()
        return answer

    @staticmethod
    def error(status, reason="other"):
        return web.json_response({"error": {"code": status, "errors": [{"reason": reason}]}}, status=status)

    async def do_get(self, request, event_id):
        if event_id in self.answers:
            return web.json_response(self.answers[event_id])
        if event_id:
            return web.json_response(self.events[event_id]) if event_id in self.events else self.error(404)
        found = self.visible() if self.stale is None else self.stale
        at = int(request.query.get("pageToken", 0))
        more = {"nextPageToken": str(at + self.page)} if at + self.page < len(found) else {}
        return web.json_response({"kind": "calendar#events", "items": found[at:at + self.page], **more})

    async def do_post(self, request, _):
        body = await request.json()
        if body["id"] in self.events:
            return self.error(409)
        assert re.fullmatch(r"[0-9a-v]{5,1024}", body["id"])
        return self.checked(body)

    async def do_patch(self, request, event_id):
        now = self.events.get(event_id)
        if now is None or now["status"] == "cancelled":
            return self.error(404)
        if request.headers["If-Match"] != now["etag"]:
            return self.error(412)
        new = dict(now)
        for key, value in (await request.json()).items():
            if isinstance(value, dict):
                value = {k: v for k, v in {**now.get(key, {}), **value}.items() if v is not None}
            new[key] = value
        if "recurringEventId" in new and new.get("recurrence"):
            return self.error(400)
        if new["start"] != now["start"]:
            self.forget_changed_days(event_id)
        return self.checked({k: v for k, v in new.items() if v is not None})

    async def do_delete(self, request, event_id):
        if event_id not in self.events or self.events[event_id]["status"] == "cancelled":
            return self.error(410)
        self.remove(event_id)
        return web.Response(status=204)

    def checked(self, event):
        for name in ("start", "end"):
            moment = event[name]
            assert ("date" in moment) != ("dateTime" in moment), f"{name} is both or neither"
            assert "date" in moment or moment.get("timeZone") or not event.get("recurrence"), "a series needs its time zone"
        for line in event.get("recurrence", []):
            until = re.search(r"UNTIL=([^;]+)", line)
            assert not until or ("T" in until[1]) == ("dateTime" in event["start"]), "UNTIL has to match the start"
        return web.json_response(self.save(event))
