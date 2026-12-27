import asyncio
import io
import logging
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import ui
from ..core import db, events, recur

log = logging.getLogger("homebase")


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


class Events(commands.Cog):
    group = app_commands.Group(name="event", description="Household calendar")

    def __init__(self, bot):
        self.bot = bot
        self.mirror_lock = asyncio.Lock()

    async def cog_load(self) -> None:
        self.ticker.start()

    async def cog_unload(self) -> None:
        self.ticker.cancel()

    # ---- reminders
    @tasks.loop(minutes=1)
    async def ticker(self):
        try:
            await self.remind()
        except Exception:
            log.exception("event reminders failed")

    @ticker.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    async def remind(self) -> None:
        conn = self.bot.conn
        for row, day in events.due_reminders(conn, self.bot.now()):
            text = f"⏰ Coming up: {discord.utils.escape_markdown(events.describe_line(row))}"
            if await self.bot.post("home", text, ping=[m["user_id"] for m in db.members(conn)], quiet_ok=True):
                events.mark_reminded(conn, row["id"], day)

    # ---- Discord's own events: a convenience copy of the next occurrence only
    async def mirror(self, event_id: int) -> None:
        async with self.mirror_lock:
            try:
                guild = self.bot.get_guild(self.bot.cfg.guild_id)
                row = events.get(self.bot.conn, event_id)
                day = events.next_occurrence(row, self.bot.now()) if row["active"] else None
                if guild is None or day is None or row["mirrored_date"] == day.isoformat():
                    return
                start, end = events.start_end(row, day, self.bot.cfg.tz)
                created = await guild.create_scheduled_event(
                    name=row["title"][:100], start_time=start, end_time=end, location=row["location"] or "Home",
                    entity_type=discord.EntityType.external, privacy_level=discord.PrivacyLevel.guild_only)
                events.set_mirror(self.bot.conn, event_id, created.id, day)
            except Exception:
                log.warning("could not mirror event %s to Discord", event_id, exc_info=True)

    async def unmirror(self, event_id: int) -> None:
        async with self.mirror_lock:
            try:
                guild = self.bot.get_guild(self.bot.cfg.guild_id)
                mirrored = events.get(self.bot.conn, event_id)["discord_event_id"]
                if guild is None or mirrored is None:
                    return
                await (await guild.fetch_scheduled_event(mirrored)).delete()
            except discord.NotFound:
                pass
            except Exception:
                log.warning("could not delete the Discord copy of event %s", event_id, exc_info=True)

    async def remirror(self, day: date) -> None:
        for row in events.active(self.bot.conn):
            await self.mirror(row["id"])

    # ---- commands
    async def event_choices(self, interaction: discord.Interaction, current: str):
        pairs = []
        for r in events.active(self.bot.conn):
            day = events.next_occurrence(r, self.bot.now())
            if day:
                pairs.append((day, f"{r['title']} · {_day(day)}", str(r["id"])))
        return ui.choices([(label, value) for _, label, value in sorted(pairs)], current)

    async def create(self, interaction: discord.Interaction, title: str, first: date, at: str | None, rule: str, *,
                     minutes: int = 60, location: str = "", quiet: bool = False, countdown: bool = False) -> str:
        """Add an event and copy it to Discord. Defers the interaction once the input is known to be good."""
        event_id = events.add(self.bot.conn, title, first, self.bot.today(), at=at, minutes=minutes, location=location,
                              rule=rule, user_id=interaction.user.id, countdown=countdown)
        await interaction.response.defer(ephemeral=quiet, thinking=quiet)
        await self.mirror(event_id)
        self.bot.refresh_dashboard()
        row = events.get(self.bot.conn, event_id)
        repeat = "" if row["rule"] == "once" else f", {recur.describe(row['rule'])}"
        line = discord.utils.escape_markdown(events.describe_line(row))
        return f"📅 Added: {_day(date.fromisoformat(row['date']))}{repeat}, {line}" + ("\n⏳ I'll count down the days." if countdown else "")

    @group.command(name="add", description="Add an event")
    @app_commands.describe(day="today, friday, 1/15 or 2027-01-15", time="Like 7pm or 19:00. Leave empty for all day",
                           minutes="How long (default 60)", countdown="Show the days left on the dashboard?")
    @app_commands.choices(repeats=[app_commands.Choice(name=r, value=r) for r in events.REPEATS])
    async def add(self, interaction: discord.Interaction, title: app_commands.Range[str, 1, 100],
                  day: app_commands.Range[str, 1, 20], time: app_commands.Range[str, 1, 10] | None = None,
                  minutes: app_commands.Range[int, 1, 1440] = 60, location: app_commands.Range[str, 1, 100] | None = None,
                  repeats: str = "once", countdown: bool = False):
        first = ui.parse_day(day, self.bot.today())
        text = await self.create(interaction, title, first, time, events.rule_for(repeats, first),
                                 minutes=minutes, location=location or "", countdown=countdown)
        await interaction.followup.send(text)

    @group.command(name="agenda", description="What's coming up")
    async def agenda(self, interaction: discord.Interaction, days: app_commands.Range[int, 1, 60] = 7):
        rows = [f"**{_day(day)}** {discord.utils.escape_markdown(events.describe_line(r))}"
                for day, r in events.upcoming(self.bot.conn, self.bot.today(), days)]
        await interaction.response.send_message(
            embed=ui.embed(f"📅 Next {days} days", ui.lines(rows, limit=4000, empty="Nothing planned.")))

    @group.command(name="remove", description="Remove an event (the whole series if it repeats)")
    @app_commands.autocomplete(event=event_choices)
    async def remove(self, interaction: discord.Interaction, event: str):
        row = events.remove(self.bot.conn, ui.picked_id(event))
        await interaction.response.defer()
        await self.unmirror(row["id"])
        self.bot.refresh_dashboard()
        await interaction.followup.send(f"🗑️ Removed {discord.utils.escape_markdown(row['title'])}.")

    @group.command(name="export", description="Download the calendar for your phone (.ics)")
    async def export(self, interaction: discord.Interaction):
        data = events.to_ics(self.bot.conn, self.bot.now()).encode()
        await interaction.response.send_message(
            "📅 Open this file to add the events to your calendar app.",
            file=discord.File(io.BytesIO(data), filename="homebase.ics"), ephemeral=True)


async def setup(bot):
    cog = Events(bot)
    await bot.add_cog(cog)
    bot.add_job("event_mirror", time(4, 0), cog.remirror, grace=timedelta(hours=12))
