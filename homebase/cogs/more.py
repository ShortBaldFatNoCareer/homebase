"""The ☰ More menu under the dashboard: a button for every everyday command that has no other one."""
import discord
from discord.utils import escape_markdown

from .. import feed, ui
from ..bot import say
from ..core import chores, db, projects, recur, undo
from ..core.errors import UserError
from .chores import DoneButton, change_chore, day_text, tell
from .household import open_away, show_me
from .meals import surprise
from .notes import NoteButton
from .projects import project_view
from .quick import FORMS, Editable, Form, QuickModal, chore_owner, pick_to_change, show_help, typed_over, whole_number
from .store import open_goal


async def show_chores(interaction: discord.Interaction, *, private: bool = False) -> None:
    """Every chore on the list, with a button for each one that can be done now."""
    bot, today = interaction.client, interaction.client.today()
    await interaction.response.defer(ephemeral=private, thinking=True)
    chores.reconcile(bot.conn, today)
    rows = []
    for item in chores.listing(bot.conn, today):
        who = f" · {db.member_name(bot.conn, item['assignee'])}" if item["assignee"] else ""
        when = "waiting" if item["overdue"] else day_text(item["due"], today)
        rows.append(f"**{escape_markdown(item['name'])}** · {when} · {item['points']} pts{escape_markdown(who)}")
    buttons = [DoneButton(i["id"], i["rev"], i["name"]) for i in chores.due(bot.conn, today)][:24]
    buttons += [ChangeChoreButton()] if rows else []
    extra = {"view": ui.persistent(*buttons)} if buttons else {}
    await interaction.followup.send(embed=ui.embed("🧹 Chores", ui.lines(rows, 4096, "No chores yet. Add one with ➕ Add > Chore.")),
                                    ephemeral=private, **extra)


def chore_form(bot, chore_id: int) -> QuickModal:
    """The chore form, filled in. Only the boxes someone typed in change, so two people can't undo each other's edits."""
    row = chores.active(bot.conn, chore_id)
    who = {"anyone": "", "rotate": "take turns"}.get(row["assign"])
    filled = (row["name"], recur.describe(row["rule"]), str(row["points"]), db.member_name(bot.conn, row["assignee"]) if who is None else who)

    async def save(interaction: discord.Interaction, *typed: str) -> None:
        name, often, points, person = typed_over(typed, filled)
        value = whole_number(points, 10) if points is not None else None
        owner = chore_owner(bot, person, interaction.user.id) if person is not None else None
        text = change_chore(bot, interaction.user.id, chore_id, name, value, "every week" if often == "" else often, owner)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await tell(interaction, text)

    return QuickModal(Form("Change a chore", FORMS["chore"].fields, save), filled)


CHORES = Editable(
    "chore", lambda bot: [(r["id"], r["name"], f"{r['points']} pts, {recur.describe(r['rule'])}") for r in chores.every(bot.conn)],
    chore_form, lambda bot, chore_id: chores.remove(bot.conn, chore_id))


class ChangeChoreButton(ui.GatedButton, template=r"hb:chore:change"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Change a chore", emoji="✏️", custom_id="hb:chore:change"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await pick_to_change(interaction, CHORES)


async def open_project(interaction: discord.Interaction) -> None:
    """The one project on the go, or a choice between them."""
    rows = projects.listing(interaction.client.conn, "active")
    if not rows:
        raise UserError("No projects yet. Start one with ➕ Add > Project task.")
    if len(rows) > 1:
        await interaction.response.send_message("Which project?", view=OpenProject(rows[:25]), ephemeral=True)
        return
    embed, view = project_view(interaction.client.conn, rows[0]["id"])
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


class OpenProject(ui.GatedView):
    def __init__(self, rows):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=ui.clip(r["name"], 100), value=str(r["id"])) for r in rows]

    @discord.ui.select(placeholder="Pick a project")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        embed, view = project_view(interaction.client.conn, int(select.values[0]))
        await interaction.response.edit_message(content=None, embed=embed, view=view)


async def ask_undo(interaction: discord.Interaction) -> None:
    """Name what would be taken back before doing it, and offer the rest of the last two days."""
    bot, now = interaction.client, interaction.client.now()
    row, others = undo.last(bot.conn, interaction.user.id, now), undo.recent(bot.conn, interaction.user.id, now)
    if row:
        mine = undo.key(bot.conn, row["ref"])
        others = [item for item in others if undo.key(bot.conn, item["ref"]) != mine]
    elif not others:
        raise UserError(f"Nothing from the last 48 hours to undo. A bill has its own Undo, on its post in {bot.where('home')}.")
    text = f"Your latest: **{escape_markdown(row['note'])}**. Take it back?" if row else "What should be taken back?"
    await say(interaction, text, view=ConfirmUndo(bot, row, others))


class ConfirmUndo(ui.GatedView):
    def __init__(self, bot, row, others: list[dict]):
        super().__init__()
        self.ref = row["ref"] if row else None
        self.other.placeholder = "Or something else" if row else "Pick one"
        self.other.options = [discord.SelectOption(label=ui.clip(item["note"] or "That one", 100), value=item["ref"],
                                                   description=" and ".join(db.member_name(bot.conn, i) for i in item["user_ids"])[:100])
                              for item in others[:25]]
        if not row:
            self.remove_item(self.confirm)
        if not others:
            self.remove_item(self.other)

    @discord.ui.button(label="Yes, undo it", emoji="↩️", style=discord.ButtonStyle.primary)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._take_back(interaction, self.ref)

    @discord.ui.select()
    async def other(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await self._take_back(interaction, select.values[0])

    async def _take_back(self, interaction: discord.Interaction, ref: str) -> None:
        conn, user_id = interaction.client.conn, interaction.user.id
        key = undo.key(conn, ref)
        text = undo.take_back(conn, ref, user_id, interaction.client.now())
        await feed.undone(interaction, key, escape_markdown(f"{db.member_name(conn, user_id)}: {text}"))


class MoreMenu(ui.GatedView):
    """Private, and two rows of five. Anything the other person should see goes to #home."""

    @discord.ui.button(label="Note", emoji="💌")
    async def note(self, interaction, button):
        await NoteButton().press(interaction)

    @discord.ui.button(label="My points", emoji="👤")
    async def me(self, interaction, button):
        await show_me(interaction)

    @discord.ui.button(label="This week", emoji="📊")
    async def week(self, interaction, button):
        await interaction.client.get_cog("Dashboard").show_recap(interaction, private=True)

    @discord.ui.button(label="All chores", emoji="🧹")
    async def chores(self, interaction, button):
        await show_chores(interaction, private=True)

    @discord.ui.button(label="Old photo", emoji="🖼️")
    async def memory(self, interaction, button):
        await interaction.client.get_cog("Photos").show_random(interaction, private=True)

    @discord.ui.button(label="Wilson picks dinner", emoji="🐶")
    async def dinner(self, interaction, button):
        await surprise(interaction, private=True)

    @discord.ui.button(label="Shared goal", emoji="🎯")
    async def goal(self, interaction, button):
        await open_goal(interaction)

    @discord.ui.button(label="Away", emoji="🧳")
    async def away(self, interaction, button):
        await open_away(interaction)

    @discord.ui.button(label="Projects", emoji="🔨")
    async def projects(self, interaction, button):
        await open_project(interaction)

    @discord.ui.button(label="Help", emoji="❓")
    async def help(self, interaction, button):
        await show_help(interaction)


class UndoLastButton(ui.GatedButton, template=r"hb:more:undo"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Undo", emoji="↩️", custom_id="hb:more:undo"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await ask_undo(interaction)


class MoreButton(ui.GatedButton, template=r"hb:more:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="☰ More", custom_id="hb:more:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message("What would you like to do?", view=MoreMenu(), ephemeral=True)
