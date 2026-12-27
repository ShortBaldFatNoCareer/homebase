"""The live dashboard message, the morning digest, the Sunday recap and the nightly upkeep."""
import asyncio
import logging
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import ActionRow, Container, MediaGallery, Section, Separator, TextDisplay

from .. import charts, ui
from ..core import away, backup, bills, care, chores, db, dreams, events, fitness, groceries, meals, notes, points, projects, recap, store, wilson
from . import household
from .bills import PaidButton
from .chores import DoneButton, PickButton
from .fitness import LogWorkoutButton
from .meals import CookedButton
from .more import MoreButton
from .photos import wilson_url
from .quick import AddButton, PlanDinnerButton
from .store import OpenStoreButton
from .wilson import WilsonButton, dream_page, wilson_file

log = logging.getLogger("homebase")
esc = discord.utils.escape_markdown

MAX_DONE_BUTTONS = 12  # with Pick for me at the end, these still fit in three rows
FORMAT = "v2"  # the dashboard was an embed before this; a message can't change over, so the old one is replaced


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
        line = f"-# **{esc(member['name'])}**: level {points.level(points.xp(conn, uid))} · {points.balance(conn, uid)} pts"
        streak = points.streak(conn, uid, today)
        if streak:
            line += f" · 🔥 {streak} day{'' if streak == 1 else 's'}"
        out.append(line)
    return out


def _head(conn, today: date, due: list[dict]) -> str:
    """The date, Wilson, and how the day is going."""
    mood = wilson.mood(conn, today)
    feeling = "has the zoomies" if mood["key"] == "zoomies" else f"is {mood['label'].lower()}"
    done = _chores_done(conn, today)
    if away.household_away(conn, today):
        progress = "🧳 Away from home. Chores are paused and waiting for your return."
    elif done or due:
        progress = f"{done} of {done + len(due)} chores done today"
    else:
        progress = "No chores on the list today."
    out = [f"## {today:%A, %B} {today.day}", f"🐶 **Wilson {feeling}**",
           ui.lines([esc(r) for r in care.day_lines(conn, today)], 800), progress]
    if any(c["overdue"] for c in due):
        out.append("-# 🕓 Some of these are waiting from before")
    return "\n".join(out)


def _chore_rows(conn, due: list[dict]) -> list[discord.ui.Item]:
    buttons = []
    for chore in due[:MAX_DONE_BUTTONS]:
        who = f" · {db.member_name(conn, chore['assignee'])}" if chore["assignee"] else ""
        buttons.append(DoneButton(chore["id"], chore["rev"], f"{chore['name']} · {chore['points']}{who}"))
    if len(due) > 1:  # with one, there is nothing to decide
        buttons.append(PickButton())
    rows = [ActionRow(*buttons[i:i + 5]) for i in range(0, len(buttons), 5)]
    if len(due) > MAX_DONE_BUTTONS:
        rows.append(TextDisplay(f"-# and {len(due) - MAX_DONE_BUTTONS} more in ☰ More > All chores"))
    return rows


def _today(bot, today: date) -> list[discord.ui.Item]:
    """Dinner, one bill to pay, and short lines for the rest."""
    conn, out = bot.conn, []
    dinner = meals.find(conn, today, "dinner")
    if dinner:
        text = TextDisplay(ui.clip(esc(meals.summary(conn, today)[0]), 300))
        out.append(text if dinner["cooked_by"] else Section(text, accessory=CookedButton(dinner["id"])))
    elif not away.household_away(conn, today):
        out.append(Section(TextDisplay("🍽️ No dinner planned yet"), accessory=PlanDinnerButton()))
    bill = next((b for b in bills.open_instances(conn) if b["due"] <= today.isoformat()), None)
    if bill:
        due = date.fromisoformat(bill["due"])
        when = "due today" if due == today else f"still open from {due:%b} {due.day}"
        out.append(Section(TextDisplay(f"🧾 {esc(bill['name'])} {bills.money(bill['cents'])}, {when}"),
                           accessory=PaidButton(bill["bill_id"], bill["id"], bill["rev"])))
    # each kind has its own budget, so a long one can't push the others out
    kinds = ((bills.summary(conn, today, skip=bill["id"] if bill else None), 400), (events.summary(conn, today), 500),
             (projects.summary(conn, today), 300), (fitness.summary(conn, today), 300))
    rows = [ui.lines([esc(r) for r in found], budget) for found, budget in kinds if found]
    count = groceries.open_count(conn)
    if count:
        rows.append(f"🛒 {count} thing{'' if count == 1 else 's'} to get in {bot.where('groceries')}")
    if rows:
        out.append(TextDisplay("\n".join(rows)))
    return [Separator(), TextDisplay("**Today**"), *out] if out else []


def _together(conn, today: date) -> list[discord.ui.Item]:
    """What belongs to both of you, then a small line each."""
    out, week, goal, waiting = [], recap.week(conn, today), store.active_goal(conn), store.pending(conn)
    if week["target"] is not None:
        out.append(f"🤝 This week {bar(week['toward'], week['target'])} {week['toward']} of {week['target']}{' 🎉' if week['met'] else ''}")
    if dream := dreams.line(conn, today):
        out.append(dream)
    if goal:
        out.append(f"🎯 {ui.clip(esc(goal['name']), 160)} {bar(goal['total'], goal['target'])} {goal['total']} of {goal['target']}")
    if waiting:
        more = f" and {len(waiting) - 3} more" if len(waiting) > 3 else ""
        out.append(f"🎁 Waiting to happen: {ui.clip(esc(', '.join(r['name'] for r in waiting[:3])), 300)}{more}")
    out += _points_lines(conn, today)
    return [Separator(), TextDisplay("\n".join(["**Together**", *out]))] if out else []


def dashboard_view(bot, today: date) -> discord.ui.LayoutView:
    """The whole dashboard as one message. At its fullest it is 38 of the 40 components Discord allows."""
    conn = bot.conn
    due = chores.due(conn, today)
    rows = _chore_rows(conn, due)
    return ui.persistent_layout(Container(
        MediaGallery(discord.MediaGalleryItem("attachment://wilson.png", description="Wilson")),
        TextDisplay(_head(conn, today, due)),
        *([Separator(), *rows] if rows else []),
        *_today(bot, today),
        *_together(conn, today),
        ActionRow(WilsonButton(), AddButton(), LogWorkoutButton(), OpenStoreButton(), MoreButton()),
        accent_color=ui.COLOR))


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
        """Edit the one dashboard message, posting a new one if it is gone or still the old embed."""
        async with self.lock:
            bot, conn = self.bot, self.bot.conn
            channel = bot.home_channel("dashboard")
            if channel is None:
                return
            today = bot.today()
            _reconcile(conn, today)
            view, current = dashboard_view(bot, today), db.get_setting(conn, "dashboard:message")
            usable = current and db.get_setting(conn, "dashboard:format") == FORMAT
            if usable:
                try:
                    await channel.get_partial_message(int(current)).edit(
                        view=view, attachments=[wilson_file(bot, banner=True)], allowed_mentions=discord.AllowedMentions.none())
                except discord.NotFound:
                    usable = False
            if not usable:
                # the nonce makes Discord hand back the same message if we stop before its id is stored and post again
                message = await channel.send(view=view, file=wilson_file(bot, banner=True), silent=True, nonce=f"dash{current}")
                with db.tx(conn):
                    db.set_setting(conn, "dashboard:message", message.id)
                    db.set_setting(conn, "dashboard:format", FORMAT)
                    db.set_setting(conn, "dashboard:replaced", current or "")
            await self._tidy(channel)

    async def _tidy(self, channel: discord.TextChannel) -> None:
        """Pin a new dashboard and delete the one it replaced. Tried on every refresh until both are done."""
        conn = self.bot.conn
        old = db.get_setting(conn, "dashboard:replaced")
        if old is None:
            return
        try:
            await channel.get_partial_message(int(db.get_setting(conn, "dashboard:message"))).pin()
            async for message in channel.history(limit=5):
                if message.type is discord.MessageType.pins_add:  # Discord's own notice about the pin
                    await message.delete()
        except discord.HTTPException:
            log.info("couldn't pin the dashboard; pin it by hand if you like")
        if old:
            try:
                await channel.get_partial_message(int(old)).delete()
            except discord.NotFound:
                pass
        conn.execute("DELETE FROM settings WHERE key='dashboard:replaced'")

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
        await self.show_recap(interaction)

    async def show_recap(self, interaction: discord.Interaction, *, private: bool = False) -> None:
        await interaction.response.defer(ephemeral=private, thinking=True)
        embed, files = await self.recap_message(self.bot.today(), final=False)
        await interaction.followup.send(embed=embed, files=files, ephemeral=private)


async def setup(bot):
    await bot.add_cog(Dashboard(bot))
    bot.add_dynamic_items(MoreButton)
