"""/wilson: log his care, see how he is, treat him, pet him, dress him up and leaf through his dreams."""
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands
from discord.utils import escape_markdown

from .. import scrapbook, ui
from ..bot import HomebaseBot, say
from ..core import care, db, dreams, points, wilson
from .notes import thanks_buttons

DID = {"fed": "fed", "walk": "walked", "groom": "groomed"}
LOGGED = {"fed": "Meal", "walk": "Walk", "groom": "Grooming"}


def _seed(bot: HomebaseBot) -> int:
    return int(bot.now().timestamp())


def wilson_file(bot: HomebaseBot, *, banner: bool = False) -> discord.File:
    key = wilson.mood(bot.conn, bot.today())["key"]
    return discord.File(wilson.picture(key, wilson.wearing(bot.conn, bot.today()), banner=banner), filename="wilson.png")


def cheer(kind: str, seed: int) -> str:
    """A small Wilson line to put under a celebration."""
    return f"\n-# 🐶 {wilson.line(kind, seed)}"


def wilson_embed(bot: HomebaseBot) -> tuple[discord.Embed, discord.File]:
    today = bot.today()
    mood = wilson.mood(bot.conn, today)
    outfit = wilson.wearing(bot.conn, bot.today())
    rows = [wilson.line(mood["key"], today.toordinal() + mood["score"]), "", *wilson.summary(bot.conn, today)]
    if mood["next_at"] is not None:
        filled = max(0, mood["score"]) * 10 // mood["next_at"]
        rows.append("▰" * filled + "▱" * (10 - filled))
    if outfit:
        rows.append(f"Wearing: {wilson.OUTFITS[outfit][0]}")
    embed = ui.embed("🐶 Wilson", "\n".join(rows))
    embed.set_image(url="attachment://wilson.png")
    return embed, wilson_file(bot)


def dream_page(conn, dream) -> tuple[discord.Embed, discord.File]:
    """Last night's dream, for the morning post."""
    place = dreams.PLACES[dream["place"]]
    emoji, find = place.finds[dream["find"]]
    embed = ui.embed("🌙 Wilson's dream", f"{place.line}\nHe woke up with a small find: {emoji} **{find}**")
    embed.set_footer(text=f"{sum(map(len, dreams.found(conn).values()))} of {dreams.TOTAL} finds")
    embed.set_image(url="attachment://dream.png")
    return embed, discord.File(dreams.picture(dream["place"]), filename="dream.png")


async def scrapbook_page(bot: HomebaseBot) -> tuple[discord.Embed, discord.File, "ScrapbookView"]:
    found = dreams.found(bot.conn)
    if found:
        text = f"{sum(map(len, found.values()))} of {dreams.TOTAL} finds so far. Pick a place to look closer."
    else:
        text = ("Every page is waiting for its first dream. After a good day at home, Wilson dreams of somewhere lovely "
                "and wakes up with a small find to keep in here.")
    embed = ui.embed("📖 Wilson's scrapbook", "\n".join([text, dreams.line(bot.conn, bot.today()) or ""]))
    embed.set_image(url="attachment://scrapbook.png")
    cards = [(dreams.picture(code), len(found.get(code, ()))) for code in dreams.PLACES]
    return embed, await bot.render(scrapbook.page, cards, filename="scrapbook.png"), ScrapbookView(found)


async def show_scrapbook(interaction: discord.Interaction) -> None:
    """Redraw the message that was clicked as the scrapbook."""
    await interaction.response.defer()
    embed, file, view = await scrapbook_page(interaction.client)
    await interaction.edit_original_response(content=None, embed=embed, attachments=[file], view=view)


async def show_panel(interaction: discord.Interaction, note: str | None = None, picture: str | None = None) -> None:
    """Redraw the message that was clicked as Wilson's panel, with another picture of him for a moment if asked."""
    if not interaction.response.is_done():
        await interaction.response.defer()
    embed, file = wilson_embed(interaction.client)
    if picture:
        file = ui.art(picture)
        embed.set_image(url=f"attachment://{file.filename}")
    await interaction.edit_original_response(content=note, embed=embed, attachments=[file], view=Panel())


async def log_care(interaction: discord.Interaction, kind: str, *, together: bool = False,
                   again: bool = False, panel: bool = False) -> None:
    from .household import announce  # household imports this module through the Add menu
    bot: HomebaseBot = interaction.client
    user_id = interaction.user.id
    try:
        care_id, amount = care.log(bot.conn, kind, user_id, bot.now(), together=together, again=again)
    except care.RecentlyFed as ask:
        view = AnotherMeal(together, panel)
        if panel:
            await interaction.response.edit_message(content=str(ask), embeds=[], attachments=[], view=view)
        else:
            await say(interaction, str(ask), view=view)
        return
    emoji = care.KINDS[kind][0]
    people = [m["user_id"] for m in db.members(bot.conn)] if together else [user_id]
    each = " each" if len(people) > 1 else ""
    earned = f" +{amount} pts{each}" if amount else ""
    note = f"{emoji} {LOGGED[kind]} logged." + (earned or " No extra points this time.")
    if panel:
        await show_panel(interaction, note)
    elif again:
        await interaction.response.edit_message(content=note, view=None)
    else:
        await say(interaction, note)
    bot.refresh_dashboard()
    if amount:  # an unpaid extra shows on the dashboard; /undo still takes it back
        who = " and ".join(escape_markdown(db.member_name(bot.conn, p)) for p in people)
        await bot.post("home", f"{emoji} {who} {DID[kind]} Wilson.{earned}{cheer(kind, _seed(bot))}",
                       view=ui.persistent(*([] if together else thanks_buttons(bot, user_id)), UndoCareButton(care_id)))
    for person in people:
        await announce(bot, person)


async def treat(interaction: discord.Interaction, *, panel: bool = False) -> None:
    bot: HomebaseBot = interaction.client
    user_id = interaction.user.id
    wilson.give_treat(bot.conn, user_id, bot.now())
    bot.refresh_dashboard()
    note = f"🦴 Treat delivered. You have {points.balance(bot.conn, user_id)} points left."
    if panel:
        await show_panel(interaction, note)
    else:
        await say(interaction, f"{note}\n{wilson.summary(bot.conn, bot.today())[0]}")
    name = escape_markdown(db.member_name(bot.conn, user_id))
    await bot.post("home", f"🦴 {name} gave Wilson a treat. {wilson.line('treat', _seed(bot))}", file=ui.art("zoomies"))


async def pet(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    await say(interaction, f"🐾 {wilson.line('pet', _seed(interaction.client))}", file=ui.art("pet"))


class WilsonButton(ui.GatedButton, template=r"hb:wilson:panel"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Wilson", emoji="🐶", style=discord.ButtonStyle.primary,
                                           custom_id="hb:wilson:panel"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed, file = wilson_embed(interaction.client)
        await interaction.followup.send(embed=embed, file=file, view=Panel(), ephemeral=True)


class FedButton(ui.GatedButton, template=r"hb:wilson:fed"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Fed", emoji="🍽️", style=discord.ButtonStyle.success,
                                           custom_id="hb:wilson:fed"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await log_care(interaction, "fed")


class UndoCareButton(ui.GatedButton, template=r"hb:wilson:undo:(?P<id>\d+)"):
    def __init__(self, care_id: int):
        super().__init__(discord.ui.Button(label="Undo", emoji="↩️", custom_id=f"hb:wilson:undo:{care_id}"))
        self.care_id = care_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def press(self, interaction: discord.Interaction) -> None:
        bot: HomebaseBot = interaction.client
        what = care.undo(bot.conn, self.care_id, bot.now())
        name = escape_markdown(db.member_name(bot.conn, interaction.user.id))
        await interaction.response.edit_message(content=f"↩️ {name} undid {what}.", view=None)
        bot.refresh_dashboard()


class AnotherMeal(ui.GatedView):
    def __init__(self, together: bool, panel: bool):
        super().__init__()
        self.together, self.panel = together, panel

    @discord.ui.button(label="Yes, log it", style=discord.ButtonStyle.success)
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await log_care(interaction, "fed", together=self.together, again=True, panel=self.panel)

    @discord.ui.button(label="Never mind", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        if self.panel:
            await show_panel(interaction)
        else:
            await interaction.response.edit_message(content="No problem, nothing logged.", view=None)


class Panel(ui.GatedView):
    """Wilson's private panel. Every tap redraws it."""

    @discord.ui.button(label="Fed", emoji="🍽️", style=discord.ButtonStyle.success)
    async def fed(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await log_care(interaction, "fed", panel=True)

    @discord.ui.button(label="Walked", emoji="🦮", style=discord.ButtonStyle.success)
    async def walked(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await log_care(interaction, "walk", panel=True)

    @discord.ui.button(label="We both walked", emoji="👫", style=discord.ButtonStyle.success)
    async def both(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await log_care(interaction, "walk", together=True, panel=True)

    @discord.ui.button(label="Groomed", emoji="🛁", style=discord.ButtonStyle.success)
    async def groomed(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await log_care(interaction, "groom", panel=True)

    @discord.ui.button(label=f"Treat ({wilson.TREAT_COST} pts)", emoji="🦴", row=1)
    async def give(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await treat(interaction, panel=True)

    @discord.ui.button(label="Pet", emoji="🐾", row=1)
    async def stroke(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_panel(interaction, f"🐾 {wilson.line('pet', _seed(interaction.client))}", "pet")

    @discord.ui.button(label="Outfits", emoji="🛍️", row=1)
    async def outfits(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot: HomebaseBot = interaction.client
        have = points.balance(bot.conn, interaction.user.id)
        await interaction.response.edit_message(content=f"🛍️ Wilson's wardrobe. You have {have} points.",
                                                embeds=[], attachments=[], view=ShopView(bot.conn, bot.today(), panel=True))

    @discord.ui.button(label="Scrapbook", emoji="📖", row=1)
    async def scrapbook(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await show_scrapbook(interaction)


class ScrapbookView(ui.GatedView):
    """Under the scrapbook and under each postcard in it. Back goes up a page, and the top is Wilson's panel."""

    def __init__(self, found: dict[str, set[int]], place: str | None = None):
        super().__init__()
        self.place = place
        self.pick.options = [discord.SelectOption(label=dreams.PLACES[code].name, value=code, default=code == place,
                                                  description=f"{len(finds)} of {len(dreams.PLACES[code].finds)} finds")
                             for code, finds in found.items()]
        if not found:
            self.remove_item(self.pick)

    @discord.ui.select(placeholder="Look at a postcard")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        code, found = select.values[0], dreams.found(interaction.client.conn)
        place = dreams.PLACES[code]
        finds = [f"{emoji} {name}" if i in found[code] else "▫️ Still to find" for i, (emoji, name) in enumerate(place.finds)]
        embed = ui.embed(f"📖 {place.name}", "\n".join([place.line, "", *finds]))
        embed.set_image(url="attachment://dream.png")
        self.stop()
        await interaction.response.defer()
        await interaction.edit_original_response(embed=embed, view=ScrapbookView(found, code),
                                                 attachments=[discord.File(dreams.picture(code), filename="dream.png")])

    @discord.ui.button(label="Back")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await (show_scrapbook if self.place else show_panel)(interaction)


class TreatButton(ui.GatedButton, template=r"hb:wilson:treat"):
    def __init__(self):
        super().__init__(discord.ui.Button(label=f"Treat ({wilson.TREAT_COST} pts)", emoji="🦴",
                                           style=discord.ButtonStyle.primary, custom_id="hb:wilson:treat"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await treat(interaction)


class PetButton(ui.GatedButton, template=r"hb:wilson:pet"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Pet", emoji="🐾", custom_id="hb:wilson:pet"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await pet(interaction)


class ShopView(ui.GatedView):
    def __init__(self, conn, today: date, panel: bool = False):
        super().__init__()
        self.panel = panel
        if not panel:
            self.remove_item(self.back)
        have, seasons = wilson.owned(conn), wilson.follows_seasons(conn)
        on = None if seasons else wilson.wearing(conn, today)
        now = wilson.BANDANAS[wilson.bandana_for(today)]
        options = [discord.SelectOption(label="Change with the seasons", value=wilson.SEASONS, emoji="📅",
                                        description=f"{'On now' if seasons else 'Today'}: {now}"),
                   discord.SelectOption(label="Nothing", value="none", description="Just the fluff")]
        for code, (name, cost) in wilson.OUTFITS.items():
            if code == on:
                note = "Wearing now"
            elif code in have:
                note = "Yours, tap to wear"
            else:
                note = f"{cost} points"
            options.append(discord.SelectOption(label=name, value=code, description=note))
        self.pick.options = options

    @discord.ui.select(placeholder="Pick an outfit")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        bot: HomebaseBot = interaction.client
        code = select.values[0]
        if code in ("none", wilson.SEASONS) or code in wilson.owned(bot.conn):
            wilson.wear(bot.conn, None if code == "none" else code)
            bot.refresh_dashboard()
            on = wilson.wearing(bot.conn, bot.today())
            text = f"🐶 Wilson is wearing the {wilson.OUTFITS[on][0]}." if on else "🐶 Wilson is back to just his fluff."
            if code == wilson.SEASONS:
                text += " He'll change it for each season and holiday."
            self.stop()
            if self.panel:
                await show_panel(interaction, text)
            else:
                await interaction.response.edit_message(content=text, view=None)
            return
        name, cost = wilson.OUTFITS[code]
        have = points.balance(bot.conn, interaction.user.id)
        if have >= cost:
            text = f"Get the **{name.lower()}** for {cost} points? You'll have {have - cost} left."
        else:
            text = f"The {name.lower()} costs {cost}. You have {have}, so {cost - have} to go."
        self.stop()
        await interaction.response.defer()
        preview = discord.File(wilson.picture(wilson.mood(bot.conn, bot.today())["key"], code), filename="preview.png")
        await interaction.edit_original_response(content=text, attachments=[preview],
                                                 view=ConfirmView(code, self.panel, have >= cost))

    @discord.ui.button(label="Back")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await show_panel(interaction)


class ConfirmView(ui.GatedView):
    def __init__(self, code: str, panel: bool, affordable: bool):
        super().__init__()
        self.code, self.panel = code, panel
        if not affordable:
            self.remove_item(self.buy)
            self.back.label = "Back"

    @discord.ui.button(label="Buy", style=discord.ButtonStyle.success)
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot: HomebaseBot = interaction.client
        user_id = interaction.user.id
        name = wilson.buy_outfit(bot.conn, self.code, user_id, bot.now()).lower()
        wilson.wear(bot.conn, self.code)
        self.stop()
        bot.refresh_dashboard()
        note = f"🛍️ Wilson is now wearing the {name}. You have {points.balance(bot.conn, user_id)} points left."
        if self.panel:
            await show_panel(interaction, note)
        else:
            await interaction.response.edit_message(content=note, view=None)
        embed, file = wilson_embed(bot)
        who = escape_markdown(db.member_name(bot.conn, user_id))
        await bot.post("home", f"🛍️ {who} got Wilson the {name}. {wilson.line('reward', _seed(bot))}",
                       embed=embed, file=file)

    @discord.ui.button(label="Never mind", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        if self.panel:
            await show_panel(interaction)
        else:
            await interaction.response.edit_message(content="No problem, nothing spent.", attachments=[], view=None)


class Wilson(commands.Cog):
    group = app_commands.Group(name="wilson", description="The household's favourite dog")

    def __init__(self, bot: HomebaseBot):
        self.bot = bot

    async def nudge(self, day: date) -> None:
        if care.dinner_unlogged(self.bot.conn, day):
            await self.bot.post("home", "🍽️ Wilson's dinner isn't logged yet", view=ui.persistent(FedButton()))

    @group.command(description="Log that Wilson has been fed")
    async def fed(self, interaction: discord.Interaction) -> None:
        await log_care(interaction, "fed")

    @group.command(description="Log a walk with Wilson")
    async def walked(self, interaction: discord.Interaction) -> None:
        await log_care(interaction, "walk")

    @group.command(description="Log that Wilson has been groomed")
    async def groomed(self, interaction: discord.Interaction) -> None:
        await log_care(interaction, "groom")

    @group.command(description="See how Wilson is doing")
    async def see(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        embed, file = wilson_embed(self.bot)
        await interaction.followup.send(embed=embed, file=file, view=ui.persistent(WilsonButton(), TreatButton(), PetButton()))

    @group.command(description="Give Wilson a treat")
    async def treat(self, interaction: discord.Interaction) -> None:
        await treat(interaction)

    @group.command(description="Pet Wilson")
    async def pet(self, interaction: discord.Interaction) -> None:
        await pet(interaction)

    @group.command(description="Dress Wilson up")
    async def shop(self, interaction: discord.Interaction) -> None:
        have = points.balance(self.bot.conn, interaction.user.id)
        await interaction.response.send_message(
            f"🛍️ Wilson's wardrobe. You have {have} points.", view=ShopView(self.bot.conn, self.bot.today()), ephemeral=True)

    @group.command(description="Look through Wilson's dreams")
    async def scrapbook(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed, file, view = await scrapbook_page(self.bot)
        await interaction.followup.send(embed=embed, file=file, view=view, ephemeral=True)


async def setup(bot: HomebaseBot) -> None:
    cog = Wilson(bot)
    await bot.add_cog(cog)
    bot.add_dynamic_items(TreatButton, PetButton, WilsonButton, FedButton, UndoCareButton)
    bot.add_job("wilson_dinner", time(19, 30), cog.nudge, grace=timedelta(hours=2))
