import discord
from discord import app_commands
from discord.ext import commands

from .. import charts, feed, ui
from ..bot import say
from ..core import db, fitness
from ..core.errors import UserError
from .wilson import cheer

PRIVACY = "Only you see this. Whoever runs the bot's computer can read its database file."


def _reply_text(name: str, kind: str, minutes: int, result: dict) -> str:
    text = f"💪 {name}: {discord.utils.escape_markdown(kind)}, {minutes} min."
    if result["points"]:
        text += f" +{result['points']} points" + (" (weekly target reached 🎉)." if result["bonus"] else ".")
    return text + f" {result['days']} of {result['target']} workout days this week."


def logged_text(interaction: discord.Interaction, kind: str, minutes: int, result: dict) -> str:
    """What both people read about a workout."""
    return _reply_text(db.member_name(interaction.client.conn, interaction.user.id), kind, minutes, result)


def praise(bot) -> str:
    return cheer("workout", int(bot.now().timestamp()))


async def _record(interaction: discord.Interaction, kind: str, minutes: int, note: str) -> None:
    bot = interaction.client
    await interaction.response.defer(ephemeral=True, thinking=True)
    result = fitness.log(bot.conn, interaction.user.id, kind, minutes, note, bot.now())
    bot.refresh_dashboard()
    text = logged_text(interaction, kind, minutes, result)
    await say(interaction, text + praise(bot))
    await tell_home(interaction, result, text)


async def _announce(interaction: discord.Interaction) -> None:
    from .household import announce
    await announce(interaction.client, interaction.user.id)


async def tell_home(interaction: discord.Interaction, result: dict, text: str) -> None:
    """After the private answer: a line in the running post."""
    await feed.add(interaction.client, text, key=f"workout:{result['id']}", who=[interaction.user.id], cheer="workout")
    await _announce(interaction)


def whole_minutes(text: str) -> int:
    if not text.isdecimal():
        raise UserError("Minutes should be a whole number, like 30.")
    return int(text)


class LogWorkoutModal(ui.GatedModal, title="Log a workout"):
    kind = discord.ui.TextInput(label="What did you do?", placeholder="Walk, gym, yoga…", max_length=40)
    minutes = discord.ui.TextInput(label="Minutes", placeholder="30", max_length=3)
    note = discord.ui.TextInput(label="Note (optional)", required=False, max_length=200)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _record(interaction, self.kind.value.strip() or "Workout", whole_minutes(self.minutes.value.strip()), self.note.value)


class LogWorkoutButton(ui.GatedButton, template=r"hb:fit:log"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Workout", emoji="💪", custom_id="hb:fit:log"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        from .workouts import open_workout
        await open_workout(interaction)


class DeleteWeights(ui.GatedView):
    @discord.ui.button(label="Delete all my weight entries", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        count = fitness.delete_weights(interaction.client.conn, interaction.user.id)
        self.stop()
        await interaction.response.edit_message(content=f"Deleted {count} weight entries.", view=None)


class Fitness(commands.Cog):
    group = app_commands.Group(name="fit", description="Workouts and weight")

    def __init__(self, bot):
        self.bot = bot

    @group.command(name="log", description="Log a workout")
    @app_commands.choices(kind=[app_commands.Choice(name=k, value=k) for k in fitness.KINDS])
    async def log(self, interaction: discord.Interaction, kind: str, minutes: app_commands.Range[int, 1, 600],
                  note: app_commands.Range[str, 1, 200] | None = None):
        await _record(interaction, kind, minutes, note or "")

    @group.command(name="week", description="This week's workouts")
    async def week(self, interaction: discord.Interaction):
        conn, today = self.bot.conn, self.bot.today()
        rows = []
        for member in db.members(conn):
            user_id = member["user_id"]
            minutes = fitness.weekly_minutes(conn, user_id, today, weeks=1)
            rows.append(f"**{discord.utils.escape_markdown(member['name'])}**: {fitness.week_count(conn, user_id, today)} of "
                        f"{fitness.target(conn, user_id, today)} days, {sum(minutes.values())} min")
        await interaction.response.send_message(embed=ui.embed("💪 This week", ui.lines(rows)), ephemeral=ui.on_board(interaction))

    @group.command(name="history", description="Workout minutes over the last 8 weeks")
    async def history(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=ui.on_board(interaction))
        conn, today = self.bot.conn, self.bot.today()
        series = {m["name"]: fitness.weekly_minutes(conn, m["user_id"], today) for m in db.members(conn)}
        await interaction.followup.send(file=await self.bot.render(charts.workout_minutes, series))

    @group.command(name="target", description="Workout days you aim for each week (starts Monday)")
    async def target(self, interaction: discord.Interaction, days: app_commands.Range[int, 1, 5]):
        start = fitness.set_target(self.bot.conn, interaction.user.id, days, self.bot.today())
        name = db.member_name(self.bot.conn, interaction.user.id)
        text = f"🎯 {name}'s weekly target will be {days} workout days from {start:%A %b} {start.day}."
        await interaction.response.send_message(text, ephemeral=True)
        await self.bot.post("home", text)

    @group.command(name="undo_log", description="Remove the last workout you logged")
    async def undo_log(self, interaction: discord.Interaction):
        result = fitness.undo_last(self.bot.conn, interaction.user.id, self.bot.now())
        self.bot.refresh_dashboard()
        text = f"Removed {discord.utils.escape_markdown(result['kind'])}, {result['minutes']} min."
        if result["points"]:
            text += f" {result['points']} points."
        await feed.undone(interaction, f"workout:{result['id']}", text)

    @group.command(name="weight", description="Privately log your weight, or see recent entries")
    async def weight(self, interaction: discord.Interaction, pounds: app_commands.Range[float, 50, 1000] | None = None):
        conn, user_id = self.bot.conn, interaction.user.id
        rows = []
        if pounds is not None:
            rows.append(f"Saved {fitness.log_weight(conn, user_id, pounds, self.bot.today()):.1f} lb for today.")
        rows += [f"{day:%b} {day.day}: {value:.1f} lb" for day, value in reversed(fitness.weight_history(conn, user_id, 7))]
        await interaction.response.send_message(ui.lines([*(rows or ["No entries yet."]), PRIVACY], limit=2000), ephemeral=True)

    @group.command(name="weight_chart", description="Your weight over time (only you see it)")
    async def weight_chart(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        history = fitness.weight_history(self.bot.conn, interaction.user.id)
        if not history:
            raise UserError("No weight entries yet. Add one with /fit weight.")
        file = await self.bot.render(charts.weight_trend, history)
        await interaction.followup.send(file=file, ephemeral=True)

    @group.command(name="delete_weight", description="Delete all your weight entries")
    async def delete_weight(self, interaction: discord.Interaction):
        await interaction.response.send_message("Delete every weight entry you've logged? This can't be undone.",
                                                view=DeleteWeights(), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Fitness(bot))
    bot.add_dynamic_items(LogWorkoutButton)
