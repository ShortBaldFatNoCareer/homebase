"""Talks to Google Calendar as a service account, a robot that sees only the calendars someone shared with it.

Errors never carry an event or the calendar's id, so they are safe to log.
"""
import asyncio
import json
import time
from urllib.parse import quote

import aiohttp
import jwt

SCOPE = "https://www.googleapis.com/auth/calendar.events"
FIELDS = "kind,nextPageToken,items(id,etag,updated,status,summary,location,visibility,start,end,recurrence,recurringEventId,originalStartTime)"
SLOW_DOWN = {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}


class NotSetUp(Exception):
    """Something a person has to fix. str() says what, in words for the calendar room."""


class Unreachable(Exception):
    """Google's side, for now. Try again later."""


class Refused(Exception):
    """Google won't take this one change."""


class Google:
    def __init__(self, key: str, calendar: str, *, api: str = "https://www.googleapis.com/calendar/v3",
                 tokens: str = "https://oauth2.googleapis.com/token", scope: str = SCOPE):
        try:
            found = json.loads(key)
            self.email, self._secret = found["client_email"], found["private_key"]
        except (ValueError, KeyError, TypeError):
            raise NotSetUp("I can't read the key for Google Calendar. GOOGLE_SERVICE_ACCOUNT should be everything in the downloaded file.") from None
        self.calendar, self._tokens, self._scope = calendar, tokens, scope
        self._events = f"{api}/calendars/{quote(calendar, safe='')}/events"
        self._token, self._until = "", 0.0
        self._session: aiohttp.ClientSession | None = None

    async def close(self) -> None:
        if self._session:
            await self._session.close()

    async def events(self) -> list[dict]:
        """Everything on the calendar, with series as one event each and their changed occurrences beside them."""
        items, page = [], {}
        while True:
            found = await self._call("GET", "", params={"maxResults": "2500", "eventTypes": "default", "fields": FIELDS, **page})
            items += found.get("items", [])
            if not found.get("nextPageToken"):
                return items
            page = {"pageToken": found["nextPageToken"]}

    async def get(self, event_id: str) -> dict | None:
        found = await self._call("GET", f"/{event_id}", gone=(404, 410))
        return None if not found or found.get("status") == "cancelled" else found

    async def insert(self, body: dict) -> dict | None:
        """The event as Google has it now. An id it already knows means that an earlier answer got lost."""
        return await self._call("POST", "", json=body, params={"sendUpdates": "none"}, gone=(409,)) or await self.get(body["id"])

    async def patch(self, event_id: str, body: dict, etag: str) -> dict | None:
        """None if someone changed or removed it in the meantime."""
        return await self._call("PATCH", f"/{event_id}", json=body, params={"sendUpdates": "none"}, headers={"If-Match": etag}, gone=(404, 410, 412))

    async def delete(self, event_id: str) -> None:
        await self._call("DELETE", f"/{event_id}", params={"sendUpdates": "none"}, gone=(404, 410))

    async def _call(self, method: str, path: str, *, gone: tuple[int, ...] = (), headers: dict | None = None, **kwargs) -> dict | None:
        headers = {**(headers or {}), "Authorization": f"Bearer {await self._sign_in()}"}
        status, found = await self._request(method, self._events + path, headers=headers, **kwargs)
        if status < 300:
            if method != "DELETE" and "kind" not in found:  # never take a broken answer for an empty calendar or a removed event
                raise Unreachable("the answer makes no sense")
            return found
        if status in gone:
            return None
        reasons = {error.get("reason") for error in found.get("error", {}).get("errors", [])}
        if status == 401:
            self._token = ""
        if status in (401, 408, 429) or status >= 500 or reasons & SLOW_DOWN:
            raise Unreachable(f"Google answered {status}")
        if "accessNotConfigured" in reasons:
            raise NotSetUp("The Google Calendar API is still off. Turn it on in the Google Cloud project that the key belongs to.")
        if status == 403 and (not path or "requiredAccessLevel" in reasons):
            raise NotSetUp(f"I may not change the Google calendar. Share it with {self.email} and pick Make changes and see event details.")
        if status == 404 and not path:
            raise NotSetUp(f"I can't find the Google calendar. Share it with {self.email}, and check that GOOGLE_CALENDAR_ID is its calendar ID.")
        raise Refused(f"Google answered {status}")

    async def _sign_in(self) -> str:
        now = time.time()
        if now < self._until and self._token:
            return self._token
        try:
            claim = jwt.encode({"iss": self.email, "scope": self._scope, "aud": self._tokens, "iat": int(now), "exp": int(now) + 3600},
                               self._secret, "RS256")
        except (ValueError, TypeError, jwt.PyJWTError):
            raise NotSetUp("The key for Google Calendar is damaged. Put the downloaded file into GOOGLE_SERVICE_ACCOUNT again.") from None
        status, found = await self._request("POST", self._tokens, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": claim})
        if status in (400, 401, 403):
            raise NotSetUp("Google doesn't accept my key any more. Make a new one and put it into GOOGLE_SERVICE_ACCOUNT.")
        if status != 200:
            raise Unreachable(f"signing in answered {status}")
        self._token, self._until = found["access_token"], now + found.get("expires_in", 3600) - 300
        return self._token

    async def _request(self, method: str, url: str, **kwargs) -> tuple[int, dict]:
        self._session = self._session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        try:
            async with self._session.request(method, url, **kwargs) as answer:
                text = await answer.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise Unreachable(type(error).__name__) from None  # its text has the calendar's id in it
        try:
            found = json.loads(text) if text else {}
        except ValueError:
            found = {}
        return answer.status, found if isinstance(found, dict) else {}
