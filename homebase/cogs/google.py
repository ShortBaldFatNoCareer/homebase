"""Keeps the calendar and a shared Google calendar the same. Without its two secrets this does nothing."""
import asyncio
import logging

import discord
from discord.ext import commands, tasks

from .. import ui
from ..core import db, google
from ..google import Google, NotSetUp, Refused, Unreachable

log = logging.getLogger("homebase")
IN_STEP = "🔄 In step with your shared Google calendar."
NO_ANSWER = "🔄 Google Calendar isn't answering. I keep trying, and nothing gets lost."
PATIENCE = 15  # rounds without an answer before the room says so


class GoogleSync(commands.Cog, name="Google"):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.client: Google | None = None
        self.news: list[str] = []  # what changed on Google and isn't told yet
        self.missed = 0

    async def cog_load(self) -> None:
        cfg = self.bot.cfg
        if not cfg.google_key and not cfg.google_calendar:
            self._note("")
            return
        try:
            if not cfg.google_key or not cfg.google_calendar:
                raise NotSetUp("Google Calendar needs both GOOGLE_SERVICE_ACCOUNT and GOOGLE_CALENDAR_ID, and one is missing.")
            self.client = Google(cfg.google_key, cfg.google_calendar)
        except NotSetUp as problem:
            self._note(f"🔄 {problem}")
            return
        self.bot.refreshers.append(self.after_change)
        self.ticker.start()

    async def cog_unload(self) -> None:
        self.ticker.cancel()
        if self.client:
            await self.client.close()

    @tasks.loop(minutes=2)
    async def ticker(self):
        try:
            await self.sync()
        except Exception:
            log.exception("Google Calendar sync failed")

    @ticker.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def after_change(self) -> None:
        """Runs a few seconds after anything is tapped, and sends a changed event on without waiting for the next round."""
        if google.pending(self.bot.conn, self.bot.today()):
            await self.sync()

    async def sync(self) -> None:
        async with self.lock:
            total = google.Round([], [], [], False)
            try:
                await self._round(total)
                self.missed = 0
                self._note(IN_STEP)
            except NotSetUp as problem:
                self._note(f"🔄 {problem}")
            except Unreachable as problem:
                self.missed += 1
                log.info("Google Calendar: %s", problem)
                if self.missed >= PATIENCE:
                    self._note(NO_ANSWER)
            finally:
                await self._tell(total.news)
        if total.touched:
            self.bot.refresh_dashboard()
        if not total.first:  # after the first round there can be hundreds, and the nightly job copies them
            for event_id in total.touched:
                await self.bot.get_cog("Events").unmirror(event_id)
                await self.bot.get_cog("Events").mirror(event_id)

    async def _round(self, total: google.Round) -> None:
        """Adds what happened to `total` as it goes, because Google can stop answering halfway."""
        conn, tz, client = self.bot.conn, self.bot.cfg.tz, self.client
        found = google.snapshot(await client.events(), tz)
        result = google.compare(conn, client.calendar, found, self.bot.today(), tz)
        total.first = result.first
        total.touched += result.touched
        total.news += result.news
        for push in result.pushes:
            try:
                answer = await self._send(push)
            except Refused as problem:
                log.warning("Google Calendar refused to %s event %s: %s", push.kind, push.event_id, problem)
                continue
            if answer is None and push.kind == "patch":
                continue  # changed or gone in the meantime; the next round sorts it out
            after = google.done(conn, push, google.read(answer, tz) if answer else None, self.bot.today())
            total.touched += after.touched
            total.news += after.news

    async def _send(self, push: google.Push) -> dict | None:
        client = self.client
        if push.kind == "insert":
            return await client.insert(push.body)
        if push.kind == "patch":
            return await client.patch(push.google_id, push.body, push.etag)
        if push.kind == "delete":
            return await client.delete(push.google_id)
        return await client.get(push.google_id)

    async def _tell(self, news: list[str]) -> None:
        """One silent post once Google has been quiet for a round, so that planning a whole trip there doesn't fill the chat."""
        self.news += news
        if self.news and not news:
            told, self.news = self.news, []
            await self.bot.post("home", "**From Google Calendar**\n" + ui.lines([discord.utils.escape_markdown(line) for line in told], 1300, most=15))

    def _note(self, text: str) -> None:
        """The small line in the calendar room."""
        conn = self.bot.conn
        if (db.get_setting(conn, "google:note") or "") == text:
            return
        db.set_setting(conn, "google:note", text)
        self.bot.refresh_dashboard()


async def setup(bot):
    await bot.add_cog(GoogleSync(bot))
