"""The workouts and food room: one living message with a line or two for each of you. Everything tapped there answers privately."""
import calendar
from collections.abc import Callable
from datetime import date, timedelta

import discord
from discord.ui import ActionRow, Container, Separator, TextDisplay
from discord.utils import escape_markdown as esc

from .. import charts, ui
from ..core import db, fitness, food, plans, prefs
from ..core.errors import UserError
from .fitness import PRIVACY, LogWorkoutButton, LogWorkoutModal, logged_text, praise, tell_home, whole_minutes
from .food import FoodButton, glasses
from .quick import Field, Form, QuickModal

CARE = "General plans, not medical advice. Stop if something hurts, and ask a doctor first if you're not sure."
NO_PLAN = "You don't have a plan yet. Tap 📝 My plan to pick one."


def _on(day: date, today: date) -> str:
    return "tomorrow" if day == today + timedelta(days=1) else f"on {day:%A}"


# ---- today's workout
def workout_card(bot, user_id: int, index: int | None = None) -> dict:
    """One day of someone's plan, the next one unless they picked another: what to do, what they did last time and a button to log it."""
    conn, today = bot.conn, bot.today()
    now = plans.today(conn, user_id, today)
    if now is None:
        raise UserError(NO_PLAN)
    index, rows = now.index if index is None else index % len(now.plan.days), []
    if index == now.index and not now.due:
        rows += [("✅ You did one today, nice." if now.done else "😌 Today is a rest day.")
                 + f" This one is next, {_on(now.on, today)}. You can still do it now if you like.", ""]
    day = now.plan.days[index]
    lifts = plans.suggest(conn, user_id, day)
    for exercise, lift in zip(day.exercises, lifts):
        before = plans.last(conn, user_id, exercise)
        row = f"**{esc(exercise.name)}** {plans.goal(exercise)}" + (f" · last time {plans.numbers(before)}" if before else "")
        if before and before.counts != lift.counts:
            row += f" · ✅ logs {plans.numbers(lift)}"
        if hint := plans.hint(exercise, before):
            row += f"\n-# 💡 {hint}"
        rows.append(row)
    minutes = plans.estimate(day)
    embed = ui.embed(f"💪 {esc(day.name)}", ui.lines(rows, 4096))
    embed.set_footer(text=f"About {minutes} minutes. ✅ logs last time's numbers, or the low end of the plan the first time. "
                          "✏️ is for other numbers, or to add a weight, like Goblet squat: 25 lb x 10, 10, 10")
    return {"embed": embed, "view": WorkoutCard(now, index, minutes, lifts)}


async def open_workout(interaction: discord.Interaction) -> None:
    if plans.get(interaction.client.conn, interaction.user.id):
        await interaction.response.send_message(**workout_card(interaction.client, interaction.user.id), ephemeral=True)
    else:
        await interaction.response.send_modal(LogWorkoutModal())


NUMBERS = (Field("Minutes", "30", True, 3),
           Field("What you did. Delete a line you skipped", "Goblet squat: 25 lb x 10, 10, 10", max_length=3000),
           Field("Note (optional)", "Only for you", max_length=200))


class WorkoutCard(ui.GatedView):
    """Opened before a workout and tapped after it, so it works for hours."""

    def __init__(self, now: plans.Today, index: int, minutes: int, lifts: tuple[plans.Lift, ...]):
        super().__init__(timeout=6 * 3600)
        self.now, self.index, self.minutes, self.lifts = now, index, minutes, lifts
        if len(now.plan.days) == 1:
            self.remove_item(self.another)

    async def _log(self, interaction: discord.Interaction, minutes: int, lifts: tuple[plans.Lift, ...], note: str) -> None:
        bot = interaction.client
        result = plans.log_planned(bot.conn, interaction.user.id, self.now, self.index, minutes, lifts, note, bot.now())
        bot.refresh_dashboard()
        text = logged_text(interaction, result["kind"], minutes, result)
        bests = ui.lines([f"⭐ New best: {esc(name)}, {amount}" for name, amount in result["bests"]], 1200, "")
        await interaction.response.edit_message(content=f"{text}{praise(bot)}\n{bests}".strip(), embed=None, view=None)
        await tell_home(interaction, result, text)

    @discord.ui.button(label="Did it", emoji="✅", style=discord.ButtonStyle.success)
    async def did(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._log(interaction, self.minutes, self.lifts, "")

    @discord.ui.button(label="Change the numbers", emoji="✏️")
    async def change(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        day = self.now.plan.days[self.index]

        async def save(interaction: discord.Interaction, minutes: str, done: str, note: str) -> None:
            await self._log(interaction, whole_minutes(minutes), plans.parse_log(done, day), note)

        await interaction.response.send_modal(QuickModal(Form(day.name, NUMBERS, save), (str(self.minutes), plans.render_log(self.lifts), "")))

    @discord.ui.button(label="Another day", emoji="🔀")
    async def another(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Which one?", embed=None, view=DayPick(self.now.plan))

    @discord.ui.button(label="Something else", emoji="🏃")
    async def other(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(LogWorkoutModal())


class DayPick(ui.GatedView):
    def __init__(self, plan: plans.Plan):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=day.name, description=ui.clip(", ".join(e.name for e in day.exercises), 100), value=str(index))
                             for index, day in enumerate(plan.days)]

    @discord.ui.select(placeholder="Pick a day of your plan")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await interaction.response.edit_message(content=None, **workout_card(interaction.client, interaction.user.id, int(select.values[0])))


# ---- my plan
EXAMPLE = "Full body A\nSquat 3x8-12\nPlank 3x30s\n\nFull body B\nPush-up 3x8-12\nWalk 20 min"
OWN_FIRST = ("Already have a plan? Tap **✏️ Write or paste my own**. Give each day a name with its exercises under it, "
             f"and leave a blank line between days, like this:\n```\n{EXAMPLE}\n```\nYou can change it any time.")
OWN_DAYS = (plans.MON, plans.WED, plans.FRI)
PLAN_FIELDS = (Field("Name", "My plan", max_length=plans.MOST_NAME),
               # a few more than MOST_TEXT, so that what we wrote out tidier than it was typed always fits
               Field("One line each, a blank line between days", "Full body A, then Squat 3x8-12, Plank 3x30s, Walk 20 min", True, 4000))


def plan_embed(name: str, days: tuple[plans.Day, ...], weekdays: tuple[int, ...]) -> discord.Embed:
    rows = [f"🗓️ {', '.join(calendar.day_abbr[i] for i in weekdays)}"]
    for day in days:
        rows += ["", f"**{esc(day.name)}** · about {plans.estimate(day)} min", *(f"{esc(e.name)} {plans.goal(e)}" for e in day.exercises)]
    return ui.embed(f"📝 {esc(name)}", ui.lines(rows, 4096))


def plan_progress(bot, user_id: int) -> str:
    """Their plan this week, or nothing without one."""
    mine = plans.progress(bot.conn, user_id, bot.today())
    if mine is None:
        return ""
    week, days, every = min(mine[0], mine[1]), *mine[1:]
    return f"📝 Your plan this week: {week} of {days} days\n{ui.bar(week, days)}\n-# {every} workout{'' if every == 1 else 's'} from this plan so far."


def plan_card(bot, user_id: int, content: str | None = None) -> dict:
    plan = plans.get(bot.conn, user_id)
    if plan is None:
        raise UserError(NO_PLAN)
    shown = [content, plan_progress(bot, user_id)]
    return {"content": "\n".join(filter(None, shown)), "embed": plan_embed(plan.name, plan.days, plan.weekdays), "view": PlanCard()}


def starters(content: str) -> dict:
    return {"content": content, "embed": None, "view": StarterPick()}


async def _save_own(interaction: discord.Interaction, name: str, body: str) -> None:
    """Kept at once, so that a long text can't be lost, and then the days."""
    bot, user_id = interaction.client, interaction.user.id
    plans.save(bot.conn, user_id, name, body, OWN_DAYS)
    bot.refresh_dashboard()
    await ask_days(interaction, "Your plan is saved. Which days suit you?", plan_card(bot, user_id)["embed"], OWN_DAYS, "Use these days", plans.set_weekdays)


async def _save_change(interaction: discord.Interaction, name: str, body: str) -> None:
    bot, user_id = interaction.client, interaction.user.id
    plans.edit(bot.conn, user_id, name, body)
    bot.refresh_dashboard()
    await interaction.response.edit_message(**plan_card(bot, user_id, f"Saved. Next up: **{esc(plans.today(bot.conn, user_id, bot.today()).day.name)}**."))


async def ask_days(interaction: discord.Interaction, content: str, embed: discord.Embed, weekdays: tuple[int, ...], label: str,
                   save: Callable[[object, int, tuple[int, ...]], None]) -> None:
    """A new plan comes with a word of care."""
    embed.set_footer(text=CARE)
    await interaction.response.edit_message(content=content, embed=embed, view=PickDays(weekdays, label, save))


class StarterPick(ui.GatedView):
    def __init__(self):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=s.name, description=f"{s.needs}. {s.about}", value=code) for code, s in plans.STARTERS.items()]

    @discord.ui.button(label="Write or paste my own", emoji="✏️", style=discord.ButtonStyle.primary, row=0)
    async def own(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(QuickModal(Form("My own plan", PLAN_FIELDS, _save_own)))

    @discord.ui.select(placeholder="Or start from a ready-made one", row=1)
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        starter = plans.STARTERS[select.values[0]]

        def save(conn, user_id: int, weekdays: tuple[int, ...]) -> None:
            plans.save(conn, user_id, starter.name, starter.body, weekdays)

        await ask_days(interaction, f"{starter.about}. You can change anything later. Which days suit you?",
                       plan_embed(starter.name, plans.parse(starter.body), starter.weekdays), starter.weekdays, "Start this plan", save)


class PickDays(ui.GatedView):
    """The days of the week, with a button for someone who is happy with the ones already picked."""

    def __init__(self, weekdays: tuple[int, ...], label: str, save: Callable[[object, int, tuple[int, ...]], None]):
        super().__init__(timeout=3600)
        self.weekdays, self.save = weekdays, save
        self.done.label = label
        self.pick.options = [discord.SelectOption(label=name, value=str(i), default=i in weekdays) for i, name in enumerate(calendar.day_name)]

    @discord.ui.select(placeholder="Which days?", min_values=1, max_values=7)
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        self.weekdays = tuple(map(int, select.values))
        await interaction.response.defer()

    @discord.ui.button(emoji="✅", style=discord.ButtonStyle.success)
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot, user_id = interaction.client, interaction.user.id
        self.save(bot.conn, user_id, self.weekdays)
        bot.refresh_dashboard()
        text = "All set. On the day, tap **💪 Workout**."
        if prefs.get(bot.conn, user_id).share_plan:
            text += "\n-# You both see which day is up, never your exercises or weights. Change that under **👀 What I share**."
        await interaction.response.edit_message(**plan_card(bot, user_id, text))


class PlanCard(ui.GatedView):
    @discord.ui.button(label="Change", emoji="✏️", style=discord.ButtonStyle.primary)
    async def change(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        plan = plans.get(interaction.client.conn, interaction.user.id)
        if plan is None:
            raise UserError(NO_PLAN)
        await interaction.response.send_modal(QuickModal(Form("Change my plan", PLAN_FIELDS, _save_change), (plan.name, plan.body)))

    @discord.ui.button(label="Days", emoji="📅")
    async def days(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        plan = plans.get(interaction.client.conn, interaction.user.id)
        if plan is None:
            raise UserError(NO_PLAN)
        await interaction.response.edit_message(content="Which days suit you?", view=PickDays(plan.weekdays, "Use these days", plans.set_weekdays))

    @discord.ui.button(label="Pick another", emoji="🔁")
    async def swap(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**starters(f"A new one takes the place of your plan. What you've logged stays.\n\n{OWN_FIRST}"))

    @discord.ui.button(label="Remove", emoji="🗑️")
    async def remove(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Remove your plan? What you've logged stays.", view=ConfirmRemovePlan())


class ConfirmRemovePlan(ui.GatedView):
    @discord.ui.button(label="Yes, remove it", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        plans.remove(interaction.client.conn, interaction.user.id)
        interaction.client.refresh_dashboard()
        await interaction.response.edit_message(content="Removed. Tap **📝 My plan** whenever you want a new one.", embed=None, view=None)

    @discord.ui.button(label="Keep it")
    async def keep(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**plan_card(interaction.client, interaction.user.id))


class PlanButton(ui.GatedButton, template=r"hb:plan:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="My plan", emoji="📝", custom_id="hb:plan:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        bot, user_id = interaction.client, interaction.user.id
        shown = (plan_card(bot, user_id) if plans.get(bot.conn, user_id) else
                 starters(OWN_FIRST))
        await interaction.response.send_message(**{key: value for key, value in shown.items() if value}, ephemeral=True)


# ---- progress
UNIT_NAMES = {"reps": "reps", "sec": "seconds", "min": "minutes"}


def _picture(conn, user_id: int, today: date, page: str) -> tuple:
    """The chart for a page of someone's own progress, and what it draws. Any other page is an exercise."""
    if page == "minutes":
        return charts.workout_minutes, {db.member_name(conn, user_id): fitness.weekly_minutes(conn, user_id, today)}
    if page == "food":
        return charts.food_week, food.week(conn, user_id, today)
    if page == "macros":
        return charts.macro_week, food.macro_week(conn, user_id, today), food.targets(conn, user_id)
    if page == "weight":
        return charts.weight_trend, fitness.weight_history(conn, user_id)
    unit, _, name = page.partition(":")
    return charts.exercise_trend, name, *plans.trend(conn, user_id, name, unit)


def _progress_page(bot, user_id: int, page: str) -> dict:
    said = [plan_progress(bot, user_id) if page == "minutes" else "", f"-# {PRIVACY}"]
    return {"content": "\n".join(filter(None, said)),
            "view": ProgressView(plans.exercises(bot.conn, user_id), page, prefs.get(bot.conn, user_id).numbers)}


async def show_progress(interaction: discord.Interaction, page: str) -> None:
    """Redraw the private progress message on another page."""
    bot, user_id = interaction.client, interaction.user.id
    await interaction.response.defer()
    picture = await bot.render(*_picture(bot.conn, user_id, bot.today(), page))
    await interaction.edit_original_response(attachments=[picture], **_progress_page(bot, user_id, page))


async def _save_weight(interaction: discord.Interaction, pounds: str) -> None:
    try:
        value = float(pounds)
    except ValueError:
        raise UserError("Type your weight in pounds, like 150.5.") from None
    fitness.log_weight(interaction.client.conn, interaction.user.id, value, interaction.client.today())
    await show_progress(interaction, "weight")


WEIGHT_FORM = Form("Log my weight", (Field("Pounds", "150.5", True, 6),), _save_weight)


class ProgressView(ui.GatedView):
    def __init__(self, exercises: list[tuple[str, str]], page: str, numbers: bool):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=name, description=UNIT_NAMES[unit], value=f"{unit}:{name}", default=page == f"{unit}:{name}")
                             for name, unit in exercises]
        if not exercises:
            self.remove_item(self.pick)
        if not numbers:
            self.remove_item(self.macros)
        if page != "weight":
            self.remove_item(self.log)

    @discord.ui.select(placeholder="One exercise over time")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await show_progress(interaction, select.values[0])

    @discord.ui.button(label="Minutes", emoji="💪")
    async def minutes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_progress(interaction, "minutes")

    @discord.ui.button(label="Food", emoji="🍎")
    async def food(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_progress(interaction, "food")

    @discord.ui.button(label="Macros", emoji="🔢")
    async def macros(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_progress(interaction, "macros")

    @discord.ui.button(label="Weight", emoji="⚖️")
    async def weight(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_progress(interaction, "weight")

    @discord.ui.button(label="Log my weight", emoji="➕", style=discord.ButtonStyle.primary)
    async def log(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(QuickModal(WEIGHT_FORM))


class ProgressButton(ui.GatedButton, template=r"hb:fit:progress"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Progress", emoji="📈", custom_id="hb:fit:progress"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        bot, user_id = interaction.client, interaction.user.id
        await interaction.response.defer(ephemeral=True, thinking=True)
        picture = await bot.render(*_picture(bot.conn, user_id, bot.today(), "minutes"))
        await interaction.followup.send(file=picture, ephemeral=True, **_progress_page(bot, user_id, "minutes"))


# ---- what I share
def share_card(bot, user_id: int) -> dict:
    mine = prefs.get(bot.conn, user_id)
    rows = ["## 👀 What I share",
            "💪 **Plan**: " + ("you both see which day is up, never your exercises or weights." if mine.share_plan else
                               "only you see it. A planned workout is posted as Workout."),
            "🍎 **Food**: " + ("you both see what you had today and your water." if mine.share_food else "only you see it."),
            "🔢 **Calories and macros** (protein, carbs and fat): " + ("on. I look them up for you, and only you ever see them." if mine.numbers else
                                                                      "off, so I don't ask. Any you added before are kept, but hidden."),
            "-# Whoever runs the bot's computer can read its database file, and all of this is in it."]
    return {"content": "\n".join(rows), "view": ShareView(mine)}


class ShareView(ui.GatedView):
    def __init__(self, mine: prefs.Prefs):
        super().__init__()
        self.mine = mine
        self.plan.label = "Keep my plan private" if mine.share_plan else "Share my plan"
        self.food.label = "Keep my food private" if mine.share_food else "Share my food"
        self.numbers.label = f"Turn {'off' if mine.numbers else 'on'} calories and macros"

    async def _set(self, interaction: discord.Interaction, **changes: bool) -> None:
        bot, user_id = interaction.client, interaction.user.id
        prefs.change(bot.conn, user_id, **changes)
        bot.refresh_dashboard()
        await interaction.response.edit_message(**share_card(bot, user_id))

    @discord.ui.button(emoji="💪", row=0)
    async def plan(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._set(interaction, share_plan=not self.mine.share_plan)

    @discord.ui.button(emoji="🍎", row=0)
    async def food(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._set(interaction, share_food=not self.mine.share_food)

    @discord.ui.button(emoji="🔢", row=1)
    async def numbers(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._set(interaction, numbers=not self.mine.numbers)

    @discord.ui.button(label="Delete my food log", emoji="🗑️", row=1)
    async def delete(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Delete everything you've written down about food and water? This can't be undone.", view=ConfirmForget())


class ConfirmForget(ui.GatedView):
    @discord.ui.button(label="Yes, delete it", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        food.forget(interaction.client.conn, interaction.user.id)
        interaction.client.refresh_dashboard()
        await interaction.response.edit_message(content="Your food log is empty again.\n-# The bot's daily backups drop off after 14 days.", view=None)

    @discord.ui.button(label="Keep it")
    async def keep(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(**share_card(interaction.client, interaction.user.id))


class ShareButton(ui.GatedButton, template=r"hb:fit:share"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="What I share", emoji="👀", custom_id="hb:fit:share"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(**share_card(interaction.client, interaction.user.id), ephemeral=True)


# ---- the room
def _person(conn, user_id: int, today: date) -> list[str]:
    """What someone shares about today. Never an exercise, a weight, calories or macros."""
    out, plan = [], plans.shared_today(conn, user_id, today)
    if plan and plan.done:
        out.append(f"✅ {esc(plan.done)} is done for today")
    elif plan and plan.due:
        out.append(f"💪 Today: {esc(plan.day.name)}")
    elif plan:
        out.append(f"😌 Rest day, next: {esc(plan.day.name)} {_on(plan.on, today)}")
    if prefs.get(conn, user_id).share_food:
        had, count = ", ".join(row["what"] for row in food.day(conn, user_id, today)), food.water(conn, user_id, today)
        out += [f"🍎 {ui.clip(esc(had), 400)}"] if had else []
        out += [glasses(count)] if count else []
    return out


class Workouts(ui.Board):
    room = "fitness"

    def draw(self) -> discord.ui.LayoutView:
        conn, today = self.bot.conn, self.bot.today()
        people, shared = [], False
        for member in db.members(conn):
            user_id = member["user_id"]
            rows = _person(conn, user_id, today)
            shared = shared or bool(rows) or plans.get(conn, user_id) is not None
            week = f"{fitness.week_count(conn, user_id, today)} of {fitness.target(conn, user_id, today)} workout days this week"
            people.append("\n".join([f"**{esc(member['name'])}** · {week}", *rows]))
        if not shared:
            people.append("Tap **📝 My plan** to pick a workout plan, or **🍎 Food** to write down what you had.")
        return ui.persistent_layout(Container(
            ui.board_picture("fitness"),
            TextDisplay("## 💪 Workouts and food\nTap **💪 Workout** to see what's next and log it. Only you see the answers here, "
                        f"and a workout you finish is told in {self.bot.where('home')}."),
            Separator(), TextDisplay("\n\n".join(people)), Separator(),
            ActionRow(LogWorkoutButton(), FoodButton(), PlanButton(), ProgressButton(), ShareButton()),
            accent_color=ui.COLOR))


async def setup(bot):
    await bot.add_cog(Workouts(bot))
    bot.add_dynamic_items(FoodButton, PlanButton, ProgressButton, ShareButton)
