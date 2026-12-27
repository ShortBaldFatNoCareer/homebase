"""One living grocery list message in #groceries, with a button per item."""
import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from .. import ui
from ..core import db, groceries

log = logging.getLogger("homebase")

PAGE_SIZE = 20
MESSAGE_KEY = "groceries_message"
PAGE_KEY = "groceries_page"


def _label(item) -> str:
    return f"{item['name']} ({item['qty']})" if item["qty"] else item["name"]


def list_view(conn) -> tuple[discord.Embed, discord.ui.View]:
    items = groceries.items(conn)
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(int(db.get_setting(conn, PAGE_KEY, "0")), pages - 1)
    buttons = [ItemButton(i["id"], not i["checked"], _label(i), bool(i["checked"]))
               for i in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
    buttons.append(AddButton())
    if pages > 1:
        buttons.append(PageButton("prev", (page - 1) % pages))
        buttons.append(PageButton("next", (page + 1) % pages))
    if any(i["checked"] for i in items):
        buttons.append(ClearButton())
    left = sum(not i["checked"] for i in items)
    text = f"{left} to get. Tap an item when it's in the cart." if items else "Nothing to get. Tap ➕ Add when you run out of something."
    if pages > 1:
        text += f"\nPage {page + 1} of {pages}"
    return ui.embed("🛒 Grocery list", text), ui.persistent(*buttons)


async def refresh_list(bot) -> None:
    """Edit the list message in place, or post a new one if it is gone."""
    cog = bot.get_cog("Groceries")
    async with cog.lock:
        channel = bot.home_channel("groceries")
        if channel is None:
            return
        embed, view = list_view(bot.conn)
        message_id = db.get_setting(bot.conn, MESSAGE_KEY)
        if message_id:
            try:
                await channel.get_partial_message(int(message_id)).edit(embed=embed, view=view)
                return
            except discord.NotFound:
                pass
            except discord.HTTPException:
                log.exception("could not edit the grocery list")
                return
        message = await bot.post("groceries", embed=embed, view=view)
        if message:
            db.set_setting(bot.conn, MESSAGE_KEY, message.id)


async def changed(bot) -> None:
    await refresh_list(bot)
    bot.refresh_dashboard()


def added_text(result: dict[str, list[str]]) -> str:
    parts = []
    for key, start in (("added", "🛒 Added"), ("already", "Already on the list:")):
        if result[key]:
            parts.append(f"{start} {discord.utils.escape_markdown(', '.join(result[key]))}")
    return ui.clip("\n".join(parts), 2000)


async def add_and_reply(interaction: discord.Interaction, text: str, *, ephemeral: bool) -> None:
    bot = interaction.client
    result = groceries.add(bot.conn, text, interaction.user.id, bot.now())
    await interaction.response.defer(ephemeral=ephemeral, thinking=True)
    await changed(bot)
    await interaction.followup.send(added_text(result), ephemeral=ephemeral)


async def show_list(interaction: discord.Interaction) -> None:
    bot = interaction.client
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel = bot.home_channel("groceries")
    if channel and not db.get_setting(bot.conn, MESSAGE_KEY):
        await refresh_list(bot)
    rows = [f"• {discord.utils.escape_markdown(_label(i))}" for i in groceries.items(bot.conn) if not i["checked"]]
    text = ui.lines(rows, limit=1800, empty="Nothing to get right now.")
    message_id = db.get_setting(bot.conn, MESSAGE_KEY)
    if channel and message_id:
        text += f"\n[Open the tappable list](https://discord.com/channels/{channel.guild.id}/{channel.id}/{message_id})"
    await interaction.followup.send(text, ephemeral=True)


class AddModal(ui.GatedModal, title="Add groceries"):
    items = discord.ui.TextInput(label="What do we need?", style=discord.TextStyle.paragraph,
                                 placeholder="milk, 2 avocados, eggs x12", max_length=1000)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await add_and_reply(interaction, self.items.value, ephemeral=True)


class ItemButton(ui.GatedButton, template=r"hb:groc:item:(?P<id>\d+):(?P<state>[01])"):
    def __init__(self, item_id: int, state: bool, label: str = "Item", checked: bool = False):
        super().__init__(discord.ui.Button(
            label=ui.clip(f"✓ {label}" if checked else label, 80),
            style=discord.ButtonStyle.success if checked else discord.ButtonStyle.secondary,
            custom_id=f"hb:groc:item:{item_id}:{int(state)}"))
        self.item_id, self.state = item_id, state

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["state"] == "1", item.label or "Item")

    async def press(self, interaction):
        await interaction.response.defer()
        try:
            groceries.set_checked(interaction.client.conn, self.item_id, self.state)
        finally:
            await changed(interaction.client)


class AddButton(ui.GatedButton, template=r"hb:groc:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add", emoji="➕", style=discord.ButtonStyle.primary, custom_id="hb:groc:add"))
        self.row = 4

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction):
        await interaction.response.send_modal(AddModal())


class PageButton(ui.GatedButton, template=r"hb:groc:page:(?P<way>prev|next):(?P<page>\d+)"):
    def __init__(self, way: str, page: int):
        super().__init__(discord.ui.Button(label=way.title(), custom_id=f"hb:groc:page:{way}:{page}"))
        self.row = 4
        self.page = page

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["way"], int(match["page"]))

    async def press(self, interaction):
        await interaction.response.defer()
        db.set_setting(interaction.client.conn, PAGE_KEY, self.page)
        await refresh_list(interaction.client)


class ClearButton(ui.GatedButton, template=r"hb:groc:clear"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Clear bought", emoji="🧹", custom_id="hb:groc:clear"))
        self.row = 4

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction):
        await interaction.response.defer()
        groceries.clear_checked(interaction.client.conn)
        db.set_setting(interaction.client.conn, PAGE_KEY, 0)
        await changed(interaction.client)


class OpenListButton(ui.GatedButton, template=r"hb:groc:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Grocery list", emoji="🛒", custom_id="hb:groc:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction):
        await show_list(interaction)


class Groceries(commands.Cog):
    grocery = app_commands.Group(name="grocery", description="The shared shopping list")

    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    async def cog_load(self) -> None:
        self.bot.refreshers.append(self.start)

    async def start(self) -> None:
        """An empty room explains nothing, so the list is there before its first item."""
        if not db.get_setting(self.bot.conn, MESSAGE_KEY):
            await refresh_list(self.bot)

    @grocery.command(name="add", description="Add things, separated by commas")
    @app_commands.describe(items="Like: milk, 2 avocados, eggs x12")
    async def add(self, interaction: discord.Interaction, items: app_commands.Range[str, 1, 1000]):
        await add_and_reply(interaction, items, ephemeral=ui.on_board(interaction))

    @grocery.command(name="list", description="See what's on the list")
    async def list_(self, interaction: discord.Interaction):
        await show_list(interaction)


async def setup(bot):
    await bot.add_cog(Groceries(bot))
    bot.add_dynamic_items(ItemButton, AddButton, PageButton, ClearButton, OpenListButton)
