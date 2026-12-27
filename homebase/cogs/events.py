import asyncio
import io
import logging
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import ui
from ..core import db, events, recur
from .chores import tell
from .quick import FORMS, Form, QuickModal

log = logging.getLogger("homebase")
esc = discord.utils.escape_markdown


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


def change_form(bot, event_id: int) -> QuickModal:
    """The event form, filled in. Only the boxes someone typed in change, so two people can't undo each other's edits."""
    row = events.live(bot.conn, event_id)
    day = events.next_day(row, bot.today()) or date.fromisoformat(row["date"])
    filled = (row["title"], f"{day.month}/{day.day}/{day.year}", events.clock_text(row["time"]) if row["time"] else "",
              row["location"], recur.words(row["rule"], day))

    async def save(interaction: discord.Interaction, *typed: str) -> None:
        title, when, at, place, often = (new if new != old else None for new, old in zip(typed, filled))
        await bot.get_cog("Events").change(
            interaction, event_id, title=title, day=ui.parse_day(when, bot.today()) if when else None, at=at, location=place,
            rule="once" if often == "" else often)

    title = "Change event" if row["rule"] == "once" else "Change every one of them"
    return QuickModal(Form(title, FORMS["event"].fields, save), filled)


def removed_text(row) -> str:
    return f"🗑️ Removed {esc(row['title'])}."


async def send_ics(interaction: discord.Interaction) -> None:
    bot = interaction.client
    await interaction.response.send_message(
        "📅 Open this file to add the events to your calendar app.",
        file=discord.File(io.BytesIO(events.to_ics(bot.conn, bot.now()).encode()), filename="homebase.ics"), ephemeral=True)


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
            text = f"⏰ Coming up: {esc(events.describe_line(row))}"
            if await self.bot.post("home", text, ping=[m["user_id"] for m in db.members(conn)], quiet_ok=True):
                events.mark_reminded(conn, row, day)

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
        """For an event that was changed or removed, also while its copy was still being made."""
        async with self.mirror_lock:
            events.drop_copy(self.bot.conn, event_id)
            await self._delete_dropped()

    async def _delete_dropped(self) -> None:
        """A copy Discord won't delete now is tried again with the next change, and every night."""
        conn, guild = self.bot.conn, self.bot.get_guild(self.bot.cfg.guild_id)
        for copy in events.dropped_copies(conn) if guild else ():
            try:
                await (await guild.fetch_scheduled_event(copy)).delete()
            except discord.NotFound:
                pass
            except Exception:
                log.warning("could not delete Discord's copy of an event", exc_info=True)
                continue
            events.forget_copy(conn, copy)

    async def remirror(self, day: date) -> None:
        async with self.mirror_lock:
            await self._delete_dropped()
        for row in events.active(self.bot.conn):
            await self.mirror(row["id"])

    # ---- commands
    async def event_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(f"{ui.clip(r['title'], 80)} · {_day(day)}", str(r["id"]))
                           for day, r in events.ahead(self.bot.conn, self.bot.today())], current)

    async def create(self, interaction: discord.Interaction, title: str, first: date, at: str | None, rule: str, *,
                     minutes: int = 60, location: str = "", countdown: bool = False) -> None:
        """Add an event, copy it to Discord and tell #home."""
        event_id = events.add(self.bot.conn, title, first, self.bot.today(), at=at, minutes=minutes, location=location,
                              rule=rule, user_id=interaction.user.id, countdown=countdown)
        await interaction.response.defer(ephemeral=True, thinking=True)
        self.bot.refresh_dashboard()
        row = events.get(self.bot.conn, event_id)
        repeat = "" if row["rule"] == "once" else f", {recur.describe(row['rule'])}"
        line = esc(events.describe_line(row))
        await tell(interaction, f"📅 Added: {_day(date.fromisoformat(row['date']))}{repeat}, {line}"
                   + ("\n⏳ I'll count down the days." if countdown else ""))
        await self.mirror(event_id)  # last, because Discord can be slow with it

    async def change(self, interaction: discord.Interaction, event_id: int, **fields) -> None:
        """Change an event, replace Discord's copy and tell #home what is different."""
        old, done = events.edit(self.bot.conn, event_id, self.bot.today(), **fields)
        if not done:
            await interaction.response.send_message("Nothing to change, that's how it is already.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        self.bot.refresh_dashboard()
        await tell(interaction, esc("\n".join([f"✏️ Changed {old['title']}", *done])))
        await self.unmirror(event_id)
        await self.mirror(event_id)

    @group.command(name="add", description="Add an event")
    @app_commands.describe(day="today, friday, 1/15 or 2027-01-15", time="Like 7pm or 19:00. Leave empty for all day",
                           minutes="How long (default 60)", countdown="Show the days left on the dashboard?")
    @app_commands.choices(repeats=[app_commands.Choice(name=r, value=r) for r in events.REPEATS])
    async def add(self, interaction: discord.Interaction, title: app_commands.Range[str, 1, 100],
                  day: app_commands.Range[str, 1, 20], time: app_commands.Range[str, 1, 10] | None = None,
                  minutes: app_commands.Range[int, 1, 1440] = 60, location: app_commands.Range[str, 1, 100] | None = None,
                  repeats: str = "once", countdown: bool = False):
        first = ui.parse_day(day, self.bot.today())
        await self.create(interaction, title, first, time, events.rule_for(repeats, first),
                          minutes=minutes, location=location or "", countdown=countdown)

    @group.command(name="agenda", description="What's coming up")
    async def agenda(self, interaction: discord.Interaction, days: app_commands.Range[int, 1, 60] = 7):
        rows = [f"**{_day(day)}** {esc(events.describe_line(r))}"
                for day, r in events.upcoming(self.bot.conn, self.bot.today(), days)]
        await interaction.response.send_message(
            embed=ui.embed(f"📅 Next {days} days", ui.lines(rows, limit=4000, empty="Nothing planned.")), ephemeral=True)

    @group.command(name="change", description="Change an event (the whole series if it repeats)")
    @app_commands.autocomplete(event=event_choices)
    async def change_command(self, interaction: discord.Interaction, event: str):
        await interaction.response.send_modal(change_form(self.bot, ui.picked_id(event)))

    @group.command(name="remove", description="Remove an event (the whole series if it repeats)")
    @app_commands.autocomplete(event=event_choices)
    async def remove(self, interaction: discord.Interaction, event: str):
        row = events.remove(self.bot.conn, ui.picked_id(event))
        await interaction.response.defer(ephemeral=True, thinking=True)
        self.bot.refresh_dashboard()
        await tell(interaction, removed_text(row))
        await self.unmirror(row["id"])

    @group.command(name="export", description="Download the calendar for your phone (.ics)")
    async def export(self, interaction: discord.Interaction):
        await send_ics(interaction)


async def setup(bot):
    cog = Events(bot)
    await bot.add_cog(cog)
    bot.add_job("event_mirror", time(4, 0), cog.remirror, grace=timedelta(hours=12))
