"""/setup, /join, /me, /away, and the shared level-up and achievement announcements."""
import asyncio
import logging
from datetime import timedelta
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import Container, MediaGallery, TextDisplay

from .. import cards, charts, ui
from ..bot import BOARDS, CHANNELS, HomebaseBot
from ..core import achievements, away, chores, db, household, points, store
from ..core.errors import UserError
from .quick import AddButton, Field, Form, HelpButton, QuickModal

log = logging.getLogger("homebase")

CATEGORY = "🐾 Wilson's House"
# internal key -> (name, topic), used only when the channel is first made so renames stick
LOOKS = {
    "guide": ("📖・start-here", "How everything works, and the house rules."),
    "dashboard": ("✅・today", "Do things here. Tap what you did: chores, dinner, workouts and Wilson."),
    "calendar": ("📅・calendar", "What's coming up. Tap to add something."),
    "bills": ("🧾・bills", "Tap when a bill is paid, and see who owes whom."),
    "rewards": ("🎁・rewards", "Spend your points here."),
    "fitness": ("💪・workouts-and-food", "Log a workout, follow a plan, or write down what you ate."),
    "home": ("💬・chat", "Talk here. Wilson also posts what got done. New here? Open start-here, at the top."),
    "groceries": ("🛒・groceries", "The shopping list. Tap to add something or tick it off."),
    "photos": ("📸・photos", "Our pictures. Tap to add one."),
}
OLD_LOOKS = {  # what a room was called and said before, so that only words we wrote are replaced
    "dashboard": ("🐾・wilsons-spot", "Today at a glance, with Wilson. Tap the buttons."),
    "home": ("🏡・living-room", "What's happening at home. Chat away."),
    "groceries": ("🛒・groceries", "The shopping list. Tap things as they go in the cart."),
    "photos": ("📸・photo-wall", "Our pictures."),
}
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
            await bot.post("home", f"🆙 {name} reached level {level}!", file=ui.art("celebrate"))
        for code in achievements.check(bot.conn, user_id, bot.today()):
            title, description = achievements.ACHIEVEMENTS[code]
            badge = discord.File(ui.ASSETS / "badges" / f"{code}.png", description=f"A badge: {title}")
            await bot.post("home", f"🏅 {name} earned **{title}**. {description}", file=badge)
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
        out[member] = discord.PermissionOverwrite(view_channel=True, send_messages=channel not in BOARDS)
    return out


async def _make_channel(bot: HomebaseBot, guild: discord.Guild, name: str, category: discord.CategoryChannel | None):
    overwrites = await _overwrites(bot, guild, name)
    if name == "category":
        channel = await guild.create_category(CATEGORY, overwrites=overwrites)
    else:
        title, topic = LOOKS[name]
        # one we made but lost track of, by stopping halfway or going back to an older backup, is taken up again
        channel = (discord.utils.get(guild.text_channels, name=title, category=category)
                   or await guild.create_text_channel(title, topic=topic, category=category, overwrites=overwrites))
    db.set_setting(bot.conn, f"channel:{name}", channel.id)
    if name != "category":
        await _put_in_place(bot, guild, name, channel)
    return channel


async def _put_in_place(bot: HomebaseBot, guild: discord.Guild, name: str, channel: discord.TextChannel) -> None:
    """Move a room that was made after the others up from the bottom, where nobody would find it."""
    spot = CHANNELS.index(name)
    above, below = ([room for other in names if (room := bot.home_channel(other)) and room.category_id == channel.category_id]
                    for names in (CHANNELS[:spot], CHANNELS[spot + 1:]))
    if not below:
        return
    for fresh in await guild.fetch_channels():  # Discord may not have told us yet about a room we moved just now
        if known := guild.get_channel(fresh.id):
            known.position = fresh.position
    await channel.move(**({"after": above[-1]} if above else {"before": below[0]}))


async def add_new_rooms(bot: HomebaseBot) -> None:
    """Give a house that is already set up the rooms, names and descriptions an update brought. A room that was deleted stays away until /setup. Never raises."""
    async with bot.get_cog("Household").lock:
        guild, stored = bot.get_guild(bot.cfg.guild_id), db.get_setting(bot.conn, "channel:category")
        category = guild.get_channel(int(stored)) if guild and stored else None
        if category is None:
            return
        try:
            for name in CHANNELS:
                if db.get_setting(bot.conn, f"channel:{name}") is None:
                    await _make_channel(bot, guild, name, category)
                    bot.refresh_dashboard()
                elif (room := bot.home_channel(name)) and name in OLD_LOOKS:
                    pairs = zip(("name", "topic"), (room.name, room.topic), OLD_LOOKS[name], LOOKS[name])
                    if new := {field: look for field, now, old, look in pairs if now == old != look}:
                        await room.edit(**new, overwrites=await _overwrites(bot, guild, name))
        except discord.HTTPException:
            log.warning("could not bring the rooms up to date; run /setup", exc_info=True)


async def sync_channels(bot: HomebaseBot, guild: discord.Guild, *, create: bool) -> dict:
    """Bring the category and channels up to date. With create=True, make whatever is missing. Returns them by key."""
    async with bot.get_cog("Household").lock:
        return await _sync_channels(bot, guild, create)


async def _sync_channels(bot: HomebaseBot, guild: discord.Guild, create: bool) -> dict:
    have = guild.me.guild_permissions
    if not all(getattr(have, name) for name in NEEDS):
        raise UserError(NO_PERMS)
    made = {}
    try:
        category = None
        for name in ("category", *CHANNELS):
            stored = db.get_setting(bot.conn, f"channel:{name}")
            channel = guild.get_channel(int(stored)) if stored else None
            if channel is not None:
                await channel.edit(overwrites=await _overwrites(bot, guild, name))
            elif create:
                channel = await _make_channel(bot, guild, name, category)
            if name == "category":
                category = channel
            made[name] = channel
    except discord.Forbidden:
        raise UserError(NO_PERMS) from None
    return made


async def welcome(bot: HomebaseBot, channel: discord.TextChannel) -> None:
    """Post and pin the one how-it-works message, again if it was deleted. Never raises."""
    text = ("**Welcome home!** 🐾\n"
            "Tap **➕ Add** to put in a chore, dinner, shopping, an event, a bill or a project task.\n"
            f"Tick things off in {bot.where('dashboard')} to earn points.\n"
            f"The more you two get done, the livelier Wilson gets. {bot.where('guide')} and **❓ Help** show the rest.")
    try:
        if old := db.get_setting(bot.conn, "welcome:message"):
            try:
                await channel.fetch_message(int(old))
                return
            except discord.NotFound:
                pass
        message = await channel.send(text, file=ui.art("welcome"), view=ui.persistent(AddButton(), HelpButton()))
        db.set_setting(bot.conn, "welcome:message", message.id)
        await message.pin()
    except discord.HTTPException:
        log.warning("could not post or pin the welcome message", exc_info=True)


async def join_house(interaction: discord.Interaction, person: discord.abc.User) -> None:
    """The one set of joining rules, for /join and the setup buttons."""
    bot: HomebaseBot = interaction.client
    if person.bot:
        raise UserError("Bots can't join the household.")
    actor = interaction.user
    manage = interaction.permissions.manage_guild
    with db.tx(bot.conn):
        # the first person may name their partner straight away: that joins both
        if not db.members(bot.conn) and person.id != actor.id:
            household.join(bot.conn, actor.id, actor.id, actor.display_name, bot.now(), manage)
        household.join(bot.conn, actor.id, person.id, person.display_name, bot.now(), manage)
    await interaction.response.defer(ephemeral=ui.on_board(interaction))  # after the rules, so a refusal stays private
    note = ""
    try:
        await sync_channels(bot, interaction.guild, create=False)
    except (UserError, discord.HTTPException) as error:
        log.warning("could not update channel access: %s", error)
        note = "\nI couldn't update channel access. Run /setup to fix that."
    bot.refresh_dashboard()
    look = f" {bot.where('guide')} shows you around." if bot.home_channel("guide") else ""
    await ui.tell_both(interaction, f"🏠 Welcome home, {discord.utils.escape_markdown(person.display_name)}!{look}{note}", picture="wag")


class SetupView(ui.GatedView):
    """Under /setup's private reply. Its presser may not have joined yet, so joining has its own rules."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.guild_id == interaction.client.cfg.guild_id

    @discord.ui.button(label="Join the house", emoji="🏠", style=discord.ButtonStyle.success)
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await join_house(interaction, interaction.user)

    @discord.ui.button(label="Load starter chores & rewards", emoji="✨", style=discord.ButtonStyle.primary)
    async def load(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot: HomebaseBot = interaction.client
        if not bot.is_member(interaction.user.id):
            await interaction.response.send_message("Tap 🏠 Join the house first, then load these.", ephemeral=True)
            return
        added_chores = chores.starter(bot.conn, bot.today())
        added_rewards = store.starter(bot.conn)
        bot.refresh_dashboard()
        if added_chores or added_rewards:
            text = f"✨ Starter chores and rewards are in. Head to {bot.where('home')} and tap ❓ Help any time."
        else:
            text = "You already have chores and rewards, so I left them as they are."
        button.disabled = True
        await interaction.response.edit_message(content=text, view=self)

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="Add your partner")
    async def partner(self, interaction: discord.Interaction, select: discord.ui.UserSelect) -> None:
        await join_house(interaction, select.values[0])


async def show_me(interaction: discord.Interaction, chart: bool = False) -> None:
    bot: HomebaseBot = interaction.client
    await interaction.response.defer(ephemeral=True, thinking=True)
    user_id, today = interaction.user.id, bot.today()
    info = household.profile(bot.conn, user_id, today)
    card = (info["name"], info["level"], info["into_level"], info["level_size"], info["balance"], info["days"], info["streak"],
            info["badges"], info["upcoming"])
    files = [await bot.render(cards.me, *card, filename="me.png", alt=cards.me_alt(*card))]
    if chart:
        series = {info["name"]: points.daily_earned(bot.conn, user_id, today - timedelta(days=13), today)}
        files.append(await bot.render(charts.points_by_day, series))
    words = [f"🔥 {info['run']} days in a row" if info["run"] > 1 else "",
             " · ".join(achievements.ACHIEVEMENTS[code][0] for code in info["badges"])]
    history = [f"{row['delta']:+d} {discord.utils.escape_markdown(row['note'])}" for row in info["history"]]
    await interaction.followup.send(ephemeral=True, files=files, view=ui.persistent_layout(Container(
        *(MediaGallery(discord.MediaGalleryItem(f"attachment://{file.filename}", description=file.description)) for file in files),
        *(TextDisplay(line) for line in words if line),
        TextDisplay(ui.lines(["**Lately**", *history], 1500) if history else "Tap something you did and your points start here."),
        TextDisplay(f"-# Spend points in {bot.where('rewards')}. Levels count all you ever earned, so spending never lowers yours."),
        accent_color=ui.COLOR)))


def _away_changed(bot: HomebaseBot) -> None:
    chores.reconcile(bot.conn, bot.today())  # chores move with the household's time away
    bot.refresh_dashboard()


async def go_away(interaction: discord.Interaction, everyone: bool, start: str, end: str) -> None:
    bot, today = interaction.client, interaction.client.today()
    first = ui.parse_day(start, today)
    last = ui.parse_day(end, today)
    if last < first:  # "friday" to "monday" means the Monday after that Friday
        last = ui.parse_day(end, first)
    away.add(bot.conn, None if everyone else interaction.user.id, first, last, today)
    _away_changed(bot)
    await ui.tell_both(interaction, f"🧳 {_subject(interaction, everyone)} is away {first:%a %b %d} to {last:%a %b %d}. Streaks are paused.")


async def come_home(interaction: discord.Interaction, everyone: bool) -> None:
    bot = interaction.client
    if not away.cancel(bot.conn, None if everyone else interaction.user.id, bot.today()):
        raise UserError("There's no current or upcoming time away to cancel.")
    _away_changed(bot)
    await ui.tell_both(interaction, f"👋 Welcome back! {_subject(interaction, everyone)} is no longer marked away.")


def _subject(interaction: discord.Interaction, everyone: bool) -> str:
    return "The household" if everyone else discord.utils.escape_markdown(interaction.user.display_name)


async def _save_away(interaction: discord.Interaction, who: str, end: str) -> None:
    if who.casefold() not in ("", "me", "both"):
        raise UserError("Who's away? Type me or both.")
    await go_away(interaction, who.casefold() == "both", "today", end)


AWAY_FORM = Form("Time away", (Field("Who? me or both", "Empty means just you", max_length=10),
                               Field("Last day away", "sunday or 1/15", True, 20)), _save_away)


async def open_away(interaction: discord.Interaction) -> None:
    """A form to mark time away, or the way home for someone who already is."""
    bot, today = interaction.client, interaction.client.today()
    if away.is_away(bot.conn, interaction.user.id, today):
        everyone = away.household_away(bot.conn, today)
        await interaction.response.send_message(f"🧳 {'Everyone is' if everyone else 'You are'} marked away. Home early?",
                                                view=ComeHomeView(everyone), ephemeral=True)
    else:
        await interaction.response.send_modal(QuickModal(AWAY_FORM))


class ComeHomeView(ui.GatedView):
    def __init__(self, everyone: bool):
        super().__init__()
        self.everyone = everyone

    @discord.ui.button(label="Yes, back home", emoji="👋", style=discord.ButtonStyle.success)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await come_home(interaction, self.everyone)


class Household(commands.Cog):
    def __init__(self, bot: HomebaseBot):
        self.bot = bot
        self.lock = asyncio.Lock()  # one at a time makes or changes rooms, so none is made twice

    @commands.Cog.listener()
    async def on_ready(self) -> None:  # again after a long disconnect
        await add_new_rooms(self.bot)

    @app_commands.command(description="Create the household channels")
    @app_commands.default_permissions(manage_guild=True)
    async def setup(self, interaction: discord.Interaction) -> None:
        if not interaction.permissions.manage_guild:
            raise UserError("You need the Manage Server permission to run /setup.")
        await interaction.response.defer(ephemeral=True)
        made = await sync_channels(self.bot, interaction.guild, create=True)
        await welcome(self.bot, made["home"])
        self.bot.refresh_dashboard()
        await interaction.followup.send(
            "🏠 Your rooms are ready.\n"
            "1. Tap **Join the house**.\n"
            "2. Pick your partner in the list. Invite them to this server first.\n"
            "3. Load a few chores and rewards to start with.\n"
            f"Then head to {self.bot.where('home')}.",
            view=SetupView(timeout=86400), ephemeral=True)

    @app_commands.command(description="Join the household, or add your partner")
    @app_commands.describe(partner="Leave empty to add yourself")
    async def join(self, interaction: discord.Interaction, partner: discord.Member | None = None) -> None:
        await join_house(interaction, partner or interaction.user)

    @app_commands.command(description="Your level, points and achievements")
    @app_commands.describe(chart="Add a graph of the last 14 days")
    async def me(self, interaction: discord.Interaction, chart: bool = False) -> None:
        await show_me(interaction, chart)

    @app_commands.command(name="away", description="Pause chores and streaks while you're away")
    @app_commands.describe(who="Just you, or everyone", start="First day, like today or 1/15", end="Last day away",
                           cancel="End time away now")
    async def away_(self, interaction: discord.Interaction, who: Literal["me", "household"] = "me",
                    start: str = "today", end: str | None = None, cancel: bool = False) -> None:
        if cancel:
            await come_home(interaction, who == "household")
        elif end is None:
            raise UserError("Add an end date, the last day you're away.")
        else:
            await go_away(interaction, who == "household", start, end)


async def setup(bot: HomebaseBot) -> None:
    await bot.add_cog(Household(bot))
