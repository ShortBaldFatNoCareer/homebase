"""/project: tasks with buttons and a progress bar."""
import discord
from discord import app_commands
from discord.ext import commands

from .. import charts, ui
from ..bot import say
from ..core import photos, projects
from ..core.errors import UserError
from .meals import share
from .wilson import cheer

esc = discord.utils.escape_markdown


def bar(done: int, total: int) -> str:
    filled = round(10 * done / total) if total else 0
    return f"{'▰' * filled}{'▱' * (10 - filled)} {done}/{total}"


def project_view(conn, project_id: int) -> tuple[discord.Embed, discord.ui.View]:
    project = projects.get(conn, project_id)
    tasks = projects.tasks(conn, project_id)
    rows = [f"{'✅' if t['done_by'] else '⬜'} {esc(t['title'])} ({t['points']} pts)" for t in tasks]
    head = bar(*projects.progress(conn, project_id))
    if project["note"]:
        head += f"\n{esc(project['note'])}"
    if count := len(photos.ids(conn, project_id)):
        head += f"\n📸 {count} {'photo' if count == 1 else 'photos'}"
    embed = ui.embed(f"🔨 {project['name']}", f"{head}\n\n{ui.lines(rows, 2500, 'No tasks yet. Try /project task.')}")
    buttons = [TaskButton(t["id"], t["rev"], t["title"]) for t in tasks if not t["done_by"] and project["status"] == "active"]
    return embed, ui.persistent(*buttons)


async def complete(interaction: discord.Interaction, task_id: int, rev: int) -> dict:
    """Finish a task for whoever asked. The interaction must already be deferred."""
    bot = interaction.client
    done = projects.complete_task(bot.conn, task_id, rev, interaction.user.id, bot.now())
    bot.refresh_dashboard()
    if done["paid"]:
        earned = f" +{done['paid']} points"
        if done["paid"] < done["points"]:
            earned += " (that reaches this week's project cap)"
    else:
        earned = " (this week's project points are maxed out, still counts)"
    await share(interaction, f"✅ {esc(interaction.user.display_name)} finished {esc(done['title'])} "
                             f"for {esc(done['project'])}.{earned}{cheer('project', task_id + rev)}")
    from .household import announce
    await announce(bot, interaction.user.id)
    return done


def new_task(bot, project_id: int, title: str, points: int) -> str:
    projects.add_task(bot.conn, project_id, title, points)
    bot.refresh_dashboard()
    name = projects.get(bot.conn, project_id)["name"]
    return f"🔨 New task for {esc(name)}: {esc(title.strip())} ({points} pts)"


class TaskButton(ui.GatedButton, template=r"hb:proj:task:(?P<id>\d+):(?P<rev>\d+)"):
    def __init__(self, task_id: int, rev: int, label: str = "Done"):
        super().__init__(discord.ui.Button(label=ui.clip(label, 80), emoji="✅", custom_id=f"hb:proj:task:{task_id}:{rev}"))
        self.task_id, self.rev = task_id, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["rev"]), item.label or "Done")

    async def press(self, interaction):
        await interaction.response.defer()
        done = await complete(interaction, self.task_id, self.rev)
        embed, view = project_view(interaction.client.conn, done["project_id"])
        await interaction.edit_original_response(embed=embed, view=view)


class Projects(commands.Cog):
    project = app_commands.Group(name="project", description="House projects")

    def __init__(self, bot):
        self.bot = bot

    async def active_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(p["name"], str(p["id"])) for p in projects.listing(self.bot.conn, "active")], current)

    async def open_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(p["name"], str(p["id"])) for p in projects.listing(self.bot.conn, "active", "done")], current)

    async def task_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(f"{t['project']}: {t['title']}", str(t["id"])) for t in projects.open_tasks(self.bot.conn)], current)

    @project.command(name="new", description="Start a project")
    async def new(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 60],
                  note: app_commands.Range[str, 1, 300] | None = None):
        projects.create(self.bot.conn, name, note or "", self.bot.now())
        self.bot.refresh_dashboard()
        await say(interaction, f"🔨 Started {esc(name.strip())}. Add steps with /project task.", ephemeral=False)

    @project.command(name="task", description="Add a task to a project")
    @app_commands.describe(points="1 to 20, default 10")
    @app_commands.autocomplete(project=active_choices)
    async def task(self, interaction: discord.Interaction, project: str, title: app_commands.Range[str, 1, 80],
                   points: app_commands.Range[int, 1, 20] = 10):
        await share(interaction, new_task(self.bot, ui.picked_id(project), title, points))

    @project.command(name="done", description="Check off a task")
    @app_commands.autocomplete(task=task_choices)
    async def done(self, interaction: discord.Interaction, task: str):
        row = projects.get_task(self.bot.conn, ui.picked_id(task))
        if row["done_by"]:  # say so before the public defer, so only they see it
            raise UserError("That task is already done.")
        await interaction.response.defer()
        await complete(interaction, row["id"], row["rev"])

    @project.command(name="view", description="See a project and tick off tasks")
    @app_commands.autocomplete(project=open_choices)
    async def view(self, interaction: discord.Interaction, project: str):
        embed, view = project_view(self.bot.conn, ui.picked_id(project))
        await say(interaction, ephemeral=False, embed=embed, view=view)

    @project.command(name="list", description="How all the projects are going")
    async def list_(self, interaction: discord.Interaction):
        active = [(p["name"], *projects.progress(self.bot.conn, p["id"])) for p in projects.listing(self.bot.conn, "active")]
        if not active:
            await say(interaction, "No projects on the go. Try /project new.", ephemeral=False)
            return
        await interaction.response.defer()
        text = ui.lines([f"**{esc(name)}** {bar(done, total)}" for name, done, total in active], 1900)
        charted = [row for row in active if row[2]]
        extra = {"file": await self.bot.render(charts.project_progress, charted)} if charted else {}
        await say(interaction, text, ephemeral=False, **extra)

    @project.command(name="finish", description="Wrap up a project")
    @app_commands.describe(archive="Shelve it instead of marking it done")
    @app_commands.autocomplete(project=open_choices)
    async def finish(self, interaction: discord.Interaction, project: str, archive: bool = False):
        name = projects.finish(self.bot.conn, ui.picked_id(project), archive)
        self.bot.refresh_dashboard()
        text = f"📦 Shelved {esc(name)}." if archive else f"🎉 {esc(name)} is finished!"
        await say(interaction, text, ephemeral=False)


async def setup(bot):
    await bot.add_cog(Projects(bot))
    bot.add_dynamic_items(TaskButton)
