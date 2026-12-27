"""Shared Discord building blocks. Every button, view and modal goes through these so the member gate always applies."""
import asyncio
import logging
from collections.abc import Callable
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from . import icons
from .bot import BOARDS, report_error, say
from .core import db
from .core.errors import UserError

log = logging.getLogger("homebase")

COLOR = discord.Color(0xE76624)  # the orange of the cards
FORMAT = "v2"  # the dashboard was an embed before this; a message can't change over, so the old one is replaced


ASSETS = Path(__file__).parent / "assets"
ART = {  # name -> (file, what it shows). For the moments that deserve one, so that they stay special.
    "allclear": ("scenes/allclear.png", "Wilson resting on a picnic blanket"),
    "bills": ("rooms/bills.png", "Bills. Wilson at his desk"),
    "fitness": ("rooms/fitness.png", "Fitness. Wilson lifting a tiny dumbbell"),
    "goal": ("scenes/goal.png", "Wilson on a hilltop with a paw print flag"),
    "groceries": ("rooms/groceries.png", "Groceries. Wilson with the shopping"),
    "guide": ("rooms/start-here.png", "Start here. Wilson with a map, ready to show you around"),
    "photos": ("rooms/photos.png", "Photos. Wilson taking a picture"),
    "rewards": ("rooms/rewards.png", "Rewards. Wilson popping out of a present"),
    "night": ("scenes/night.png", "Wilson asleep under his blanket"),
    "welcome": ("scenes/welcome.png", "Wilson waving at the front door"),
    "celebrate": ("animated/celebrate.gif", "Wilson jumping for joy"),
    "pet": ("animated/pet.gif", "Wilson being petted"),
    "wag": ("animated/wag.gif", "Wilson wagging his tail"),
    "zoomies": ("animated/zoomies.gif", "Wilson running in circles"),
}


def art(name: str) -> discord.File:
    """A new file each time, because sending one uses it up."""
    path, shows = ART[name]
    return discord.File(ASSETS / path, description=shows)


class GatedButton(discord.ui.DynamicItem[discord.ui.Button], template=r"hb:unused"):
    """Persistent button that survives restarts.

        class DoneButton(GatedButton, template=r"hb:chore:done:(?P<id>\\d+):(?P<rev>\\d+)"):
            def __init__(self, id, rev, label="Done"):
                super().__init__(discord.ui.Button(label=label[:80], custom_id=f"hb:chore:done:{id}:{rev}"))
                self.id_, self.rev = id, rev
            @classmethod
            async def from_custom_id(cls, interaction, item, match):
                return cls(int(match["id"]), int(match["rev"]), item.label or "Done")
            async def press(self, interaction): ...

    Register with bot.add_dynamic_items(DoneButton) in the cog's setup(). Put them only in persistent(...) views.
    """

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await interaction.client.allowed(interaction)

    async def callback(self, interaction: discord.Interaction) -> None:
        try:
            await self.press(interaction)
        except Exception as error:
            await report_error(interaction, error)

    async def press(self, interaction: discord.Interaction) -> None:
        raise NotImplementedError


def persistent(*items: discord.ui.Item) -> discord.ui.View:
    """A never-expiring view for GatedButtons. At most 25; extra items are dropped.

    It is returned already stopped, so discord.py only draws it: clicks are matched by the templates registered with
    add_dynamic_items. A tracked view gets a timeout on ephemeral messages, which can unregister those templates.
    """
    view = discord.ui.View(timeout=None)
    for item in items[:25]:
        view.add_item(item)
    icons.dress_view(view)
    view.stop()
    return view


def persistent_layout(*items: discord.ui.Item) -> discord.ui.LayoutView:
    """persistent() for a Components V2 message, which has no content or embeds. Stopped for the same reason.

    Discord allows 40 components, counting nested ones, and 4000 characters over all its TextDisplays.
    """
    view = discord.ui.LayoutView(timeout=None)
    for item in items:
        view.add_item(item)
    icons.dress_view(view)
    view.stop()
    return view


async def keep_message(bot, room: str, view: discord.ui.LayoutView, pictures: Callable[[], list[discord.File]], *, unchanged: bool = False) -> None:
    """Edit a room's one living message, or post and pin a new one if it is gone or still in the old format. One caller at a time.

    `unchanged` only checks that the message is still there.
    """
    conn, channel = bot.conn, bot.home_channel(room)
    current = db.get_setting(conn, f"{room}:message")
    usable = current and db.get_setting(conn, f"{room}:format") == FORMAT
    if usable:
        message = channel.get_partial_message(int(current))
        try:
            if unchanged:
                await message.fetch()
            else:
                await message.edit(view=view, attachments=pictures(), allowed_mentions=discord.AllowedMentions.none())
        except discord.NotFound:
            usable = False
    if not usable:
        # the nonce makes Discord hand back the same message if we stop before its id is stored and post again. Discord looks
        # for it in every room, so it has to say which one this is
        message = await channel.send(view=view, files=pictures(), silent=True, nonce=str(channel.id + int(current or 0)))
        with db.tx(conn):
            db.set_setting(conn, f"{room}:message", message.id)
            db.set_setting(conn, f"{room}:format", FORMAT)
            db.set_setting(conn, f"{room}:replaced", current or "")
    await _tidy(conn, channel, room)


async def _tidy(conn, channel: discord.TextChannel, room: str) -> None:
    """Pin a new living message and delete the one it replaced. Tried on every refresh until both are done."""
    old = db.get_setting(conn, f"{room}:replaced")
    if old is None:
        return
    try:
        await channel.get_partial_message(int(db.get_setting(conn, f"{room}:message"))).pin()
        async for message in channel.history(limit=5):
            if message.type is discord.MessageType.pins_add:  # Discord's own notice about the pin
                await message.delete()
    except discord.HTTPException:
        log.info("couldn't pin the message in #%s; pin it by hand if you like", room)
    if old:
        try:
            await channel.get_partial_message(int(old)).delete()
        except discord.NotFound:
            pass
    conn.execute("DELETE FROM settings WHERE key=?", (f"{room}:replaced",))


class Board(commands.Cog):
    """A room that is one living message under its header. Subclasses say which room, and draw() it."""

    room = ""

    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.shown, self.drawn = None, {}

    def draw(self) -> discord.ui.LayoutView:
        raise NotImplementedError

    async def drawings(self) -> dict[str, bytes]:
        """Pictures it draws itself, by file name. What they show must also be in the words, or a change goes unnoticed."""
        return {}

    async def cog_load(self) -> None:
        self.bot.refreshers.append(self.refresh)

    async def refresh(self) -> None:
        async with self.lock:
            if self.bot.home_channel(self.room) is None:
                return
            view = self.draw()
            shows = view.to_components()
            same = shows == self.shown
            drawn = self.drawn if same else await self.drawings()  # also when nothing changed: a deleted message is posted anew
            await keep_message(self.bot, self.room, view, unchanged=same, pictures=lambda: [
                art(self.room), *(discord.File(BytesIO(png), name) for name, png in drawn.items())])
            self.shown, self.drawn = shows, drawn  # only now, so that what Discord refused is tried again


def bar(done: int, total: int) -> str:
    """Ten pieces. The first one fills as soon as anything is done, the last only at the end. Give it a line of its own, or a phone breaks it in two."""
    filled = max(min(10, 10 * done // total), done > 0) if total > 0 else 0
    return "▰" * filled + "▱" * (10 - filled)


def board_picture(name: str) -> discord.ui.MediaGallery:
    path, shows = ART[name]
    return discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{Path(path).name}", description=shows))


def on_board(interaction: discord.Interaction) -> bool:
    """In a room where only its one living message may stay."""
    return interaction.channel_id in [room.id for name in BOARDS if (room := interaction.client.home_channel(name))]


async def tell_both(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None,
                    picture: str | None = None) -> None:
    """Reply where both people see it: right here, or in #home from a room where only its one living message may stay."""
    bot = interaction.client

    def extra() -> dict:
        return {**({"view": view} if view else {}), **({"file": art(picture)} if picture else {})}

    if not on_board(interaction):
        if picture and not interaction.response.is_done():
            await interaction.response.defer(thinking=True)
        await say(interaction, text, ephemeral=False, **extra())
        return
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
    if await bot.post("home", text, **extra()):
        await say(interaction, f"{text}\n-# You both see this in {bot.where('home')}.")
    else:
        await say(interaction, text, **extra())


class GatedView(discord.ui.View):
    """For short-lived ephemeral menus. Don't put GatedButtons in here."""

    def __init__(self, timeout: float = 600):
        super().__init__(timeout=timeout)
        icons.dress_view(self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await interaction.client.allowed(interaction)

    async def on_error(self, interaction, error, item) -> None:
        await report_error(interaction, error)


class GatedModal(discord.ui.Modal):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await interaction.client.allowed(interaction)

    async def on_error(self, interaction, error) -> None:
        await report_error(interaction, error)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def lines(rows: list[str], limit: int = 1024, empty: str = "Nothing here yet.", most: int | None = None) -> str:
    """Join lines within an embed limit, and at most `most` of them, ending with '…and N more' when cut."""
    out, used = [], 0
    for index, row in enumerate(rows):
        row = clip(row, 300)
        if index == most or used + len(row) + 1 > limit - 20:
            out.append(f"…and {len(rows) - index} more")
            break
        out.append(row)
        used += len(row) + 1
    return "\n".join(out) or empty


def embed(title: str, description: str | None = None) -> discord.Embed:
    return discord.Embed(title=icons.dress(clip(title, 256), 256), color=COLOR,
                         description=icons.dress(clip(description, 4096), 4096) if description else None)


def choices(pairs: list[tuple[str, str]], typed: str) -> list[app_commands.Choice[str]]:
    """Autocomplete: (label, value) pairs filtered by what was typed, at most 25."""
    typed = typed.lower()
    return [app_commands.Choice(name=clip(label, 100), value=value) for label, value in pairs if typed in label.lower()][:25]


def picked_id(value: str) -> int:
    """The id behind an autocomplete choice. People can type past the suggestions, so check it."""
    if not value.isdigit():
        raise UserError("Pick one from the suggestions as you type.")
    return int(value)


def parse_day(text: str, today: date) -> date:
    """today, tomorrow, yesterday, a weekday (the next one, today included), YYYY-MM-DD or M/D (next one coming, up to 60 days back stays this year)."""
    raw = text.strip().lower()
    words = {"today": 0, "tomorrow": 1, "yesterday": -1}
    if raw in words:
        return today + timedelta(days=words[raw])
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    if raw[:3] in names and raw.isalpha():
        return today + timedelta(days=(names.index(raw[:3]) - today.weekday()) % 7)
    try:
        if "/" in raw:
            parts = [int(p) for p in raw.split("/")]
            if len(parts) == 3:
                return date(parts[2] + 2000 if parts[2] < 100 else parts[2], parts[0], parts[1])
            day = date(today.year, parts[0], parts[1])
            return day if day >= today - timedelta(days=60) else date(today.year + 1, parts[0], parts[1])
        return date.fromisoformat(raw)
    except (ValueError, IndexError):
        raise UserError(f"I can't read the date \"{text}\". Try today, friday, 1/15 or 2027-01-15.") from None


def person(bot, text: str, me: int) -> int | None:
    """"me" or the start of a name -> that member's id; empty -> None."""
    typed = text.casefold()
    if not typed:
        return None
    if typed == "me":
        return me
    members = db.members(bot.conn)
    found = ([m["user_id"] for m in members if m["name"].casefold() == typed]
             or [m["user_id"] for m in members if m["name"].casefold().startswith(typed)])
    if len(found) != 1:
        raise UserError(f"I don't know who \"{text}\" is. Try me, or {' or '.join(m['name'] for m in members)}.")
    return found[0]
