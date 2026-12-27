"""The live dashboard message, the morning digest, the Sunday recap and the nightly upkeep."""
import asyncio
import logging
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import charts, ui
from ..core import away, backup, bills, chores, db, dreams, events, fitness, groceries, meals, notes, points, projects, recap, store, wilson
from . import household
from .chores import DoneButton
from .fitness import LogWorkoutButton
from .groceries import OpenListButton
from .photos import wilson_url
from .notes import NoteButton
from .quick import AddButton, HelpButton
from .store import OpenStoreButton
from .wilson import WilsonButton, dream_page, wilson_file

log = logging.getLogger("homebase")

MAX_DONE_BUTTONS = 15


def bar(done: int, total: int, width: int = 10) -> str:
    filled = min(width, width * done // total) if total > 0 else 0
    return "▰" * filled + "▱" * (width - filled)


def _reconcile(conn, today: date) -> None:
    chores.reconcile(conn, today)
    bills.reconcile(conn, today)


def _chores_done(conn, today: date) -> int:
    return conn.execute("SELECT COUNT(*) FROM chore_instances WHERE status='done' AND done_on=?",
                        (today.isoformat(),)).fetchone()[0]


def _agenda(conn, today: date) -> list[tuple[str, list[str], int]]:
    """(heading, lines, character budget) for the day's sections that have something to say."""
    sections = []
    if not away.household_away(conn, today):
        sections.append(("🧹 Chores", chores.summary(conn, today), 1024))
    sections += [("🍽️ Meals", meals.summary(conn, today), 600),
                 ("💸 Bills", bills.summary(conn, today), 700),
                 ("📅 Calendar", events.summary(conn, today), 700)]
    return [s for s in sections if s[1]]


def together(people: list[dict[date, int]]) -> dict[date, int]:
    return {day: sum(person[day] for person in people) for day in (people[0] if people else ())}


def _points_lines(conn, today: date) -> list[str]:
    out = []
    for member in db.members(conn):
        uid = member["user_id"]
        line = (f"**{discord.utils.escape_markdown(member['name'])}**: level {points.level(points.xp(conn, uid))} · "
                f"{points.balance(conn, uid)} pts")
        streak = points.streak(conn, uid, today)
        if streak:
            line += f" · 🔥 {streak} day{'' if streak == 1 else 's'}"
        out.append(line)
    return out


def dashboard_embed(conn, today: date) -> discord.Embed:
    household_away = away.household_away(conn, today)
    done = _chores_done(conn, today)
    total = done + (0 if household_away else len(chores.due(conn, today)))
    if household_away:
        progress = "🧳 Away from home. Chores are paused and waiting for your return."
    elif total:
        progress = f"{bar(done, total)} {done} of {total} chores done today"
    else:
        progress = "No chores on the list today."
    embed = ui.embed(f"🏠 {today:%A, %B} {today.day}", progress)
    sections = _agenda(conn, today) + [("🛠️ Projects", projects.summary(conn, today), 600),
                                       ("💪 Workouts", fitness.summary(conn, today), 300)]
    for heading, rows, budget in sections:
        if rows:
            embed.add_field(name=heading, value=ui.lines(rows, budget), inline=False)
    count = groceries.open_count(conn)
    if count:
        embed.add_field(name="🛒 Groceries", value=f"{count} item{'' if count == 1 else 's'} on the list", inline=False)
    embed.add_field(name="🐾 Wilson", value=ui.lines(wilson.summary(conn, today), 800), inline=False)
    rows = _points_lines(conn, today)
    if rows:
        embed.add_field(name="⭐ Points", value=ui.lines(rows, 500), inline=False)
    goal = store.active_goal(conn)
    if goal:
        embed.add_field(name=ui.clip(f"🎯 {goal['name']}", 256), inline=False,
                        value=f"{bar(goal['total'], goal['target'])} {goal['total']} of {goal['target']} pts")
    embed.set_image(url="attachment://wilson.png")
    return embed


def dashboard_view(conn, today: date) -> discord.ui.View:
    buttons = []
    if not away.household_away(conn, today):
        buttons = [DoneButton(c["id"], c["rev"], c["name"])
                   for c in chores.due(conn, today)[:MAX_DONE_BUTTONS]]
    daily = [WilsonButton(), AddButton(), LogWorkoutButton(), OpenListButton(), OpenStoreButton()]
    extras = [NoteButton(), HelpButton()]
    for row, group in ((3, daily), (4, extras)):  # their own rows, under up to three rows of chores
        for button in group:
            button.row = row
    return ui.persistent(*buttons, *daily, *extras)


def new_bandana(conn, today: date) -> str:
    code = wilson.bandana_for(today)
    if not wilson.follows_seasons(conn) or code == wilson.bandana_for(today - timedelta(days=1)):
        return ""
    return f"\n🧣 Fresh bandana day: he's wearing his {wilson.BANDANAS[code]}."


def digest_embed(conn, today: date) -> discord.Embed:
    sections = _agenda(conn, today)
    embed = ui.embed(f"☀️ Good morning! {today:%A, %B} {today.day}",
                     wilson.line("morning", today.toordinal()) + new_bandana(conn, today) + ("" if sections else "\nNothing on the agenda today. Enjoy it."))
    for heading, rows, budget in sections:
        embed.add_field(name=heading, value=ui.lines(rows, budget), inline=False)
    embed.set_thumbnail(url="attachment://wilson.png")
    return embed


class Dashboard(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    async def cog_load(self) -> None:
        bot = self.bot
        bot.refresher = self.refresh
        bot.add_job("day_rollover", time(3, 0), self.rollover, grace=timedelta(hours=23))
        bot.add_job("backup", time(3, 30), self.back_up, grace=timedelta(hours=23))
        bot.add_job("digest", time(8, 0), self.digest, grace=timedelta(hours=6))
        bot.add_job("recap", time(19, 0), self.weekly_recap, grace=timedelta(hours=28, minutes=59), weekday=6)
        try:
            await self.back_up(bot.today())
            _reconcile(bot.conn, bot.today())
        except Exception:
            log.exception("startup upkeep failed")

    async def refresh(self) -> None:
        """Edit the one dashboard message, posting a new one if it is gone."""
        async with self.lock:
            bot = self.bot
            channel = bot.home_channel("dashboard")
            if channel is None:
                return
            today = bot.today()
            _reconcile(bot.conn, today)
            embed, view = dashboard_embed(bot.conn, today), dashboard_view(bot.conn, today)
            message_id = db.get_setting(bot.conn, "dashboard:message")
            if message_id:
                try:
                    await channel.get_partial_message(int(message_id)).edit(embed=embed, view=view, attachments=[wilson_file(bot)])
                    return
                except discord.NotFound:
                    pass
            message = await channel.send(embed=embed, view=view, file=wilson_file(bot))
            db.set_setting(bot.conn, "dashboard:message", message.id)
            try:
                await message.pin()
            except discord.HTTPException:
                log.info("couldn't pin the dashboard; pin it by hand if you like")

    async def back_up(self, day: date) -> None:
        await asyncio.to_thread(backup.backup, self.bot.cfg.db_path, day)

    async def rollover(self, day: date) -> None:
        bot = self.bot
        today = bot.today()
        _reconcile(bot.conn, today)
        dreams.settle(bot.conn, today - timedelta(days=1))
        expired = store.expire(bot.conn, bot.now())
        if expired:
            rows = [f"• {r['name']}: {r['cost']} pts back to {db.member_name(bot.conn, r['buyer'])}" for r in expired]
            await bot.post("home", "⏳ These rewards waited two weeks, so the points are back:\n" + ui.lines(rows, 1800))
        bot.refresh_dashboard()

    async def digest(self, day: date) -> None:
        bot = self.bot
        today = bot.today()
        members = db.members(bot.conn)
        if not members:
            return
        _reconcile(bot.conn, today)
        dreams.settle(bot.conn, today - timedelta(days=1))  # in case the 3 AM job was missed
        ping = [m["user_id"] for m in members if not away.is_away(bot.conn, m["user_id"], today)]
        embed, held = digest_embed(bot.conn, today), []
        embeds, files = [embed], []
        if dream := dreams.untold(bot.conn):
            page, postcard = dream_page(bot.conn, dream)
            embeds.append(page)
            files.append(postcard)
        for note in notes.due(bot.conn, today):
            name = ui.clip(f"💌 Wilson carried a note from {db.member_name(bot.conn, note['sender'])}", 256)
            value = ui.clip(discord.utils.escape_markdown(note["text"]), 1024)
            if sum(map(len, embeds)) + len(name) + len(value) > 6000 or len(embed.fields) >= 25:
                break  # the rest go out tomorrow
            embed.insert_field_at(len(held), name=name, value=value, inline=False)
            held.append(note["id"])
        if url := await wilson_url(bot):
            embed.set_thumbnail(url=None)
            embed.set_image(url=url)
        else:
            files.append(wilson_file(bot))
        sent = await bot.post("home", ping=ping, embeds=embeds, files=files)
        if sent is None and bot.home_channel("home"):
            raise RuntimeError("the digest was not posted")  # the job runner retries
        if sent is not None:
            notes.mark_delivered(bot.conn, held)
            if dream:
                dreams.mark_told(bot.conn, dream["day"])
        bot.refresh_dashboard()

    async def recap_message(self, day: date, final: bool) -> tuple[discord.Embed, list[discord.File]]:
        bot = self.bot
        data = recap.week(bot.conn, day)
        start, end = data["start"], data["end"]
        heading = "📊 Week in review" if final else "📊 This week so far"
        embed = ui.embed(f"{heading}: {start:%b} {start.day} to {end:%b} {end.day}",
                         ui.lines([*recap.lines(data, final), "", f"🐶 {wilson.line('recap', start.toordinal() // 7)}"], 4096))
        # one combined line of bars: side by side would read as a ranking
        series = {"Together": together([p["daily"] for p in data["people"]])}
        minutes = {"Together": together([fitness.weekly_minutes(bot.conn, p["user_id"], day) for p in data["people"]])}
        files = []
        try:
            files.append(await bot.render(charts.points_by_day, series, filename="points.png"))
            files.append(await bot.render(charts.workout_minutes, minutes, filename="workouts.png"))
        except Exception:
            log.exception("recap chart failed")  # the words still go out
        return embed, files

    async def weekly_recap(self, day: date) -> None:
        bot = self.bot
        if not db.members(bot.conn):
            return
        paid = recap.award(bot.conn, day, bot.now())
        data = recap.week(bot.conn, day)
        if not (data["total"] or data["chores"] or data["workouts"] or data["meals"]):
            return
        embed, files = await self.recap_message(day, final=True)
        if await bot.post("home", embed=embed, files=files) is None and bot.home_channel("home"):
            raise RuntimeError("the recap was not posted")  # the job runner retries
        for user_id in paid:
            await household.announce(bot, user_id)
        bot.refresh_dashboard()

    @app_commands.command(name="recap", description="How this week is going so far")
    async def recap_command(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        embed, files = await self.recap_message(self.bot.today(), final=False)
        await interaction.followup.send(embed=embed, files=files)


async def setup(bot):
    await bot.add_cog(Dashboard(bot))
