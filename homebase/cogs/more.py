"""The ☰ More menu under the dashboard: a button for every everyday command that has no other one."""
import discord
from discord.utils import escape_markdown

from .. import ui
from ..bot import say
from ..core import chores, db, undo
from ..core.errors import UserError
from .chores import DoneButton, day_text
from .household import open_away, show_me
from .meals import surprise
from .notes import NoteButton
from .quick import show_help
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
    buttons = [DoneButton(i["id"], i["rev"], i["name"]) for i in chores.due(bot.conn, today)]
    extra = {"view": ui.persistent(*buttons)} if buttons else {}
    await interaction.followup.send(embed=ui.embed("🧹 Chores", ui.lines(rows, 4096, "No chores yet. Add one with ➕ Add > Chore.")),
                                    ephemeral=private, **extra)


async def ask_undo(interaction: discord.Interaction) -> None:
    """Name what would be taken back before doing it."""
    row = undo.last(interaction.client.conn, interaction.user.id, interaction.client.now())
    if row is None:
        raise UserError("Nothing of yours from the last 48 hours to undo.")
    await say(interaction, f"Your latest: **{escape_markdown(row['note'])}**. Take it back?", view=ConfirmUndo(row["ref"]))


class ConfirmUndo(ui.GatedView):
    def __init__(self, ref: str):
        super().__init__()
        self.ref = ref

    @discord.ui.button(label="Yes, undo it", emoji="↩️", style=discord.ButtonStyle.primary)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot, user_id = interaction.client, interaction.user.id
        row = undo.last(bot.conn, user_id, bot.now())
        if row is None or row["ref"] != self.ref:  # a second tap, or they did something else since
            raise UserError("That isn't your latest any more. Tap Undo my last again to see what is.")
        text = undo.undo_last(bot.conn, user_id, bot.now())
        bot.refresh_dashboard()
        await ui.tell_both(interaction, escape_markdown(f"{db.member_name(bot.conn, user_id)}: {text}"))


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

    @discord.ui.button(label="Memory", emoji="🖼️")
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

    @discord.ui.button(label="Undo my last", emoji="↩️")
    async def undo(self, interaction, button):
        await ask_undo(interaction)

    @discord.ui.button(label="Help", emoji="❓")
    async def help(self, interaction, button):
        await show_help(interaction)


class MoreButton(ui.GatedButton, template=r"hb:more:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="☰ More", custom_id="hb:more:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message("What would you like to do?", view=MoreMenu(), ephemeral=True)
