"""The calendar room: one living message with the month and what's coming up, and buttons to add, change and remove."""
import asyncio
from datetime import date, timedelta
from io import BytesIO

import discord
from discord.ext import commands
from discord.ui import ActionRow, Container, MediaGallery, Separator, TextDisplay

from .. import charts, ui
from ..core import agenda, db, events
from ..core.errors import UserError
from .events import change_form, removed_text, send_ics
from .quick import FORMS, QuickModal

DAYS_AHEAD = 60
MONTHS_AHEAD = 12
NOTHING = ("Nothing planned yet. Tap **➕ Add event** for a dinner with friends, a trip to the vet or a weekend away, "
           "and you'll both see it here.")
esc = discord.utils.escape_markdown


def _line(day: date, text: str, today: date) -> str:
    word = {0: "Today", 1: "Tomorrow"}.get((day - today).days, f"{day:%a %b} {day.day}")
    return f"**{word}** {esc(text)}"


def calendar_view(conn, today: date) -> discord.ui.LayoutView:
    """The whole room as one message. The line limits keep it short enough to take in, and well inside 4000 characters."""
    soon, later = [], []
    for day, text in agenda.ahead(conn, today, today, today + timedelta(days=DAYS_AHEAD), countdowns=True):
        (soon if day < today + timedelta(days=7) else later).append(_line(day, text, today))
    words = [TextDisplay("**This week**\n" + ui.lines(soon, 2200, "Nothing planned.", most=15))]
    if later:
        words += [Separator(), TextDisplay("**Later**\n" + ui.lines(later, 1600, most=10))]
    google = db.get_setting(conn, "google:note")
    return ui.persistent_layout(Container(
        MediaGallery(discord.MediaGalleryItem("attachment://month.png", description="The month, with what's planned on each day")),
        *(words if soon or later else [TextDisplay(NOTHING)]),
        *([TextDisplay(f"-# {google}")] if google else []),
        Separator(),
        ActionRow(AddEventButton(), ChangeEventButton(), LookAheadButton(), PhoneButton()),
        accent_color=ui.COLOR))


def month_picture(conn, today: date, title: str, first: date, weeks: int) -> tuple:
    """What charts.month needs to draw a page."""
    return title, first, weeks, today, agenda.by_day(conn, first, first + timedelta(days=7 * weeks - 1))


class AddEventButton(ui.GatedButton, template=r"hb:cal:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add event", emoji="➕", style=discord.ButtonStyle.primary, custom_id="hb:cal:add"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(QuickModal(FORMS["event"]))


class ChangeEventButton(ui.GatedButton, template=r"hb:cal:change"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Change or remove", emoji="✏️", custom_id="hb:cal:change"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        found = events.ahead(interaction.client.conn, interaction.client.today())
        if not found:
            raise UserError("There's nothing on the calendar to change yet. Tap ➕ Add event to put something on it.")
        text = "Which one?"
        if len(found) > 25:
            text += "\n-# These are the next 25. For a later one, use `/event change` or `/event remove`."
        await interaction.response.send_message(text, view=EventPick(found[:25]), ephemeral=True)


class EventPick(ui.GatedView):
    def __init__(self, found: list[tuple]):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=ui.clip(row["title"], 100), description=events.when(row, day), value=str(row["id"]))
                             for day, row in found]

    @discord.ui.select(placeholder="Pick an event")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await show_card(interaction, int(select.values[0]))


async def show_card(interaction: discord.Interaction, event_id: int) -> None:
    bot, today = interaction.client, interaction.client.today()
    row = events.live(bot.conn, event_id)
    day = events.next_day(row, today) or date.fromisoformat(row["date"])
    await interaction.response.edit_message(content=_line(day, agenda.event_line(row, day, today), today), view=EventCard(event_id))


class EventCard(ui.GatedView):
    def __init__(self, event_id: int):
        super().__init__()
        self.event_id = event_id

    @discord.ui.button(label="Change", emoji="✏️", style=discord.ButtonStyle.primary)
    async def change(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(change_form(interaction.client, self.event_id))

    @discord.ui.button(label="Remove", emoji="🗑️")
    async def remove(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        row = events.live(interaction.client.conn, self.event_id)
        every = "" if row["rule"] == "once" else " It repeats, so all of them go."
        await interaction.response.edit_message(content=f"Remove **{esc(row['title'])}**?{every}", view=ConfirmRemove(self.event_id))


class ConfirmRemove(ui.GatedView):
    def __init__(self, event_id: int):
        super().__init__()
        self.event_id = event_id

    @discord.ui.button(label="Yes, remove it", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot = interaction.client
        row = events.remove(bot.conn, self.event_id)
        await interaction.response.edit_message(content=f"Done, **{esc(row['title'])}** is off the calendar.", view=None)
        bot.refresh_dashboard()
        await bot.post("home", removed_text(row))
        await bot.get_cog("Events").unmirror(row["id"])

    @discord.ui.button(label="Keep it")
    async def keep(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_card(interaction, self.event_id)


class LookAheadButton(ui.GatedButton, template=r"hb:cal:ahead"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Look ahead", emoji="🔎", custom_id="hb:cal:ahead"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        text, picture, view = await month_page(interaction.client, 1)
        await interaction.followup.send(text, file=picture, view=view, ephemeral=True)


async def month_page(bot, months: int) -> tuple[str, discord.File, discord.ui.View]:
    """One month in full, `months` from this one, with buttons to the ones beside it."""
    conn, today = bot.conn, bot.today()
    month = _month(today, months)
    rows = agenda.ahead(conn, today, max(month, today), _month(today, months + 1) - timedelta(days=1))
    text = ui.lines([_line(day, line, today) for day, line in rows], 1900, f"Nothing planned in {month:%B} yet.", most=20)
    picture = await bot.render(charts.month, *month_picture(conn, today, *agenda.month_page(month)), filename="month.png")
    return text, picture, MonthPages(today, months)


def _month(today: date, months: int) -> date:
    """The first day of the month `months` from now."""
    year, month = divmod(today.year * 12 + today.month - 1 + months, 12)
    return date(year, month + 1, 1)


class MonthPages(ui.GatedView):
    def __init__(self, today: date, months: int):
        super().__init__()
        self.months = months
        self.back.label = f"◀ {_month(today, months - 1):%B}"
        self.forward.label = f"{_month(today, months + 1):%B} ▶"
        self.back.disabled, self.forward.disabled = months <= 0, months >= MONTHS_AHEAD

    @discord.ui.button()
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._turn(interaction, self.months - 1)

    @discord.ui.button()
    async def forward(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._turn(interaction, self.months + 1)

    async def _turn(self, interaction: discord.Interaction, months: int) -> None:
        await interaction.response.defer()
        text, picture, view = await month_page(interaction.client, months)
        await interaction.edit_original_response(content=text, attachments=[picture], view=view)


class PhoneButton(ui.GatedButton, template=r"hb:cal:phone"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add to my phone", emoji="📲", custom_id="hb:cal:phone"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await send_ics(interaction)


class Calendar(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.drawn = None  # what the message shows and its picture, so that the same thing isn't drawn or sent again

    async def cog_load(self) -> None:
        self.bot.refreshers.append(self.refresh)

    async def refresh(self) -> None:
        """Bring the one calendar message up to date."""
        async with self.lock:
            bot, today = self.bot, self.bot.today()
            if bot.home_channel("calendar") is None:
                return
            view = calendar_view(bot.conn, today)
            page = month_picture(bot.conn, today, *agenda.room_page(today))
            shows = (view.to_components(), page)
            same = self.drawn is not None and self.drawn[0] == shows
            png = self.drawn[1] if same else (await bot.render(charts.month, *page)).fp.read()
            await ui.keep_message(bot, "calendar", view, lambda: [discord.File(BytesIO(png), "month.png")], unchanged=same)
            self.drawn = shows, png  # only now, so that what Discord refused is tried again


async def setup(bot):
    await bot.add_cog(Calendar(bot))
    bot.add_dynamic_items(AddEventButton, ChangeEventButton, LookAheadButton, PhoneButton)
