"""Tap instead of type: the ➕ Add menu with its short forms, and /help."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands

from .. import ui
from ..bot import CHANNELS, HomebaseBot, say
from ..core import bills, db, meals, projects, recur
from ..core.errors import UserError
from .bills import add_bill, parse_split
from .chores import add_chore, tell
from .groceries import add_and_reply
from .meals import plan_meal
from .projects import new_task


@dataclass
class Field:
    label: str
    example: str
    required: bool = False
    max_length: int = 60


@dataclass
class Form:
    title: str
    fields: tuple[Field, ...]
    save: Callable[..., Awaitable[None]]  # (interaction, *stripped values)


class QuickModal(ui.GatedModal):
    def __init__(self, form: Form, typed: tuple[str, ...] = ()):
        super().__init__(title=ui.clip(form.title, 45))
        self.form = form
        self.inputs = []
        for index, field in enumerate(form.fields):
            box = discord.ui.TextInput(label=field.label, placeholder=field.example, required=field.required,
                                       max_length=field.max_length, default=typed[index] if typed else None,
                                       style=discord.TextStyle.paragraph if field.max_length > 300 else discord.TextStyle.short)
            self.add_item(box)
            self.inputs.append(box)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        values = tuple(box.value.strip() for box in self.inputs)
        try:
            await self.form.save(interaction, *values)
        except UserError as error:
            await say(interaction, f"{error}\nWhat you typed is still here.", view=RetryView(lambda: QuickModal(self.form, values)))


class RetryView(ui.GatedView):
    def __init__(self, reopen: Callable[[], ui.GatedModal]):
        super().__init__(timeout=3600)
        self.reopen = reopen

    @discord.ui.button(label="Try again", emoji="✏️", style=discord.ButtonStyle.primary)
    async def retry(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(self.reopen())


def whole_number(text: str, default: int) -> int:
    if not text:
        return default
    if not text.isdecimal():
        raise UserError("Points should be a whole number, like 10.")
    return int(text)


async def _thinking(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)


def chore_owner(bot: HomebaseBot, who: str, me: int) -> str:
    if who.casefold() in ("", "anyone", "either"):
        return "anyone"
    if who.casefold() in ("turns", "take turns", "both", "rotate"):
        return "rotate"
    return str(ui.person(bot, who, me))


async def save_chore(interaction, name: str, often: str, points: str, who: str) -> None:
    bot = interaction.client
    value, owner = whole_number(points, 10), chore_owner(bot, who, interaction.user.id)
    await _thinking(interaction)
    await tell(interaction, add_chore(bot, name, often or "every week", value, owner))


async def save_dinner(interaction, title: str, day: str, cook: str) -> None:
    bot = interaction.client
    when = ui.parse_day(day or "today", bot.today())
    cook_id = ui.person(bot, cook, interaction.user.id)
    # naming a saved recipe attaches it, so its ingredients can go on the list
    from .recipes import RecipesButton, ShopForButton
    recipe = next((r["id"] for r in meals.recipes(bot.conn) if r["name"].casefold() == title.casefold()), None)
    text = plan_meal(bot, when, "dinner", title, recipe, cook_id, db.member_name(bot.conn, cook_id) if cook_id else "")
    await _thinking(interaction)
    await tell(interaction, text, mine=ui.persistent(ShopForButton(recipe) if recipe else RecipesButton()))


async def save_groceries(interaction, items: str) -> None:
    await add_and_reply(interaction, items, ephemeral=True)


async def save_event(interaction, title: str, day: str, at: str, place: str, often: str) -> None:
    bot = interaction.client
    first = ui.parse_day(day, bot.today())
    rule = recur.parse(often or "once", first)
    await bot.get_cog("Events").create(interaction, title, first, at, rule, location=place)


async def save_bill(interaction, name: str, amount: str, due: str, often: str, split: str) -> None:
    bot = interaction.client
    cents = bills.parse_money(amount)
    first = ui.parse_day(due, bot.today())
    text = add_bill(bot, name, cents, often or "monthly", first, split=parse_split(bot, split, interaction.user.id))
    await _thinking(interaction)
    await tell(interaction, text)


async def _save_task(interaction, project_id: int, title: str, points: str) -> None:
    text = new_task(interaction.client, project_id, title, whole_number(points, 10))
    await _thinking(interaction)
    await tell(interaction, text)


async def save_project(interaction, name: str, title: str, points: str) -> None:
    bot = interaction.client
    value = whole_number(points, 10)
    with db.tx(bot.conn):  # a refused task must not leave an empty project behind for the retry to trip on
        project_id = projects.create(bot.conn, name, "", bot.now())
        text = new_task(bot, project_id, title, value)
    await _thinking(interaction)
    await tell(interaction, text)


DAY = "today, friday or 1/15"
TASK_FIELDS = (Field("What needs doing?", "Buy paint", True, 80), Field("Points (1 to 20)", "Empty means 10", max_length=3))

FORMS = {
    "chore": Form("New chore", (
        Field("Chore", "Dishes", True),
        Field("How often?", "Empty means every week. Or: every day, mondays"),
        Field("Points (1 to 50)", "Empty means 10", max_length=3),
        Field("Who?", "Empty means anyone. Or: me, take turns, a name")), save_chore),
    "dinner": Form("Plan dinner", (
        Field("What's for dinner?", "Tacos", True, 100),
        Field("Which day?", "Empty means today. Or: friday, 1/15", max_length=20),
        Field("Who's cooking?", "me, a name, or leave empty")), save_dinner),
    "groceries": Form("Add groceries", (
        Field("What do we need?", "milk, 2 avocados, eggs x12", True, 1000),), save_groceries),
    "event": Form("New event", (
        Field("What's happening?", "Dentist", True, 100),
        Field("Which day?", DAY, True, 20),
        Field("What time?", "7pm. Empty means all day", max_length=10),
        Field("Where?", "Main St, or leave empty", max_length=100),
        Field("Repeats?", "Empty means once. Or: every week, monthly")), save_event),
    "bill": Form("New bill", (
        Field("Bill", "Electric", True),
        Field("How much?", "45 or $1,200", True, 20),
        Field("When is it due?", DAY, True, 20),
        Field("How often?", "Empty means monthly. Or: once, yearly"),
        Field("How do you split it?", "Empty means half each. Or: me 60, if you pay 60%")), save_bill),
}
NEW_PROJECT = Form("New project", (Field("Project name", "Paint the bedroom", True), *TASK_FIELDS), save_project)


def task_form(project) -> Form:
    async def save(interaction, title: str, points: str) -> None:
        await _save_task(interaction, project["id"], title, points)

    return Form(f"Task for {project['name']}", TASK_FIELDS, save)


class ProjectPick(ui.GatedView):
    def __init__(self, rows):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=ui.clip(r["name"], 100), value=str(r["id"])) for r in rows[:24]]
        self.pick.add_option(label="Start a new project", value="new", emoji="➕")

    @discord.ui.select(placeholder="Which project?")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        value = select.values[0]
        form = NEW_PROJECT if value == "new" else task_form(projects.get(interaction.client.conn, int(value)))
        await interaction.response.send_modal(QuickModal(form))


def typed_over(typed: tuple[str, ...], filled: tuple[str, ...]) -> list[str | None]:
    """What someone changed in a filled-in form, with None for a box they left alone."""
    if typed == filled:
        raise UserError("Nothing was changed.")
    return [new if new != old else None for new, old in zip(typed, filled)]


@dataclass
class Editable:
    """Something people can change or remove from a button: pick one, then a filled-in form or a question."""
    word: str
    rows: Callable[[HomebaseBot], list[tuple[int, str, str]]]  # id, name, a few words about it
    form: Callable[[HomebaseBot, int], QuickModal]
    remove: Callable[[HomebaseBot, int], str]  # returns its name


async def pick_to_change(interaction: discord.Interaction, kind: Editable) -> None:
    rows = kind.rows(interaction.client)
    if not rows:
        raise UserError(f"There's no {kind.word} to change yet.")
    text = "Which one?" + (f"\n-# These are the first 25. `/{kind.word} edit` finds the others." if len(rows) > 25 else "")
    await interaction.response.send_message(text, view=ChangePick(kind, rows[:25]), ephemeral=True)


class ChangePick(ui.GatedView):
    def __init__(self, kind: Editable, rows):
        super().__init__()
        self.kind, self.names = kind, {str(item_id): name for item_id, name, _ in rows}
        self.pick.options = [discord.SelectOption(label=ui.clip(name, 100), description=ui.clip(about, 100), value=str(item_id))
                             for item_id, name, about in rows]

    @discord.ui.select(placeholder="Pick one")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        name = discord.utils.escape_markdown(self.names[select.values[0]])
        await interaction.response.edit_message(content=f"**{name}**", view=ChangeCard(self.kind, int(select.values[0]), name))


class ChangeCard(ui.GatedView):
    def __init__(self, kind: Editable, item_id: int, name: str):
        super().__init__()
        self.kind, self.item_id, self.name = kind, item_id, name

    @discord.ui.button(label="Change", emoji="✏️", style=discord.ButtonStyle.primary)
    async def change(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(self.kind.form(interaction.client, self.item_id))

    @discord.ui.button(label="Remove", emoji="🗑️")
    async def remove(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=f"Remove **{self.name}**?", view=ConfirmRemove(self.kind, self.item_id, self.name))


class ConfirmRemove(ui.GatedView):
    def __init__(self, kind: Editable, item_id: int, name: str):
        super().__init__()
        self.kind, self.item_id, self.name = kind, item_id, name

    @discord.ui.button(label="Yes, remove it", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot = interaction.client
        text = f"🗑️ Removed **{discord.utils.escape_markdown(self.kind.remove(bot, self.item_id))}**."
        bot.refresh_dashboard()
        await interaction.response.edit_message(content=text, view=None)
        await bot.post("home", text)

    @discord.ui.button(label="Keep it")
    async def keep(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=f"**{self.name}**", view=ChangeCard(self.kind, self.item_id, self.name))


class AddMenu(ui.GatedView):
    async def _open(self, interaction: discord.Interaction, key: str) -> None:
        await interaction.response.send_modal(QuickModal(FORMS[key]))

    @discord.ui.button(label="Chore", emoji="🧹")
    async def chore(self, interaction, button):
        await self._open(interaction, "chore")

    @discord.ui.button(label="Dinner", emoji="🍽️")
    async def dinner(self, interaction, button):
        await self._open(interaction, "dinner")

    @discord.ui.button(label="Groceries", emoji="🛒")
    async def groceries(self, interaction, button):
        await self._open(interaction, "groceries")

    @discord.ui.button(label="Event", emoji="📅")
    async def event(self, interaction, button):
        await self._open(interaction, "event")

    @discord.ui.button(label="Bill", emoji="🧾")
    async def bill(self, interaction, button):
        await self._open(interaction, "bill")

    @discord.ui.button(label="Project task", emoji="🔨")
    async def project(self, interaction, button):
        rows = projects.listing(interaction.client.conn, "active")
        if rows:
            await interaction.response.send_message("Which project is it for?", view=ProjectPick(rows), ephemeral=True)
        else:
            await interaction.response.send_modal(QuickModal(NEW_PROJECT))


class AddButton(ui.GatedButton, template=r"hb:quick:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add", emoji="➕", style=discord.ButtonStyle.primary, custom_id="hb:quick:add"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message("What would you like to add?", view=AddMenu(), ephemeral=True)


class PlanDinnerButton(ui.GatedButton, template=r"hb:quick:dinner"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Plan dinner", emoji="🍽️", custom_id="hb:quick:dinner"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(QuickModal(FORMS["dinner"]))


# key: (emoji, title, text). {guide}, {home}, {dashboard}, {calendar}, {bills}, {rewards}, {fitness}, {groceries}, {photos} become channel mentions.
TOPICS = {
    "start": ("👋", "Getting started",
              "• {guide} shows you around.\n"
              "• {dashboard} is today. Tap a thing when it's done.\n"
              "• Tap **➕ Add** there to put anything in.\n"
              "• Tapped by mistake? **↩️ Undo** there takes back a chore, dinner, workout, task or care for Wilson from the last two days.\n"
              "• **☰ More** has your points, the week so far and the rest."),
    "chores": ("🧹", "Chores & points",
               "• Tap a chore's button in {dashboard} when it's done. That's your points.\n"
               "• Can't choose? **🎲 Pick for me** does it for you.\n"
               "• Did it together? Tap **🤝 We did it together** on the answer you get.\n"
               "• Add one with **➕ Add** > Chore. See them all with **☰ More** > All chores.\n"
               "• Tap **💛 Thanks** under something your partner did.\n"
               "• Going away? **☰ More** > Away pauses streaks.\n"
               "• Change or remove one with **☰ More** > All chores > **✏️ Change a chore**."),
    "meals": ("🍽️", "Meals & groceries",
              "• Tap **🍽️ Plan dinner** in {dashboard}, then **🍳 Cooked** when it's made. That earns points.\n"
              "• Stuck? **☰ More** > Wilson picks dinner, from your saved recipes.\n"
              "• Add shopping with **➕ Add** > Groceries, then tap items in {groceries} as you buy them.\n"
              "• Save what you often make with **📖 Recipes** in {groceries}. From there you can plan one, put what it needs on the list "
              "and write down that you had some. `/meal shop` adds everything for the week."),
    "workouts": ("💪", "Workouts & food",
                 "• Pick a workout plan with **📝 My plan** in {fitness}, or write your own.\n"
                 "• Tap **💪 Workout** there or in {dashboard}. It shows what's next in your plan, and **✅ Did it** logs it. 10 minutes or more earns points.\n"
                 "• Done something else? **🏃 Something else** is on the same card.\n"
                 "• Tap **🍎 Food** to write down what you had, or some of a recipe. It earns nothing and nobody keeps score.\n"
                 "• **📈 Progress** has your graphs and your weight. Only you see them.\n"
                 "• **👀 What I share** decides what your partner sees. Weights you lift, calories and macros are never shown. It also turns macros on.\n"
                 "• Pick your weekly goal with `/fit target`."),
    "calendar": ("📅", "Calendar",
                 "• {calendar} shows the month and what's coming up, for both of you.\n"
                 "• Tap **➕ Add event** there. Repeats and a place are optional.\n"
                 "• Tap **✏️ Change or remove** when plans change.\n"
                 "• **🔎 Look ahead** pages through the next months. **📲 Add to my phone** gives you a file for your own calendar app.\n"
                 "• With a shared Google calendar connected, plans go both ways within a few minutes. A small line in {calendar} says so.\n"
                 "• Something with a time gets a reminder an hour before.\n"
                 "• Looking forward to a trip? `/event add` can count down the days."),
    "bills": ("🧾", "Bills",
              "• {bills} lists them all. Tap **✅ Paid**, say how much and who paid.\n"
              "• The post in {home} says what the other one owes. {bills} keeps one total for all bills together.\n"
              "• Settled up? Tap **💸 Paid back** there.\n"
              "• It's half each unless you say otherwise: **✏️ Change or remove**, or when you add it. **me 60** means you pay 60%, and **me** means it's all yours.\n"
              "• On the day it's due you can tap **✅ Paid** in {dashboard} too, or on the reminder in {home}. The post it makes has an **Undo**.\n"
              "• `/bill chart` graphs spending."),
    "projects": ("📸", "Projects & photos",
                 "• **➕ Add** > Project task, then **☰ More** > Projects to tick tasks off.\n"
                 "• Tap **📷 Add a photo** in {photos}.\n"
                 "• **🖼️ Show an old one** brings one back."),
    "wilson": ("🐶", "Wilson",
               "• The more you two get done, the livelier Wilson gets. On quiet days he naps.\n"
               "• Tap **🐶 Feed or walk Wilson** in {dashboard}, then Fed, Walked, Treat or Pet.\n"
               "• Dress him up with **🛍️ Outfits**, on the same panel.\n"
               "• Get enough done together in a day and he dreams of somewhere that night. See his **📖 Scrapbook**, on the same panel.\n"
               "• **☰ More** > Note has him carry a few words to your partner."),
    "store": ("🎁", "Rewards",
              "• Tap **Get** next to a reward in {rewards} to spend points on it.\n"
              "• Your partner taps **✅ It happened** on the post in {home} once it has. **⏳ Waiting** in {rewards} lists what's still to come.\n"
              "• Save up together with **🎯 Shared goal**, right there too.\n"
              "• Make your own with **➕ Add a reward** in {rewards}. **✏️ Change or remove** is next to it."),
}


def help_embed(bot: HomebaseBot, key: str) -> discord.Embed:
    emoji, title, text = TOPICS[key]
    rooms = {name: bot.where(name) for name in CHANNELS}
    return ui.embed(f"{emoji} {title}", text.format(**rooms))


class HelpView(ui.GatedView):
    def __init__(self):
        super().__init__(timeout=3600)
        self.pick.options = [discord.SelectOption(label=title, value=key, emoji=emoji)
                             for key, (emoji, title, _) in TOPICS.items()]

    @discord.ui.select(placeholder="What would you like to know about?")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await interaction.response.edit_message(embed=help_embed(interaction.client, select.values[0]), view=self)


async def show_help(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(embed=help_embed(interaction.client, "start"), view=HelpView(), ephemeral=True)


class HelpButton(ui.GatedButton, template=r"hb:quick:help"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Help", emoji="❓", custom_id="hb:quick:help"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await show_help(interaction)


class Quick(commands.Cog):
    def __init__(self, bot: HomebaseBot):
        self.bot = bot

    @app_commands.command(name="help", description="How everything works")
    async def help_(self, interaction: discord.Interaction) -> None:
        await show_help(interaction)


async def setup(bot: HomebaseBot) -> None:
    await bot.add_cog(Quick(bot))
    bot.add_dynamic_items(AddButton, HelpButton, PlanDinnerButton)
