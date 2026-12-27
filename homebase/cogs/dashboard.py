"""The live dashboard message, the morning digest, the Sunday recap and the nightly upkeep."""
import asyncio
import logging
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import ActionRow, Container, MediaGallery, Section, Separator, TextDisplay

from .. import cards, ui
from ..core import away, backup, bills, care, chores, db, dreams, events, fitness, groceries, meals, notes, points, projects, recap, store, wilson
from . import household
from .bills import PaidButton, owed_line
from .chores import DoneButton, PickButton
from .fitness import LogWorkoutButton
from .meals import CookedButton
from .more import ChangeChoreButton, MoreButton, UndoLastButton
from .photos import wilson_url
from .quick import AddButton, PlanDinnerButton
from .wilson import WilsonButton, dream_page, wilson_file

log = logging.getLogger("homebase")
esc = discord.utils.escape_markdown

MAX_DONE_BUTTONS = 12  # with Pick for me at the end, these still fit in three rows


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
        buttons.append(DoneButton(chore["id"], chore["rev"], f"{chore['name']} · {chore['points']} pts{who}"))
    if len(due) > 1:  # with one, there is nothing to decide
        buttons.append(PickButton())
    rows = [ActionRow(*buttons[i:i + 5]) for i in range(0, len(buttons), 5)]
    if len(due) > MAX_DONE_BUTTONS:
        rows.append(TextDisplay(f"-# and {len(due) - MAX_DONE_BUTTONS} more in ☰ More > All chores"))
    return rows


def _calendar_room(bot, today: date, shown: bool) -> str:
    """The way to the calendar, under the lines about today and tomorrow if any are `shown`."""
    room = bot.where("calendar")
    if shown:
        return f"📅 More in {room}"
    if events.ahead(bot.conn, today):
        return f"📅 Nothing today or tomorrow. More in {room}"
    return f"📅 Nothing planned. Add something in {room}"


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
    owed, dates, *rest = (ui.lines([esc(r) for r in found], budget, "") for found, budget in kinds)
    rows = [r for r in (owed, dates, _calendar_room(bot, today, bool(dates)), *rest) if r]
    if line := owed_line(conn):
        rows.append(f"⚖️ {line}. More in {bot.where('bills')}")
    count = groceries.open_count(conn)
    if count:
        rows.append(f"🛒 {count} thing{'' if count == 1 else 's'} to get in {bot.where('groceries')}")
    return [Separator(), TextDisplay("**Today**"), *out, TextDisplay("\n".join(rows))]


def _together(bot, today: date) -> list[discord.ui.Item]:
    """What belongs to both of you, then a small line each."""
    conn = bot.conn
    out, week, goal, waiting = [], recap.week(conn, today), store.active_goal(conn), store.pending(conn)
    if week["target"] is not None:
        out.append(f"🤝 This week: {week['toward']} of {week['target']} pts{' 🎉' if week['met'] else ''}\n{ui.bar(week['toward'], week['target'])}")
    if dream := dreams.line(conn, today):
        out.append(dream)
    if goal:
        out.append(f"🎯 {ui.clip(esc(goal['name']), 160)}: {goal['total']} of {goal['target']} pts\n{ui.bar(goal['total'], goal['target'])}")
    if waiting:
        more = f" and {len(waiting) - 3} more" if len(waiting) > 3 else ""
        out.append(f"🎁 Waiting to happen: {ui.clip(esc(', '.join(r['name'] for r in waiting[:3])), 300)}{more}")
    if people := db.members(conn):
        have = " · ".join(f"{esc(m['name'])} {points.balance(conn, m['user_id'])} pts" for m in people)
        out.append(f"💰 To spend in {bot.where('rewards')}: {have}")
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
        *_together(bot, today),
        ActionRow(WilsonButton(), AddButton(), LogWorkoutButton(), UndoLastButton(), MoreButton()),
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
        bot.refreshers.append(self.refresh)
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
        """Bring the one dashboard message up to date."""
        async with self.lock:
            bot = self.bot
            if bot.home_channel("dashboard") is None:
                return
            today = bot.today()
            _reconcile(bot.conn, today)
            await ui.keep_message(bot, "dashboard", dashboard_view(bot, today), lambda: [wilson_file(bot, banner=True)])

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
        card = recap.card(data)
        try:
            files = [await bot.render(cards.week, *card, filename="week.png", alt=cards.week_alt(*card))]
            embed.set_image(url="attachment://week.png")
        except Exception:
            log.exception("recap card failed")  # the words still go out
            files, embed.description = [], ui.clip(f"{cards.week_alt(*card)}\n\n{embed.description}", 4096)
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
    bot.add_dynamic_items(ChangeChoreButton, MoreButton, UndoLastButton)
