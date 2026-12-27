"""/wilson: see how he is, treat him, pet him and dress him up."""
import discord
from discord import app_commands
from discord.ext import commands
from discord.utils import escape_markdown

from .. import ui
from ..bot import HomebaseBot, say
from ..core import db, points, wilson


def _seed(bot: HomebaseBot) -> int:
    return int(bot.now().timestamp())


def wilson_file(bot: HomebaseBot) -> discord.File:
    key = wilson.mood(bot.conn, bot.today())["key"]
    return discord.File(wilson.picture(key, wilson.wearing(bot.conn)), filename="wilson.png")


def cheer(kind: str, seed: int) -> str:
    """A small Wilson line to put under a celebration."""
    return f"\n-# 🐶 {wilson.line(kind, seed)}"


def wilson_embed(bot: HomebaseBot) -> tuple[discord.Embed, discord.File]:
    today = bot.today()
    mood = wilson.mood(bot.conn, today)
    outfit = wilson.wearing(bot.conn)
    rows = [wilson.line(mood["key"], today.toordinal() + mood["score"]), "", wilson.summary(bot.conn, today)[0]]
    if mood["next_at"] is not None:
        filled = max(0, mood["score"]) * 10 // mood["next_at"]
        rows.append("▰" * filled + "▱" * (10 - filled))
    if outfit:
        rows.append(f"Wearing: {wilson.OUTFITS[outfit][0]}")
    embed = ui.embed("🐶 Wilson", "\n".join(rows))
    embed.set_image(url="attachment://wilson.png")
    return embed, wilson_file(bot)


async def treat(interaction: discord.Interaction) -> None:
    bot: HomebaseBot = interaction.client
    user_id = interaction.user.id
    wilson.give_treat(bot.conn, user_id, bot.now())
    bot.refresh_dashboard()
    await say(interaction, f"🦴 Treat delivered. You have {points.balance(bot.conn, user_id)} points left.\n"
                           f"{wilson.summary(bot.conn, bot.today())[0]}")
    name = escape_markdown(db.member_name(bot.conn, user_id))
    await bot.post("home", f"🦴 {name} gave Wilson a treat. {wilson.line('treat', _seed(bot))}")


async def pet(interaction: discord.Interaction) -> None:
    await say(interaction, f"🐾 {wilson.line('pet', _seed(interaction.client))}")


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
    def __init__(self, conn):
        super().__init__()
        have, on = wilson.owned(conn), wilson.wearing(conn)
        options = [discord.SelectOption(label="Nothing", value="none", description="Just the fluff")]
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
        if code == "none" or code in wilson.owned(bot.conn):
            wilson.wear(bot.conn, None if code == "none" else code)
            bot.refresh_dashboard()
            text = "🐶 Wilson is back to just his fluff." if code == "none" else \
                f"🐶 Wilson is wearing the {wilson.OUTFITS[code][0].lower()}."
            self.stop()
            await interaction.response.edit_message(content=text, view=None)
            return
        name, cost = wilson.OUTFITS[code]
        have = points.balance(bot.conn, interaction.user.id)
        if have < cost:
            await interaction.response.send_message(
                f"The {name.lower()} costs {cost}. You have {have}, so {cost - have} to go.", ephemeral=True)
            return
        self.stop()
        await interaction.response.edit_message(
            content=f"Get the **{name.lower()}** for {cost} points? You'll have {have - cost} left.", view=ConfirmView(code))


class ConfirmView(ui.GatedView):
    def __init__(self, code: str):
        super().__init__()
        self.code = code

    @discord.ui.button(label="Buy", style=discord.ButtonStyle.success)
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot: HomebaseBot = interaction.client
        user_id = interaction.user.id
        name = wilson.buy_outfit(bot.conn, self.code, user_id, bot.now()).lower()
        wilson.wear(bot.conn, self.code)
        self.stop()
        bot.refresh_dashboard()
        await interaction.response.edit_message(
            content=f"🛍️ Wilson is now wearing the {name}. You have {points.balance(bot.conn, user_id)} points left.",
            view=None)
        embed, file = wilson_embed(bot)
        who = escape_markdown(db.member_name(bot.conn, user_id))
        await bot.post("home", f"🛍️ {who} got Wilson the {name}. {wilson.line('reward', _seed(bot))}",
                       embed=embed, file=file)

    @discord.ui.button(label="Never mind", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="No problem, nothing spent.", view=None)


class Wilson(commands.Cog):
    group = app_commands.Group(name="wilson", description="The household's favourite Maltese")

    def __init__(self, bot: HomebaseBot):
        self.bot = bot

    @group.command(description="See how Wilson is doing")
    async def see(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        embed, file = wilson_embed(self.bot)
        await interaction.followup.send(embed=embed, file=file, view=ui.persistent(TreatButton(), PetButton()))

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
            f"🛍️ Wilson's wardrobe. You have {have} points.", view=ShopView(self.bot.conn), ephemeral=True)


async def setup(bot: HomebaseBot) -> None:
    await bot.add_cog(Wilson(bot))
    bot.add_dynamic_items(TreatButton, PetButton)
