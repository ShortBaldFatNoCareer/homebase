"""/note: Wilson carries a few words to your partner. Also the Thanks button and his bedtime tuck-in at 21:00."""
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import ui
from ..bot import say
from ..core import db, evening, notes, thanks, wilson

esc = discord.utils.escape_markdown


def _picture(bot, mood: str) -> discord.File:
    return discord.File(wilson.picture(mood, wilson.wearing(bot.conn, bot.today())), filename="wilson.png")


async def send(interaction: discord.Interaction, text: str, tomorrow: bool) -> None:
    bot = interaction.client
    sender = interaction.user.id
    other = notes.partner(bot.conn, sender)
    if tomorrow:
        notes.hold(bot.conn, sender, text, bot.now())
        await say(interaction, "💌 Wilson will bring it with tomorrow's morning message.")
        return
    embed = ui.embed("💌 Wilson trots over with a note", esc(notes.clean(text)))
    embed.set_footer(text=f"From {db.member_name(bot.conn, sender)}")
    embed.set_thumbnail(url="attachment://wilson.png")
    await interaction.response.defer(ephemeral=True, thinking=True)
    if await bot.post("home", ping=[other], embed=embed, file=_picture(bot, "happy")) is None:
        await say(interaction, ui.clip(f"Wilson couldn't get into {bot.where('home')}, so nothing was sent. Your note: {text}", 2000))
        return
    await say(interaction, f"💌 Wilson delivered your note to {bot.where('home')}.")


class NoteModal(ui.GatedModal, title="A note for Wilson to carry"):
    text = discord.ui.TextInput(label="Your note", style=discord.TextStyle.paragraph, max_length=500)
    when = discord.ui.TextInput(label="When? Leave empty to send now", placeholder="or type: tomorrow",
                                required=False, max_length=20)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # anything we can't read as "now" waits: a surprise sent early can't be taken back
        await send(interaction, self.text.value, self.when.value.strip().lower() not in ("", "now", "right now", "today"))


class NoteButton(ui.GatedButton, template=r"hb:note:write"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Note", emoji="💌", custom_id="hb:note:write"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        notes.partner(interaction.client.conn, interaction.user.id)  # explain before they type
        await interaction.response.send_modal(NoteModal())


class ThanksButton(ui.GatedButton, template=r"hb:thanks:(?P<doer>\d+)"):
    """On a post about something one person did. Pressing it adds a line to that post and leaves its other buttons."""

    def __init__(self, doer: int):
        super().__init__(discord.ui.Button(label="Thanks", emoji="💛", custom_id=f"hb:thanks:{doer}"))
        self.doer = doer

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["doer"]))

    async def press(self, interaction: discord.Interaction) -> None:
        from .household import announce
        bot, user_id, post = interaction.client, interaction.user.id, interaction.message
        if user_id == self.doer:
            await say(interaction, "💛 This one was all you. The button is here so your partner can say thanks.")
            return
        thanks.record(bot.conn, post.id, user_id, bot.now())
        others = [discord.ui.Button.from_component(button) for row in post.components for button in row.children
                  if button.custom_id != self.item.custom_id]
        text = f"{post.content}\n💛 {esc(db.member_name(bot.conn, user_id))} says thanks"
        await interaction.response.edit_message(content=text, view=ui.persistent(*others))
        await announce(bot, user_id)


def thanks_buttons(bot, doer: int) -> list[ThanksButton]:
    """Empty when there is nobody else to say it."""
    return [ThanksButton(doer)] if len(db.members(bot.conn)) == 2 else []


class Notes(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="note", description="Send your partner a note, carried by Wilson")
    @app_commands.describe(text="What should Wilson carry?", when="Now unless you say otherwise")
    @app_commands.choices(when=[app_commands.Choice(name="now", value="now"),
                                app_commands.Choice(name="tomorrow morning", value="tomorrow")])
    async def note(self, interaction: discord.Interaction, text: app_commands.Range[str, 1, 500], when: str = "now"):
        await send(interaction, text, when == "tomorrow")

    async def tuck_in(self, day: date) -> None:
        bot = self.bot
        rows = evening.lines(bot.conn, day)
        if not rows or not db.members(bot.conn):
            return
        embed = ui.embed("🌙 Wilson's tuck-in", "\n".join(
            [*(ui.clip(esc(r), 300) for r in rows), "", wilson.line("night", day.toordinal())]))
        embed.set_thumbnail(url="attachment://wilson.png")
        if await bot.post("home", embed=embed, file=_picture(bot, "sleepy")) is None and bot.home_channel("home"):
            raise RuntimeError("the tuck-in was not posted")  # the job runner retries


async def setup(bot):
    cog = Notes(bot)
    await bot.add_cog(cog)
    bot.add_dynamic_items(NoteButton, ThanksButton)
    bot.add_job("evening", time(21, 0), cog.tuck_in, grace=timedelta(minutes=90))
