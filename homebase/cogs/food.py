"""🍎 Food: a private panel to write down what you had, opened from the workouts room. Nothing here is posted, counted or judged."""
import discord
from discord.ui import Label

from .. import ui
from ..bot import say
from ..core import food, prefs
from ..core.errors import UserError
from .quick import RetryView

esc = discord.utils.escape_markdown


def _changed(bot, user_id: int) -> None:
    """The room shows food only for someone who shares it."""
    if prefs.get(bot.conn, user_id).share_food:
        bot.refresh_dashboard()


def glasses(count: int) -> str:
    return f"💧 {count} glass{'' if count == 1 else 'es'} of water"


def _line(row, numbers: bool) -> str:
    kept = [f"{row[key]}{word}" for key, word in (("calories", " cal"), ("protein", " g protein")) if numbers and row[key] is not None]
    return f"**{row['slot'].capitalize()}** {esc(row['what'])}" + (f" · {', '.join(kept)}" if kept else "")


def panel(bot, user_id: int, *, water_last: bool = False) -> dict:
    """What someone had today. `water_last` offers to take back a glass, because that's what they just added."""
    conn, today, mine = bot.conn, bot.today(), prefs.get(bot.conn, user_id)
    rows, count = food.day(conn, user_id, today), food.water(conn, user_id, today)
    text = ["## 🍎 Today", ui.lines([_line(row, mine.numbers) for row in rows], 1600, "Nothing written down yet.")]
    if count:
        text.append(glasses(count))
    text.append("-# You both see what you had and your water." if mine.share_food else "-# Only you see this.")
    undo = rows[-1] if rows and not (water_last and count) else None
    return {"content": "\n".join(text), "view": FoodPanel(food.usuals(conn, user_id, today), undo, bool(undo or count))}


class FoodPanel(ui.GatedView):
    def __init__(self, usuals: list, undo, can_undo: bool):
        super().__init__(timeout=3600)
        self.undo = undo  # the food that Take back removes. None is a glass of water
        self.again.options = [discord.SelectOption(label=row["what"], value=str(row["id"])) for row in usuals]
        self.back.label = ui.clip(f"Take back {undo['what'] if undo else 'a glass'}", 80)
        if not usuals:
            self.remove_item(self.again)
        if not can_undo:
            self.remove_item(self.back)

    @discord.ui.select(placeholder="Something you often have")
    async def again(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        bot, user_id = interaction.client, interaction.user.id
        food.repeat(bot.conn, user_id, int(select.values[0]), bot.now())
        _changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id))

    @discord.ui.button(label="Something new", emoji="➕", style=discord.ButtonStyle.primary)
    async def new(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(FoodModal(interaction.client, interaction.user.id))

    @discord.ui.button(label="Water", emoji="💧")
    async def water(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._drink(interaction, 1)

    @discord.ui.button(emoji="↩️")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.undo is None:
            await self._drink(interaction, -1)
            return
        bot, user_id = interaction.client, interaction.user.id
        food.take_back(bot.conn, user_id, self.undo["id"], bot.today())
        _changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id))

    async def _drink(self, interaction: discord.Interaction, count: int) -> None:
        bot, user_id = interaction.client, interaction.user.id
        food.drink(bot.conn, user_id, count, bot.today())
        _changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id, water_last=True))


def _whole(text: str, word: str) -> int | None:
    if text and not text.isdecimal():
        raise UserError(f"{word} should be a whole number, like 20, or empty.")
    return int(text) if text else None


class FoodModal(ui.GatedModal, title="Something new"):
    def __init__(self, bot, user_id: int, typed: tuple = ()):
        super().__init__()
        what, slot, groups, *numbers = typed or ("", food.slot_for(bot.now()), (), "", "")
        self.what = discord.ui.TextInput(placeholder="Oatmeal with berries", max_length=food.MOST_WHAT, default=what)
        self.slot = discord.ui.Select(required=False, options=[
            discord.SelectOption(label=name.capitalize(), value=name, default=name == slot) for name in food.SLOTS])
        self.groups = discord.ui.CheckboxGroup(required=False, min_values=0, max_values=len(food.GROUPS), options=[
            discord.CheckboxGroupOption(label=label, value=code, default=code in groups) for code, label in food.GROUPS.items()])
        self.numbers = [discord.ui.TextInput(required=False, max_length=4, default=value) for value in numbers]
        self.add_item(Label(text="What did you have?", component=self.what))
        self.add_item(Label(text="When?", component=self.slot))
        self.add_item(Label(text="What was in it?", description="Only if you like. It colors in your week under Progress.", component=self.groups))
        if prefs.get(bot.conn, user_id).numbers:
            for word, box in zip(("Calories", "Protein, in grams"), self.numbers):
                self.add_item(Label(text=word, component=box))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        bot, user_id = interaction.client, interaction.user.id
        slot = next(iter(self.slot.values), None)
        calories, protein = (box.value.strip() for box in self.numbers)
        try:
            food.add(bot.conn, user_id, self.what.value, bot.now(), slot=slot, groups=self.groups.values,
                     calories=_whole(calories, "Calories"), protein=_whole(protein, "Protein"))
        except UserError as error:
            typed = (self.what.value, slot, self.groups.values, calories, protein)
            await say(interaction, f"{error}\nWhat you typed is still here.", view=RetryView(lambda: FoodModal(bot, user_id, typed)))
            return
        _changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id))


class WhoSees(ui.GatedView):
    """Asked once, before the first thing is written down."""

    async def _answer(self, interaction: discord.Interaction, share: bool) -> None:
        bot, user_id = interaction.client, interaction.user.id
        prefs.change(bot.conn, user_id, share_food=share)
        await interaction.response.edit_message(**panel(bot, user_id))

    @discord.ui.button(label="Just me", emoji="🔒")
    async def me(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._answer(interaction, False)

    @discord.ui.button(label="Both of us", emoji="👥")
    async def both(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._answer(interaction, True)


class FoodButton(ui.GatedButton, template=r"hb:food:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Food", emoji="🍎", custom_id="hb:food:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        bot, user_id = interaction.client, interaction.user.id
        if prefs.get(bot.conn, user_id).share_food is None:
            opened = {"content": "🍎 Write down what you had, so you can look back at your week. Who should see it?\n"
                                 "-# Calories and protein are never shown to anyone else. You can change this under **👀 What I share**.",
                      "view": WhoSees()}
        else:
            opened = panel(bot, user_id)
        await interaction.response.send_message(**opened, ephemeral=True)
