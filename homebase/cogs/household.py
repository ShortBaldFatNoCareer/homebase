"""/setup, /join, /me, /away, and the shared level-up and achievement announcements."""
import logging
from datetime import timedelta
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from .. import ui
from ..bot import CHANNELS, HomebaseBot
from ..core import achievements, away, db, household, points
from ..core.errors import UserError

log = logging.getLogger("homebase")

CATEGORY = "🐾 Wilson's House"
NEEDS = ("view_channel", "send_messages", "manage_channels", "manage_roles")
NO_PERMS = ("I need the View Channels, Send Messages, Manage Channels and Manage Roles permissions. "
            "Give them to my role in Server Settings, then run /setup again.")


async def announce(bot: HomebaseBot, user_id: int) -> None:
    """Post any new level or achievement to #home. Never raises."""
    try:
        name = discord.utils.escape_markdown(db.member_name(bot.conn, user_id))
        level = points.level(points.xp(bot.conn, user_id))
        # the stored level only rises, so undo and redo can't announce it twice
        if level > int(db.get_setting(bot.conn, f"level:{user_id}", "1")):
            db.set_setting(bot.conn, f"level:{user_id}", level)
            await bot.post("home", f"🆙 {name} reached level {level}!")
        for title, description in achievements.check(bot.conn, user_id, bot.today()):
            await bot.post("home", f"🏅 {name} earned **{title}**. {description}")
    except Exception:
        log.exception("could not announce progress")


async def _overwrites(bot: HomebaseBot, guild: discord.Guild, channel: str) -> dict:
    out = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    for row in db.members(bot.conn):
        try:
            member = await guild.fetch_member(row["user_id"])
        except discord.NotFound:
            continue
        out[member] = discord.PermissionOverwrite(view_channel=True, send_messages=channel != "dashboard")
    return out


async def sync_channels(bot: HomebaseBot, guild: discord.Guild, *, create: bool) -> None:
    """Bring the category and channels up to date. With create=True, make whatever is missing."""
    have = guild.me.guild_permissions
    if not all(getattr(have, name) for name in NEEDS):
        raise UserError(NO_PERMS)
    try:
        category = None
        for name in ("category", *CHANNELS):
            stored = db.get_setting(bot.conn, f"channel:{name}")
            channel = guild.get_channel(int(stored)) if stored else None
            if channel is not None:
                await channel.edit(overwrites=await _overwrites(bot, guild, name))
            elif create:
                overwrites = await _overwrites(bot, guild, name)
                if name == "category":
                    channel = await guild.create_category(CATEGORY, overwrites=overwrites)
                else:
                    channel = await guild.create_text_channel(name, category=category, overwrites=overwrites)
                db.set_setting(bot.conn, f"channel:{name}", channel.id)
            if name == "category":
                category = channel
    except discord.Forbidden:
        raise UserError(NO_PERMS) from None


class StarterView(ui.GatedView):
    @discord.ui.button(label="Load starter chores and rewards", emoji="✨", style=discord.ButtonStyle.primary)
    async def load(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from ..core import chores, store

        bot: HomebaseBot = interaction.client
        added_chores = chores.starter(bot.conn, bot.today())
        added_rewards = store.starter(bot.conn)
        bot.refresh_dashboard()
        if added_chores or added_rewards:
            text = "✨ Starter chores and rewards are in. Change anything you like with /chore and /store."
        else:
            text = "You already have chores and rewards, so I left them as they are."
        await interaction.response.edit_message(content=text, view=None)


def _bar(done: int, size: int) -> str:
    filled = done * 10 // size
    return "▰" * filled + "▱" * (10 - filled)


class Household(commands.Cog):
    def __init__(self, bot: HomebaseBot):
        self.bot = bot

    @app_commands.command(description="Create the household channels")
    @app_commands.default_permissions(manage_guild=True)
    async def setup(self, interaction: discord.Interaction) -> None:
        if not interaction.permissions.manage_guild:
            raise UserError("You need the Manage Server permission to run /setup.")
        await interaction.response.defer(ephemeral=True)
        await sync_channels(self.bot, interaction.guild, create=True)
        self.bot.refresh_dashboard()
        await interaction.followup.send(
            "🏠 Your channels are ready.\n"
            "1. If you haven't yet, run /join, then /join with your partner picked.\n"
            "2. Tap the button below for a few chores and rewards to start with.\n"
            "3. See your points any time with /me.",
            view=StarterView(timeout=86400), ephemeral=True)  # they may /join first

    @app_commands.command(description="Join the household, or add your partner")
    @app_commands.describe(partner="Leave empty to add yourself")
    async def join(self, interaction: discord.Interaction, partner: discord.Member | None = None) -> None:
        person = partner or interaction.user
        if person.bot:
            raise UserError("Bots can't join the household.")
        actor = interaction.user
        manage = interaction.permissions.manage_guild
        with db.tx(self.bot.conn):
            # the first person may name their partner straight away: that joins both
            if not db.members(self.bot.conn) and person.id != actor.id:
                household.join(self.bot.conn, actor.id, actor.id, actor.display_name, self.bot.now(), manage)
            household.join(self.bot.conn, actor.id, person.id, person.display_name, self.bot.now(), manage)
        await interaction.response.defer()  # after the rules, so a refusal stays private
        note = ""
        try:
            await sync_channels(self.bot, interaction.guild, create=False)
        except (UserError, discord.HTTPException) as error:
            log.warning("could not update channel access: %s", error)
            note = "\nI couldn't update channel access. Run /setup to fix that."
        self.bot.refresh_dashboard()
        await interaction.followup.send(f"🏠 Welcome home, {discord.utils.escape_markdown(person.display_name)}!{note}")

    @app_commands.command(description="Your level, points and achievements")
    @app_commands.describe(chart="Add a graph of the last 14 days")
    async def me(self, interaction: discord.Interaction, chart: bool = False) -> None:
        await interaction.response.defer(ephemeral=True)
        user_id, today = interaction.user.id, self.bot.today()
        info = household.profile(self.bot.conn, user_id, today)
        embed = ui.embed(
            f"{info['name']}: level {info['level']}",
            f"{_bar(info['into_level'], info['level_size'])} {info['into_level']}/{info['level_size']} XP\n"
            f"💰 {info['balance']} points to spend\n🔥 {info['streak']} day streak")
        embed.add_field(name="Achievements", value=ui.lines(info["achievements"], empty="Your first one is on the way."), inline=False)
        history = [f"{row['delta']:+d} {discord.utils.escape_markdown(row['note'])}" for row in info["history"]]
        embed.add_field(name="Recent", value=ui.lines(history), inline=False)
        extra = {}
        if chart:
            from .. import charts

            series = {info["name"]: points.daily_earned(self.bot.conn, user_id, today - timedelta(days=13), today)}
            extra["file"] = await self.bot.render(charts.points_by_day, series)
            embed.set_image(url="attachment://chart.png")
        await interaction.followup.send(embed=embed, ephemeral=True, **extra)

    @app_commands.command(name="away", description="Pause chores and streaks while you're away")
    @app_commands.describe(who="Just you, or everyone", start="First day, like today or 1/15", end="Last day away",
                           cancel="End time away now")
    async def away_(self, interaction: discord.Interaction, who: Literal["me", "household"] = "me",
                    start: str = "today", end: str | None = None, cancel: bool = False) -> None:
        conn, today = self.bot.conn, self.bot.today()
        user_id = interaction.user.id if who == "me" else None
        subject = discord.utils.escape_markdown(interaction.user.display_name) if who == "me" else "The household"
        if cancel:
            if not away.cancel(conn, user_id, today):
                raise UserError("There's no current or upcoming time away to cancel.")
            text = f"👋 Welcome back! {subject} is no longer marked away."
        else:
            if end is None:
                raise UserError("Add an end date, the last day you're away.")
            first = ui.parse_day(start, today)
            last = ui.parse_day(end, today)
            if last < first:  # "friday" to "monday" means the Monday after that Friday
                last = ui.parse_day(end, first)
            away.add(conn, user_id, first, last, today)
            text = f"🧳 {subject} is away {first:%a %b %d} to {last:%a %b %d}. Streaks are paused."
        if user_id is None:
            from ..core import chores

            chores.reconcile(conn, today)
        self.bot.refresh_dashboard()
        await interaction.response.send_message(text)


async def setup(bot: HomebaseBot) -> None:
    await bot.add_cog(Household(bot))
