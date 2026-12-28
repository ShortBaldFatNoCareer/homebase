"""🍎 Food: a private panel to write down what you had, opened from the workouts room. Nothing here is posted or judged."""
import discord
from discord.ui import Label

from .. import ui
from ..bot import say
from ..core import food, lookup, prefs
from ..core.errors import UserError
from .quick import Field, Form, QuickModal, RetryView

esc = discord.utils.escape_markdown


def changed(bot, user_id: int) -> None:
    """The room shows food only for someone who shares it."""
    if prefs.get(bot.conn, user_id).share_food:
        bot.refresh_dashboard()


def glasses(count: int) -> str:
    return f"💧 {count} glass{'' if count == 1 else 'es'} of water"


def macros_text(macros) -> str:
    """200 cal, 4 g protein, 45 g carbs, 0 g fat: whatever is known of it."""
    return ", ".join(f"{macros[macro]:,} " + ("cal" if macro == "calories" else f"g {macro}") for macro in food.MOST if macros[macro] is not None)


def _line(row, numbers: bool) -> str:
    kept = macros_text(row) if numbers else ""
    return f"**{row['slot'].capitalize()}** {esc(row['what'])}" + (f" · {kept}" if kept else "")


def _totals(rows: list, targets: dict[str, int]) -> list[str]:
    """The day so far. A target is only something to look at: a full bar stays full, and nothing is said about it."""
    so_far, out = food.totals(rows), []
    known = [macro for macro in food.MOST if so_far[macro] is not None]
    if known:
        missing = any(row[macro] is None for row in rows for macro in known)
        out.append(f"**So far** {macros_text(so_far)}" + ("\n-# Some of what you had has no number, so there's a bit more to it." if missing else ""))
    for macro, target in targets.items():
        out.append(f"{macro.capitalize()}: {so_far[macro] or 0:,} of {target:,}{'' if macro == 'calories' else ' g'}\n{ui.bar(so_far[macro] or 0, target)}")
    return out


def panel(bot, user_id: int, *, water_last: bool = False) -> dict:
    """What someone had today. `water_last` offers to take back a glass, because that's what they just added."""
    conn, today, mine = bot.conn, bot.today(), prefs.get(bot.conn, user_id)
    rows, count = food.day(conn, user_id, today), food.water(conn, user_id, today)
    text = ["## 🍎 Today", ui.lines([_line(row, mine.numbers) for row in rows], 1600, "Nothing written down yet.")]
    if mine.numbers:
        text += _totals(rows, food.targets(conn, user_id))
    if count:
        text.append(glasses(count))
    text.append("-# You both see what you had and your water" + (", never the numbers." if mine.numbers else ".") if mine.share_food else "-# Only you see this.")
    undo = rows[-1] if rows and not (water_last and count) else None
    return {"content": "\n".join(text), "view": FoodPanel(food.usuals(conn, user_id, today), undo, bool(undo or count), mine.numbers)}


class FoodPanel(ui.GatedView):
    def __init__(self, usuals: list, undo, can_undo: bool, numbers: bool):
        super().__init__(timeout=3600)
        self.undo = undo  # the food that Take back removes. None is a glass of water
        self.again.options = [discord.SelectOption(label=row["what"], value=str(row["id"])) for row in usuals]
        self.back.label = ui.clip(f"Take back {undo['what'] if undo else 'a glass'}", 80)
        if not usuals:
            self.remove_item(self.again)
        if not can_undo:
            self.remove_item(self.back)
        if not numbers:
            self.remove_item(self.targets)

    @discord.ui.select(placeholder="Something you often have")
    async def again(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        bot, user_id = interaction.client, interaction.user.id
        food.repeat(bot.conn, user_id, int(select.values[0]), bot.now())
        changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id))

    @discord.ui.button(label="Something new", emoji="➕", style=discord.ButtonStyle.primary)
    async def new(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot = interaction.client
        await interaction.response.send_modal(LookUp(bot) if prefs.get(bot.conn, interaction.user.id).numbers else FoodModal(bot, interaction.user.id))

    @discord.ui.button(label="Recipes", emoji="📖")
    async def recipes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        from .recipes import recipes_panel
        await interaction.response.edit_message(**recipes_panel(interaction.client))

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
        changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id))

    @discord.ui.button(label="Daily targets", emoji="🎯")
    async def targets(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        mine = food.targets(interaction.client.conn, interaction.user.id)
        await interaction.response.send_modal(QuickModal(TARGETS, tuple(str(mine.get(macro, "")) for macro in food.MOST)))

    async def _drink(self, interaction: discord.Interaction, count: int) -> None:
        bot, user_id = interaction.client, interaction.user.id
        food.drink(bot.conn, user_id, count, bot.today())
        changed(bot, user_id)
        await interaction.response.edit_message(**panel(bot, user_id, water_last=True))


class FoodModal(ui.GatedModal, title="Something new"):
    """For someone who only writes down what they had."""

    def __init__(self, bot, user_id: int, typed: tuple = ()):
        super().__init__()
        what, slot, groups = typed or ("", food.slot_for(bot.now()), ())
        self.what, self.slot = _what(what), when_menu(slot)
        self.groups = discord.ui.CheckboxGroup(required=False, min_values=0, max_values=len(food.GROUPS), options=[
            discord.CheckboxGroupOption(label=label, value=code, default=code in groups) for code, label in food.GROUPS.items()])
        self.add_item(Label(text="What did you have?", component=self.what))
        self.add_item(Label(text="When?", component=self.slot))
        self.add_item(Label(text="What was in it?", description="Only if you like. It colors in your week under Progress.", component=self.groups))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        bot, user_id = interaction.client, interaction.user.id
        slot = next(iter(self.slot.values), None)
        try:
            await _add(interaction, self.what.value, slot, self.groups.values)
        except UserError as error:
            typed = (self.what.value, slot, self.groups.values)
            await say(interaction, f"{error}\nWhat you typed is still here.", view=RetryView(lambda: FoodModal(bot, user_id, typed)))


def _what(typed: str) -> discord.ui.TextInput:
    return discord.ui.TextInput(placeholder="Oatmeal with berries", max_length=food.MOST_WHAT, default=typed)


def when_menu(slot: str | None) -> discord.ui.Select:
    return discord.ui.Select(required=False, options=[
        discord.SelectOption(label=name.capitalize(), value=name, default=name == slot) for name in food.SLOTS])


async def _add(interaction: discord.Interaction, what: str, slot: str | None, groups=(), **macros: int | None) -> None:
    bot, user_id = interaction.client, interaction.user.id
    food.add(bot.conn, user_id, what, bot.now(), slot=slot, groups=groups, **macros)
    changed(bot, user_id)
    await interaction.response.edit_message(**panel(bot, user_id))


# ---- calories, protein, carbs and fat
def _number(text: str, macro: str) -> int | None:
    """Labels have halves and a g, and an empty box is not a 0."""
    try:
        return round(lookup.number(text.lower().removesuffix("g"))) if text else None
    except (ValueError, OverflowError):
        raise UserError(f"{macro.capitalize()} should be a number, like 20, or empty.") from None


def typed_macros(typed: tuple[str, ...]) -> dict[str, int | None]:
    return {macro: _number(text, macro) for macro, text in zip(food.MOST, typed)}


def macro_fields(example: tuple[str, ...]) -> tuple[Field, ...]:
    return tuple(Field("Calories" if macro == "calories" else f"{macro.capitalize()}, in grams", shown, max_length=7)
                 for macro, shown in zip(food.MOST, example))


async def _save_targets(interaction: discord.Interaction, *typed: str) -> None:
    bot, user_id = interaction.client, interaction.user.id
    food.set_targets(bot.conn, user_id, **typed_macros(typed))
    await interaction.response.edit_message(**panel(bot, user_id))


TARGETS = Form("Daily targets", macro_fields(("Leave it empty for no target",) * len(food.MOST)), _save_targets)


def by_hand(what: str, slot: str | None) -> QuickModal:
    """For a package with a label. It's on the list of usual things from then on."""
    async def save(interaction: discord.Interaction, what: str, *typed: str) -> None:
        await _add(interaction, what, slot, **typed_macros(typed))

    form = Form("Type the numbers", (Field("What did you have?", "Granola bar", True, food.MOST_WHAT), *macro_fields(("190", "4", "29", "7.5"))), save)
    return QuickModal(form, (what, *[""] * len(food.MOST)))


class LookUp(ui.GatedModal, title="Something new"):
    def __init__(self, bot):
        super().__init__()
        self.what, self.slot = _what(""), when_menu(food.slot_for(bot.now()))
        self.add_item(Label(text="What did you have?", description="One food at a time. I'll look up what's in it.", component=self.what))
        self.add_item(Label(text="When?", component=self.slot))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        what, slot = " ".join(self.what.value.split()), next(iter(self.slot.values), None)
        found = lookup.find(what)
        text = (f"## 🔎 {esc(what)}\nWhich one is closest?\n-# Numbers for everyday foods, from the USDA's FoodData Central. "
                "For a package with a label, type the numbers yourself." if found else
                f"I don't know {esc(what)} yet. Type the numbers from the label, or leave them empty.")
        await interaction.response.edit_message(content=text, view=Found(found, what, slot))


class Found(ui.GatedView):
    def __init__(self, found: list[lookup.Food], what: str, slot: str | None):
        super().__init__(timeout=3600)
        self.what, self.slot = what, slot
        self.pick.options = [discord.SelectOption(label=ui.clip(item.name, 100), value=str(item.id), description=_portion_text(item, item.portions[0]))
                             for item in found]
        if not found:
            self.remove_item(self.pick)

    @discord.ui.select(placeholder="Pick one")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await interaction.response.send_modal(HowMuch(lookup.get(int(select.values[0])), self.slot))

    @discord.ui.button(label="Type the numbers", emoji="✏️")
    async def type(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(by_hand(self.what, self.slot))

    @discord.ui.button(label="Look again", emoji="🔎")
    async def again(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(LookUp(interaction.client))

    @discord.ui.button(label="Back", emoji="↩️")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**panel(interaction.client, interaction.user.id))


def _portion_text(item: lookup.Food, portion: lookup.Portion) -> str:
    return ui.clip(f"{portion.label}: {macros_text(item.inside(portion.grams))}", 100)


class HowMuch(ui.GatedModal, title="How much?"):
    def __init__(self, item: lookup.Food, slot: str | None, typed: tuple[str, str] = ("0", "1")):
        super().__init__()
        self.item, self.slot = item, slot
        self.portion = discord.ui.Select(options=[
            discord.SelectOption(label=ui.clip(portion.label, 100), value=str(index), default=str(index) == typed[0],
                                 description=macros_text(item.inside(portion.grams)))
            for index, portion in enumerate(item.portions)])
        self.count = discord.ui.TextInput(placeholder="2, 1.5 or 1/2", max_length=10, default=typed[1])
        self.add_item(Label(text=ui.clip(item.name, 45), description="Pick a size.", component=self.portion))
        self.add_item(Label(text="How many of those?", component=self.count))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        chosen = self.portion.values[0]
        portion = self.item.portions[int(chosen)]
        try:
            count = lookup.how_many(self.count.value)
            amount = ui.clip(lookup.amount_text(portion, count), 40)
            what = f"{ui.clip(self.item.name, food.MOST_WHAT - len(amount) - 2)}, {amount}"
            await _add(interaction, what, self.slot, (self.item.group,), **self.item.inside(portion.grams * float(count)))
        except UserError as error:
            typed = (chosen, self.count.value)
            await say(interaction, f"{error}\nWhat you picked is still here.", view=RetryView(lambda: HowMuch(self.item, self.slot, typed)))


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
                                 "-# Calories and macros are never shown to anyone else, and are off until you turn them on. Both are under **👀 What I share**.",
                      "view": WhoSees()}
        else:
            opened = panel(bot, user_id)
        await interaction.response.send_message(**opened, ephemeral=True)
