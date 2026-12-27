"""Shared Discord building blocks. Every button, view and modal goes through these so the member gate always applies."""
from datetime import date, timedelta

import discord
from discord import app_commands

from .bot import report_error, say
from .core.errors import UserError

COLOR = discord.Color(0x5B8DEF)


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
    view.stop()
    return view


def persistent_layout(*items: discord.ui.Item) -> discord.ui.LayoutView:
    """persistent() for a Components V2 message, which has no content or embeds. Stopped for the same reason.

    Discord allows 40 components, counting nested ones, and 4000 characters over all its TextDisplays.
    """
    view = discord.ui.LayoutView(timeout=None)
    for item in items:
        view.add_item(item)
    view.stop()
    return view


async def tell_both(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None) -> None:
    """Reply where both people see it: right here, or in #home from Wilson's room, where only the dashboard may stay."""
    bot = interaction.client
    extra = {"view": view} if view else {}
    room = bot.home_channel("dashboard")
    if room is None or room.id != interaction.channel_id:
        await say(interaction, text, ephemeral=False, **extra)
        return
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
    if await bot.post("home", text, **extra):
        await say(interaction, f"Done, it's in {bot.where('home')}.")
    else:
        await say(interaction, text, **extra)


class GatedView(discord.ui.View):
    """For short-lived ephemeral menus. Don't put GatedButtons in here."""

    def __init__(self, timeout: float = 600):
        super().__init__(timeout=timeout)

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


def lines(rows: list[str], limit: int = 1024, empty: str = "Nothing here yet.") -> str:
    """Join lines within an embed limit, ending with '…and N more' when cut."""
    out, used = [], 0
    for index, row in enumerate(rows):
        row = clip(row, 300)
        if used + len(row) + 1 > limit - 20:
            out.append(f"…and {len(rows) - index} more")
            break
        out.append(row)
        used += len(row) + 1
    return "\n".join(out) or empty


def embed(title: str, description: str | None = None) -> discord.Embed:
    return discord.Embed(title=clip(title, 256), description=clip(description, 4096) if description else None, color=COLOR)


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
