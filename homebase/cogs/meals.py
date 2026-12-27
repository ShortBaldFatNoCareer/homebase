"""/meal: the week's plan, recipes, and marking dinner cooked."""
import json
from datetime import date

import discord
from discord import app_commands
from discord.ext import commands

from .. import ui
from ..bot import say
from ..core import meals
from ..core.errors import UserError
from .groceries import changed as groceries_changed
from .wilson import cheer

Slot = app_commands.Choice[str] | None
SLOT_CHOICES = [app_commands.Choice(name=s.title(), value=s) for s in meals.SLOTS]
esc = discord.utils.escape_markdown


async def share(interaction: discord.Interaction, text: str) -> None:
    """Reply for everyone here, and put it in #home too if we're somewhere else."""
    bot = interaction.client
    await say(interaction, text, ephemeral=False)
    home = bot.home_channel("home")
    if home and home.id != interaction.channel_id:
        await bot.post("home", text)


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


def plan_meal(bot, when: date, which: str, title: str, recipe_id: int | None, cook_id: int | None, cook_name: str) -> str:
    meal_id = meals.plan(bot.conn, when, which, title, recipe_id, cook_id)
    bot.refresh_dashboard()
    who = f" ({esc(cook_name)} cooking)" if cook_id else ""
    return f"🍽️ {_day(when)} {which}: {esc(meals.get(bot.conn, meal_id)['title'])}{who}"


class RecipeModal(ui.GatedModal, title="New recipe"):
    name = discord.ui.TextInput(label="Name", max_length=80)
    ingredients = discord.ui.TextInput(label="Ingredients (commas or new lines)", style=discord.TextStyle.paragraph,
                                       required=False, max_length=1500)
    link = discord.ui.TextInput(label="Link", required=False, max_length=300)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        meals.add_recipe(interaction.client.conn, self.name.value, self.ingredients.value, self.link.value)
        await interaction.response.send_message(f"📖 Saved the recipe for {esc(self.name.value.strip())}.")


class Surprise(ui.GatedView):
    def __init__(self, bot, recipes: list):
        super().__init__()
        self.bot, self.recipes, self.index = bot, recipes, 0

    def text(self) -> str:
        return f"🐶 Wilson sniffs through the recipes and picks: **{esc(self.recipes[self.index]['name'])}**"

    @discord.ui.button(label="Plan it tonight", style=discord.ButtonStyle.primary)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        today = self.bot.today()
        old = meals.find(self.bot.conn, today, "dinner")
        recipe = self.recipes[self.index]
        meals.plan(self.bot.conn, today, "dinner", "", recipe["id"], old["cook"] if old else None)
        self.bot.refresh_dashboard()
        self.stop()
        was = f" (instead of {esc(old['title'])})" if old and old["title"] != recipe["name"] else ""
        await interaction.response.edit_message(content=f"🍽️ Tonight's dinner: **{esc(recipe['name'])}**{was}", view=None)

    @discord.ui.button(label="Pick again")
    async def again(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.index = (self.index + 1) % len(self.recipes)
        await interaction.response.edit_message(content=self.text(), view=self)


class Meals(commands.Cog):
    meal = app_commands.Group(name="meal", description="Meal plan and recipes")

    def __init__(self, bot):
        self.bot = bot

    async def recipe_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(r["name"], str(r["id"])) for r in meals.recipes(self.bot.conn)], current)

    def _date(self, text: str) -> date:
        return ui.parse_day(text, self.bot.today())

    @meal.command(name="plan", description="Plan a meal")
    @app_commands.describe(day="today, friday, 1/15…", title="What we're having (a recipe's name works by itself)",
                           slot="Dinner unless you say otherwise", cook="Who's cooking")
    @app_commands.choices(slot=SLOT_CHOICES)
    @app_commands.autocomplete(recipe=recipe_choices)
    async def plan(self, interaction: discord.Interaction, day: str, title: app_commands.Range[str, 1, 100] | None = None,
                   slot: Slot = None, recipe: str | None = None, cook: discord.User | None = None):
        if cook and not self.bot.is_member(cook.id):
            raise UserError("The cook needs to be one of the household.")
        when, which = self._date(day), slot.value if slot else "dinner"
        text = plan_meal(self.bot, when, which, title or "", ui.picked_id(recipe) if recipe else None,
                         cook.id if cook else None, cook.display_name if cook else "")
        await say(interaction, text, ephemeral=False)

    @meal.command(name="week", description="The next seven days of meals")
    async def week(self, interaction: discord.Interaction):
        rows = [f"**{_day(date.fromisoformat(m['date']))}** {m['slot']}: {esc(m['title'])}{' ✓' if m['cooked_by'] else ''}"
                for m in meals.week(self.bot.conn, self.bot.today())]
        await say(interaction, ephemeral=False,
                  embed=ui.embed("🍽️ Meals this week", ui.lines(rows, 4096, "Nothing planned yet. Try /meal plan.")))

    @meal.command(name="cooked", description="Mark a meal cooked (dinner earns points)")
    @app_commands.choices(slot=SLOT_CHOICES)
    async def cooked(self, interaction: discord.Interaction, day: str = "today", slot: Slot = None):
        when, which = self._date(day), slot.value if slot else "dinner"
        row = meals.find(self.bot.conn, when, which)
        if row is None:
            raise UserError(f"Nothing is planned for that {which}. Add it with /meal plan first.")
        done = meals.cook(self.bot.conn, row["id"], interaction.user.id, self.bot.now())
        self.bot.refresh_dashboard()
        earned = f" +{done['points']} points" if done["points"] else ""
        await share(interaction, f"🍳 {esc(interaction.user.display_name)} cooked {esc(done['title'])}.{earned}{cheer('meal', row['id'])}")
        from .household import announce
        await announce(self.bot, interaction.user.id)

    @meal.command(name="clear", description="Take a meal off the plan")
    @app_commands.choices(slot=SLOT_CHOICES)
    async def clear(self, interaction: discord.Interaction, day: str, slot: Slot = None):
        when, which = self._date(day), slot.value if slot else "dinner"
        title = meals.clear(self.bot.conn, when, which)
        self.bot.refresh_dashboard()
        await say(interaction, f"Took {esc(title)} off {_day(when)} {which}.", ephemeral=False)

    @meal.command(name="shop", description="Add this week's recipe ingredients to the grocery list")
    async def shop(self, interaction: discord.Interaction):
        added = meals.shop(self.bot.conn, interaction.user.id, self.bot.now())
        await interaction.response.defer()
        await groceries_changed(self.bot)
        text = f"🛒 Added {esc(', '.join(added))}" if added else "🛒 The ingredients are already on the list."
        await say(interaction, ui.clip(text, 2000), ephemeral=False)

    @meal.command(name="surprise", description="Let Wilson pick dinner")
    async def surprise(self, interaction: discord.Interaction):
        recipes = meals.suggestions(self.bot.conn)
        if not recipes:
            await say(interaction, "Wilson has no recipes to pick from yet. Save one with /meal recipe_add.")
            return
        view = Surprise(self.bot, recipes)
        await say(interaction, view.text(), view=view, ephemeral=False)

    @meal.command(name="recipe_add", description="Save a recipe")
    async def recipe_add(self, interaction: discord.Interaction):
        await interaction.response.send_modal(RecipeModal())

    @meal.command(name="recipe_list", description="Our saved recipes")
    async def recipe_list(self, interaction: discord.Interaction):
        rows = []
        for r in meals.recipes(self.bot.conn):
            count = len(json.loads(r["ingredients"]))
            link = f" <{r['link']}>" if r["link"] else ""
            rows.append(f"• {esc(r['name'])} ({count} ingredient{'' if count == 1 else 's'}){link}")
        await say(interaction, ephemeral=False,
                  embed=ui.embed("📖 Recipes", ui.lines(rows, 4096, "No recipes yet. Try /meal recipe_add.")))

    @meal.command(name="recipe_remove", description="Delete a recipe")
    @app_commands.autocomplete(recipe=recipe_choices)
    async def recipe_remove(self, interaction: discord.Interaction, recipe: str):
        name = meals.remove_recipe(self.bot.conn, ui.picked_id(recipe))
        await say(interaction, f"Removed the recipe for {esc(name)}.", ephemeral=False)


async def setup(bot):
    await bot.add_cog(Meals(bot))
