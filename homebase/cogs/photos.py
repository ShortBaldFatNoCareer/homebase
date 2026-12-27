"""The photos room and /photo: keep pictures there and flip back through them."""
import asyncio
import logging
from datetime import date

import discord
from discord import app_commands
from discord.ui import ActionRow, Container, TextDisplay

from .. import ui
from ..bot import say
from ..core import db, photos, projects
from ..core.errors import UserError

esc = discord.utils.escape_markdown
log = logging.getLogger("homebase")


async def fresh_url(bot, row) -> str | None:
    """Discord attachment links expire, so ask for the message again. None if it was deleted."""
    try:
        channel = bot.get_channel(row["channel_id"]) or await bot.fetch_channel(row["channel_id"])
        message = await channel.fetch_message(row["message_id"])
    except discord.NotFound:
        return None
    except discord.HTTPException:
        raise UserError("I can't reach that photo right now. Try again in a bit.") from None
    return message.attachments[0].url if message.attachments else None


async def wilson_url(bot) -> str | None:
    """A random real photo of Wilson for the digest, or None. Never raises or hangs."""
    try:
        row = photos.pick_random(bot.conn, wilson=True)
        if row is None:
            return None
        url = await asyncio.wait_for(fresh_url(bot, row), 10)
        if url is None:
            photos.mark_missing(bot.conn, row["id"])
        return url
    except Exception:
        log.warning("could not fetch a Wilson photo", exc_info=True)
        return None


def photo_embed(conn, row, url: str, footer: str = "") -> discord.Embed:
    embed = ui.embed("📸 Photo", esc(row["caption"]) if row["caption"] else None)
    day = date.fromisoformat(row["local_date"])
    embed.set_image(url=url)
    embed.set_footer(text=f"{day:%b} {day.day}, {day.year} · {db.member_name(conn, row['added_by'])}{footer}")
    return embed


class Browser(ui.GatedView):
    def __init__(self, bot, ids: list[int]):
        super().__init__()
        self.bot, self.ids, self.index = bot, ids, 0

    async def current(self, step: int = 1) -> discord.Embed | None:
        """The photo at the index, skipping (in the direction of travel) any that were deleted."""
        while self.ids:
            self.index %= len(self.ids)
            row = photos.get(self.bot.conn, self.ids[self.index])
            if url := await fresh_url(self.bot, row):
                return photo_embed(self.bot.conn, row, url, f" · {self.index + 1}/{len(self.ids)}")
            photos.mark_missing(self.bot.conn, row["id"])
            del self.ids[self.index]
            if step < 0:
                self.index -= 1
        return None

    async def turn(self, interaction: discord.Interaction, step: int) -> None:
        await interaction.response.defer()
        self.index += step
        embed = await self.current(step)
        if embed is None:
            await interaction.edit_original_response(content=f"Those photos are gone from {self.bot.where('photos')}.", embed=None, view=None)
        else:
            await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="Prev")
    async def prev(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.turn(interaction, -1)

    @discord.ui.button(label="Next")
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.turn(interaction, 1)


class PhotoModal(ui.GatedModal, title="Add a photo"):
    picture = discord.ui.Label(text="Picture", component=discord.ui.FileUpload())
    caption = discord.ui.Label(text="Caption", component=discord.ui.TextInput(required=False, max_length=300))
    wilson = discord.ui.Label(text="Is Wilson in it?", description="Then he can turn up in the morning post.", component=discord.ui.Checkbox())

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Photos").save(
            interaction, self.picture.component.values[0], self.caption.component.value, wilson=self.wilson.component.value)


class AddPhotoButton(ui.GatedButton, template=r"hb:photo:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add a photo", emoji="📷", style=discord.ButtonStyle.primary, custom_id="hb:photo:add"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PhotoModal())


class LookBackButton(ui.GatedButton, template=r"hb:photo:random"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Show an old one", emoji="🖼️", custom_id="hb:photo:random"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Photos").show_random(interaction, private=True)


class Photos(ui.Board):
    room = "photos"
    photo = app_commands.Group(name="photo", description="Our pictures")

    def draw(self) -> discord.ui.LayoutView:
        return ui.persistent_layout(Container(
            ui.board_picture("photos"),
            TextDisplay("## 📸 Our pictures\nTap **📷 Add a photo** and Wilson keeps it, so it can come back as a memory. "
                        "You can also just drop one in here, but he won't remember those."),
            ActionRow(AddPhotoButton(), LookBackButton()),
            accent_color=ui.COLOR))

    async def project_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(p["name"], str(p["id"])) for p in projects.listing(self.bot.conn, "active", "done")], current)

    @photo.command(name="add", description="Save a picture")
    @app_commands.describe(wilson="Is Wilson in it?")
    @app_commands.autocomplete(project=project_choices)
    async def add(self, interaction: discord.Interaction, picture: discord.Attachment,
                  caption: app_commands.Range[str, 1, 300] | None = None, project: str | None = None, wilson: bool = False):
        await self.save(interaction, picture, caption, project, wilson)

    async def save(self, interaction: discord.Interaction, picture: discord.Attachment, caption: str | None,
                   project: str | None = None, wilson: bool = False) -> None:
        photos.check(picture.content_type, picture.size)
        project_id = ui.picked_id(project) if project else None
        if project_id is not None:
            photos.check_project(self.bot.conn, project_id)
        await interaction.response.defer(ephemeral=True)
        try:
            file = await picture.to_file()
        except discord.HTTPException:
            raise UserError("I couldn't download that picture. Try sending it again.") from None
        by = f"-# 📸 from {esc(interaction.user.display_name)}"
        message = await self.bot.post("photos", f"{esc(caption)}\n{by}" if caption else by, file=file,
                                      view=ui.persistent(AddPhotoButton()))  # the newest message always has the way to add more
        if message is None:
            raise UserError(f"I couldn't post to {self.bot.where('photos')}. Check that /setup has run and I can send files there.")
        try:
            photos.add(self.bot.conn, message.channel.id, message.id, caption or "", project_id,
                       interaction.user.id, self.bot.now(), wilson)
        except Exception:
            await message.delete()
            raise
        self.bot.refresh_dashboard()
        await say(interaction, f"📸 Saved: {message.jump_url}")

    @photo.command(name="random", description="Show a random memory")
    async def random_(self, interaction: discord.Interaction):
        await self.show_random(interaction)

    @photo.command(name="wilson", description="Show a random photo of Wilson")
    async def wilson_(self, interaction: discord.Interaction):
        await self.show_random(interaction, "No photos of Wilson yet. Add one and tick that he's in it.",
                               wilson=True)

    async def show_random(self, interaction: discord.Interaction, empty: str = "No photos yet. Tap 📷 Add a photo in the photos room.",
                          wilson: bool = False, private: bool = False) -> None:
        await interaction.response.defer(ephemeral=private, thinking=True)
        while row := photos.pick_random(self.bot.conn, wilson):
            if url := await fresh_url(self.bot, row):
                await say(interaction, ephemeral=private, embed=photo_embed(self.bot.conn, row, url))
                return
            photos.mark_missing(self.bot.conn, row["id"])
        await say(interaction, empty, ephemeral=private)

    @photo.command(name="browse", description="Flip through photos")
    @app_commands.autocomplete(project=project_choices)
    async def browse(self, interaction: discord.Interaction, project: str | None = None):
        ids = photos.ids(self.bot.conn, ui.picked_id(project) if project else None)
        await interaction.response.defer(ephemeral=True)
        view = Browser(self.bot, ids)
        embed = await view.current()
        if embed is None:
            await say(interaction, "No photos there yet.")
        else:
            await say(interaction, embed=embed, view=view)


async def setup(bot):
    await bot.add_cog(Photos(bot))
    bot.add_dynamic_items(AddPhotoButton, LookBackButton)
