"""📖 Recipes: a private panel to save them, plan one, put what it needs on the grocery list, and write down that you had some."""
import calendar
import json
from datetime import date, timedelta

import discord
from discord.ext import commands
from discord.ui import Label
from discord.utils import escape_markdown as esc

from .. import ui
from ..bot import say
from ..core import food, lookup, meals, prefs
from ..core.errors import UserError
from . import food as diary
from .groceries import changed as groceries_changed
from .meals import plan_meal
from .quick import Field, Form, QuickModal, RetryView

A_MENU = 25


# ---- all of them
def recipes_panel(bot, content: str = "") -> dict:
    rows = meals.recipes(bot.conn)
    text = "Pick one to plan it, shop for it or write down that you had some." if rows else \
        "Nothing saved yet. Add one that you make often: its ingredients can go on the grocery list in a tap."
    if len(rows) > 4 * A_MENU:
        text += f"\n-# The first {4 * A_MENU} by name are here."
    return {"content": f"{content}\n## 📖 Recipes\n{text}\n-# You both see and use the same recipes.".strip(), "embed": None, "view": RecipesPanel(rows)}


class RecipePick(discord.ui.Select):
    """Up to 25 recipes. There's one of these for each 25."""

    def __init__(self, rows: list):
        first, last = rows[0]["name"], rows[-1]["name"]
        super().__init__(placeholder=ui.clip(f"{first[:60]} to {last}" if len(rows) == A_MENU else "Pick a recipe", 100),
                         options=[discord.SelectOption(label=row["name"][:100], value=str(row["id"])) for row in rows])

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(**recipe_card(interaction.client, interaction.user.id, int(self.values[0])))


class RecipesPanel(ui.GatedView):
    def __init__(self, rows: list):
        super().__init__(timeout=3600)
        for start in range(0, min(len(rows), 4 * A_MENU), A_MENU):  # a message has five rows, and the last is for the button
            self.add_item(RecipePick(rows[start:start + A_MENU]))

    @discord.ui.button(label="New recipe", emoji="➕", style=discord.ButtonStyle.primary, row=4)
    async def new(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(QuickModal(NEW_RECIPE))


FIELDS = (Field("Name", "Turkey chili", True, 80),
          Field("How many servings does it make?", "4", True, 2),
          Field("Ingredients, one on each line", "1 lb ground turkey\n1 can black beans\n1 onion, chopped", True, 2600),
          Field("Link (optional)", "https://...", max_length=300))


def _servings(typed: str) -> int:
    if not typed.isdecimal():
        raise UserError("Servings should be a whole number, like 4.")
    return int(typed)


async def _save_new(interaction: discord.Interaction, name: str, servings: str, text: str, link: str) -> None:
    bot = interaction.client
    recipe_id = meals.add_recipe(bot.conn, name, text, link, _servings(servings))
    card = recipe_card(bot, interaction.user.id, recipe_id, "Saved.")
    if interaction.message:  # opened from a button
        await interaction.response.edit_message(**card)
    else:  # from /meal recipe_add
        await interaction.response.send_message(**{key: value for key, value in card.items() if value}, ephemeral=True)


NEW_RECIPE = Form("New recipe", FIELDS, _save_new)


# ---- one of them
def _amounts(row, weighed, macros_on: bool) -> str:
    if weighed is None or not macros_on:
        return ui.lines([f"• {esc(line)}" for line in json.loads(row["ingredients"])], 2500, "No ingredients yet.")
    rows = []
    for item in weighed:
        if item.macros is None:
            said = " · ⚪ not counted"
        elif item.grams is None:
            said = ""
        else:
            said = f" · {esc(item.food)}, {item.grams:,.0f} g, {item.macros[0]:,.0f} cal"
        rows.append(f"• {esc(item.need.line)}{said}")
    return ui.lines(rows, 3500, "No ingredients yet.")


def recipe_card(bot, user_id: int, recipe_id: int, content: str | None = None) -> dict:
    """What a recipe needs. Its macros only for someone who follows theirs, with how each ingredient was read, so that a wrong one can be seen."""
    row, macros_on = meals.get_recipe(bot.conn, recipe_id), prefs.get(bot.conn, user_id).numbers
    macros, weighed = meals.serving(row)
    head = [f"Makes {row['servings']} serving{'' if row['servings'] == 1 else 's'}." if row["servings"] else "Tap ✏️ Change to say how many servings it makes."]
    if macros_on and any(value is not None for value in macros.values()):
        head.append(f"**One serving** {diary.macros_text(macros)}")
        left_out = sum(item.macros is None for item in weighed or ())
        if weighed is None:
            head.append("-# Typed by hand.")
        elif left_out:
            head.append(f"-# {left_out} ingredient{' is' if left_out == 1 else 's are'} not counted. Give an amount I know, like 2 cups or 200 g, or tap 🔢 to type the numbers.")
        else:
            head.append("-# Worked out from the ingredients as you buy them, so it's a good guess.")
    if row["link"]:
        head.append(row["link"])
    embed = ui.embed(f"📖 {row['name']}", "\n".join([*head, "", _amounts(row, weighed, macros_on)]))
    return {"content": content, "embed": embed, "view": RecipeCard(recipe_id, macros_on)}


class RecipeCard(ui.GatedView):
    def __init__(self, recipe_id: int, macros_on: bool):
        super().__init__(timeout=3600)
        self.recipe_id = recipe_id
        if not macros_on:
            self.remove_item(self.numbers)

    @discord.ui.button(label="I had some", emoji="🍽️", style=discord.ButtonStyle.primary, row=0)
    async def ate(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot = interaction.client
        await interaction.response.send_modal(HadSome(meals.get_recipe(bot.conn, self.recipe_id), food.slot_for(bot.now())))

    @discord.ui.button(label="Plan it", emoji="📅", row=0)
    async def plan(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        name = meals.get_recipe(interaction.client.conn, self.recipe_id)["name"]
        await interaction.response.edit_message(content=f"When will you have **{esc(name)}** for dinner?", embed=None, view=WhichDinner(interaction.client, self.recipe_id))

    @discord.ui.button(label="Add to groceries", emoji="🛒", row=0)
    async def shop(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**shopping(interaction.client, self.recipe_id))

    @discord.ui.button(label="Change", emoji="✏️", row=1)
    async def change(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        row = meals.get_recipe(interaction.client.conn, self.recipe_id)

        async def save(interaction: discord.Interaction, name: str, servings: str, text: str, link: str) -> None:
            meals.change_recipe(interaction.client.conn, self.recipe_id, name, text, link, _servings(servings))
            await interaction.response.edit_message(**recipe_card(interaction.client, interaction.user.id, self.recipe_id, "Saved."))

        typed = (row["name"], str(row["servings"] or ""), "\n".join(json.loads(row["ingredients"])), row["link"])
        await interaction.response.send_modal(QuickModal(Form("Change this recipe", FIELDS, save), typed))

    @discord.ui.button(label="Type its numbers", emoji="🔢", row=1)
    async def numbers(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async def save(interaction: discord.Interaction, *typed: str) -> None:
            meals.set_recipe_macros(interaction.client.conn, self.recipe_id, **diary.typed_macros(typed))
            await interaction.response.edit_message(**recipe_card(interaction.client, interaction.user.id, self.recipe_id, "Saved."))

        row = meals.get_recipe(interaction.client.conn, self.recipe_id)
        form = Form("One serving", diary.macro_fields(("Empty to work it out",) * len(food.MOST)), save)
        await interaction.response.send_modal(QuickModal(form, tuple("" if row[macro] is None else str(row[macro]) for macro in food.MOST)))

    @discord.ui.button(label="Remove", emoji="🗑️", row=1)
    async def remove(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        name = meals.get_recipe(interaction.client.conn, self.recipe_id)["name"]
        await interaction.response.edit_message(content=f"Remove **{esc(name)}** for both of you? Meals you planned with it stay.", embed=None,
                                                view=ConfirmRemove(self.recipe_id))

    @discord.ui.button(label="All recipes", emoji="↩️", row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**recipes_panel(interaction.client))


class ConfirmRemove(ui.GatedView):
    def __init__(self, recipe_id: int):
        super().__init__()
        self.recipe_id = recipe_id

    @discord.ui.button(label="Yes, remove it", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        name = meals.remove_recipe(interaction.client.conn, self.recipe_id)
        await interaction.response.edit_message(**recipes_panel(interaction.client, f"Removed {esc(name)}."))

    @discord.ui.button(label="Keep it")
    async def keep(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**recipe_card(interaction.client, interaction.user.id, self.recipe_id))


# ---- I had some
class HadSome(ui.GatedModal):
    def __init__(self, row, slot: str | None, typed: str = "1"):
        super().__init__(title=ui.clip(row["name"], 45))
        self.row = row
        self.count, self.slot = discord.ui.TextInput(placeholder="1, 1.5 or 1/2", max_length=10, default=typed), diary.when_menu(slot)
        self.add_item(Label(text="How many servings?", description="Goes in your own food log.", component=self.count))
        self.add_item(Label(text="When?", component=self.slot))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        bot, user_id, slot = interaction.client, interaction.user.id, next(iter(self.slot.values), None)
        try:
            meals.eat(bot.conn, user_id, self.row["id"], lookup.how_many(self.count.value), bot.now(), slot=slot)
        except UserError as error:
            typed = self.count.value
            await say(interaction, f"{error}\nWhat you typed is still here.", view=RetryView(lambda: HadSome(self.row, slot, typed)))
            return
        diary.changed(bot, user_id)
        shown, weighed = diary.panel(bot, user_id), meals.serving(self.row)[1] or []
        if prefs.get(bot.conn, user_id).numbers and (missing := sum(item.macros is None for item in weighed)):
            shown["content"] += f"\n-# {missing} of the recipe's ingredients {'is' if missing == 1 else 'are'} not in those numbers."
        await interaction.response.edit_message(embed=None, **shown)


# ---- plan it
class WhichDinner(ui.GatedView):
    def __init__(self, bot, recipe_id: int):
        super().__init__()
        self.recipe_id = recipe_id
        today = bot.today()
        for day in (today + timedelta(days=n) for n in range(7)):
            old = meals.find(bot.conn, day, "dinner")
            name = "Tonight" if day == today else "Tomorrow" if day == today + timedelta(days=1) else calendar.day_name[day.weekday()]
            if old is None or old["cooked_by"] is None:
                self.pick.add_option(label=name, value=day.isoformat(), description=ui.clip(f"Instead of {old['title']}", 100) if old else None)

    @discord.ui.select(placeholder="Which day?")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        bot, when = interaction.client, date.fromisoformat(select.values[0])
        old = meals.find(bot.conn, when, "dinner")
        text = plan_meal(bot, when, "dinner", "", self.recipe_id, old["cook"] if old else None, "")
        await interaction.response.edit_message(**shopping(bot, self.recipe_id, f"{text}\nNeed anything for it?"))
        await bot.post("home", text)

    @discord.ui.button(label="Back", emoji="↩️")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**recipe_card(interaction.client, interaction.user.id, self.recipe_id))


# ---- what it needs
def shopping(bot, recipe_id: int, content: str = "") -> dict:
    row, needs = meals.get_recipe(bot.conn, recipe_id), meals.to_buy(bot.conn, recipe_id)
    waiting = [name for name, _, on_list in needs if on_list]
    missing = [(name, many) for name, many, on_list in needs if not on_list]
    text = [content or f"What do you need for **{esc(row['name'])}**?"]
    if missing:
        text.append("Everything is ticked. Open the menu and untick what you have at home.")
    else:
        text.append("Everything is on the grocery list already." if waiting else "It has no ingredients yet.")
    if len(missing) > A_MENU:  # a recipe from before there was a most
        missing = missing[:A_MENU]
        text.append(f"-# Only the first {A_MENU} fit here. The rest you can type on the list.")
    if waiting and missing:
        text.append(f"-# On the list already: {esc(', '.join(waiting))}")
    return {"content": ui.clip("\n".join(text), 2000), "embed": None, "view": Shopping(recipe_id, missing)}


class Shopping(ui.GatedView):
    def __init__(self, recipe_id: int, missing: list[tuple[str, str]]):
        super().__init__(timeout=3600)
        self.recipe_id, self.names = recipe_id, [name for name, _ in missing]
        if missing:
            self.pick.options = [discord.SelectOption(label=ui.clip(f"{name} ({many})" if many else name, 100), value=str(number), default=True)
                                 for number, (name, many) in enumerate(missing)]
            self.pick.max_values = len(missing)
            self.wanted = set(self.names)
        else:
            self.remove_item(self.pick)
            self.remove_item(self.add)

    @discord.ui.select(placeholder="Tick what you need", min_values=0)
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        self.wanted = {self.names[int(value)] for value in select.values}
        await interaction.response.defer()

    @discord.ui.button(label="Add them", emoji="🛒", style=discord.ButtonStyle.success)
    async def add(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot = interaction.client
        added = meals.buy(bot.conn, self.recipe_id, [name for name in self.names if name in self.wanted], interaction.user.id, bot.now())
        said = f"🛒 Added {esc(', '.join(added))} to {bot.where('groceries')}." if added else "Nothing new to add."
        await interaction.response.edit_message(**recipe_card(bot, interaction.user.id, self.recipe_id, ui.clip(said, 2000)))
        await groceries_changed(bot)

    @discord.ui.button(label="Back", emoji="↩️")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**recipe_card(interaction.client, interaction.user.id, self.recipe_id))


class RecipesButton(ui.GatedButton, template=r"hb:recipe:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Recipes", emoji="📖", custom_id="hb:recipe:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        shown = recipes_panel(interaction.client)
        await interaction.response.send_message(content=shown["content"], view=shown["view"], ephemeral=True)


class ShopForButton(ui.GatedButton, template=r"hb:recipe:shop:(?P<id>\d+)"):
    """On the private answer to a planned dinner that has a recipe."""

    def __init__(self, recipe_id: int):
        super().__init__(discord.ui.Button(label="Add its ingredients", emoji="🛒", custom_id=f"hb:recipe:shop:{recipe_id}"))
        self.recipe_id = recipe_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def press(self, interaction: discord.Interaction) -> None:
        shown = shopping(interaction.client, self.recipe_id)
        await interaction.response.send_message(content=shown["content"], view=shown["view"], ephemeral=True)


class Recipes(commands.Cog):
    """Everything is on buttons. The commands are in /meal."""


async def setup(bot):
    await bot.add_cog(Recipes())
    bot.add_dynamic_items(RecipesButton, ShopForButton)
