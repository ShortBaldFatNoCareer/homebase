"""The groceries room: one living list, with a button per item."""
import logging

import discord
from discord import app_commands
from discord.ui import ActionRow, Container, TextDisplay

from .. import ui
from ..core import db, groceries

log = logging.getLogger("homebase")

PAGE_SIZE = 20
PAGE_KEY = "groceries_page"


def _label(item) -> str:
    return f"{item['name']} ({item['qty']})" if item["qty"] else item["name"]


def list_view(conn) -> discord.ui.LayoutView:
    """The whole room as one message. At its fullest it is 33 of the 40 components Discord allows."""
    items = groceries.items(conn)
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(int(db.get_setting(conn, PAGE_KEY, "0")), pages - 1)
    shown = [ItemButton(i["id"], not i["checked"], _label(i), bool(i["checked"]))
             for i in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
    from .recipes import RecipesButton
    tools = [AddButton(), RecipesButton()]
    if pages > 1:
        tools += [PageButton("prev", (page - 1) % pages), PageButton("next", (page + 1) % pages)]
    if any(i["checked"] for i in items):
        tools.append(ClearButton())
    left = sum(not i["checked"] for i in items)
    text = f"{left} to get. Tap an item when it's in the cart." if items else "Nothing to get. Tap **➕ Add** when you run out of something."
    if pages > 1:
        text += f"\nPage {page + 1} of {pages}"
    return ui.persistent_layout(Container(
        ui.board_picture("groceries"), TextDisplay(text),
        *(ActionRow(*shown[i:i + 5]) for i in range(0, len(shown), 5)), ActionRow(*tools), accent_color=ui.COLOR))


async def changed(bot) -> None:
    try:
        await bot.get_cog("Groceries").refresh()
    except discord.HTTPException:
        log.exception("could not redraw the grocery list")  # the item is saved, and the next refresh tries again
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
    rows = [f"• {discord.utils.escape_markdown(_label(i))}" for i in groceries.items(bot.conn) if not i["checked"]]
    text = ui.lines(rows, limit=1800, empty="Nothing to get right now.")
    if bot.home_channel("groceries"):
        text += f"\nTick them off in {bot.where('groceries')}."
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

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction):
        await interaction.response.send_modal(AddModal())


class PageButton(ui.GatedButton, template=r"hb:groc:page:(?P<way>prev|next):(?P<page>\d+)"):
    def __init__(self, way: str, page: int):
        super().__init__(discord.ui.Button(label=way.title(), custom_id=f"hb:groc:page:{way}:{page}"))
        self.page = page

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["way"], int(match["page"]))

    async def press(self, interaction):
        await interaction.response.defer()
        db.set_setting(interaction.client.conn, PAGE_KEY, self.page)
        await interaction.client.get_cog("Groceries").refresh()


class ClearButton(ui.GatedButton, template=r"hb:groc:clear"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Clear bought", emoji="🧹", custom_id="hb:groc:clear"))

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


class Groceries(ui.Board):
    room = "groceries"
    grocery = app_commands.Group(name="grocery", description="The shared shopping list")

    def draw(self) -> discord.ui.LayoutView:
        return list_view(self.bot.conn)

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
