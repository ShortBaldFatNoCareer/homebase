"""The rewards room: one living message with everyone's points and a button to get each reward."""
import discord
from discord.ui import ActionRow, Container, MediaGallery, Section, Separator, TextDisplay
from discord.utils import escape_markdown as esc

from .. import cards, ui
from ..core import db, points, store
from .quick import Editable, Field, Form, QuickModal, pick_to_change, typed_over, whole_number
from .store import OpenStoreButton, changed, goal_card, offer, open_goal, show_waiting

MOST = 8  # three components each, so that the message stays inside Discord's 40


class GetButton(ui.GatedButton, template=r"hb:rewards:get:(?P<id>\d+)"):
    def __init__(self, reward_id: int, cost: int | str = "", ready: bool = True):
        super().__init__(discord.ui.Button(label=f"Get for {cost}", emoji="🎁", custom_id=f"hb:rewards:get:{reward_id}",
                                           style=discord.ButtonStyle.success if ready else discord.ButtonStyle.secondary))
        self.reward_id = reward_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def press(self, interaction: discord.Interaction) -> None:
        text, view = offer(interaction, self.reward_id)
        await interaction.response.send_message(text, ephemeral=True, **({"view": view} if view else {}))


async def save_reward(interaction: discord.Interaction, name: str, cost: str, note: str) -> None:
    price = whole_number(cost, 0)
    store.add_reward(interaction.client.conn, name, price, note)
    await changed(interaction, f"🎁 Added **{esc(name)}** for {price} points.")


NEW_REWARD = Form("Add a reward", (
    Field("What is it?", "Breakfast in bed", True, 80), Field("How many points?", "250", True, 6),
    Field("Anything to add?", "Pancakes count", max_length=200)), save_reward)


class AddRewardButton(ui.GatedButton, template=r"hb:rewards:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add a reward", emoji="➕", custom_id="hb:rewards:add"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(QuickModal(NEW_REWARD))


def change_form(bot, reward_id: int) -> QuickModal:
    """The reward form, filled in. Only the boxes someone typed in change, so two people can't undo each other's edits."""
    row = store.reward(bot.conn, reward_id)
    filled = (row["name"], str(row["cost"]), row["note"])

    async def save(interaction: discord.Interaction, *typed: str) -> None:
        name, cost, note = typed_over(typed, filled)
        new = store.edit_reward(bot.conn, reward_id, name, None if cost is None else whole_number(cost, 0), note)
        await changed(interaction, f"✏️ **{esc(new['name'])}** now costs {new['cost']} points.")

    return QuickModal(Form("Change a reward", NEW_REWARD.fields, save), filled)


REWARDS = Editable("reward", lambda bot: [(r["id"], r["name"], f"{r['cost']} points") for r in store.rewards(bot.conn)],
                   change_form, lambda bot, reward_id: store.remove_reward(bot.conn, reward_id))


class ChangeRewardButton(ui.GatedButton, template=r"hb:rewards:change"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Change or remove", emoji="✏️", custom_id="hb:rewards:change"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await pick_to_change(interaction, REWARDS)


class WaitingButton(ui.GatedButton, template=r"hb:rewards:waiting"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Waiting", emoji="⏳", style=discord.ButtonStyle.primary, custom_id="hb:rewards:waiting"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await show_waiting(interaction)


class GoalButton(ui.GatedButton, template=r"hb:rewards:goal"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Shared goal", emoji="🎯", custom_id="hb:rewards:goal"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await open_goal(interaction)


class Rewards(ui.Board):
    room = "rewards"

    def draw(self) -> discord.ui.LayoutView:
        conn = self.bot.conn
        have = {m["name"]: points.balance(conn, m["user_id"]) for m in db.members(conn)}
        items, goal, waiting = store.rewards(conn), store.active_goal(conn), store.pending(conn)
        head = [*([f"💰 {' · '.join(f'**{esc(name)}** has {n} pts' for name, n in have.items())}"] if have else []),
                "-# Tap **Get** next to what you'd like. It asks before it takes any points."]
        rows = []
        for item in items[:MOST]:
            text = [f"**{ui.clip(esc(item['name']), 90)}**", *([f"-# {ui.clip(esc(item['note']), 90)}"] if item["note"] else [])]
            if ready := [name for name, n in have.items() if n >= item["cost"]]:
                text.append(f"-# ✨ {esc(' and '.join(ready))} can get this now")
            rows.append(Section(TextDisplay("\n".join(text)), accessory=GetButton(item["id"], item["cost"], bool(ready))))
        foot = []
        if not items:
            foot.append("Nothing here yet. Tap **➕ Add a reward** for something you'd both enjoy.")
        elif len(items) > MOST:
            foot.append(f"And {len(items) - MOST} more under **🎁 All rewards**.")
        if waiting:
            foot.append(ui.lines([f"⏳ {esc(r['name'])} for {esc(db.member_name(conn, r['buyer']))} is waiting to happen" for r in waiting], 600, most=4))
            foot.append("-# Did it happen? Tap **⏳ Waiting**.")
        if goal:
            foot.append(f"🎯 Saving together for **{esc(goal['name'])}**: {goal['total']} of {goal['target']} pts")
        return ui.persistent_layout(Container(
            ui.board_picture("rewards"), TextDisplay("\n".join(head)), Separator(), *rows,
            *([Separator()] if rows and foot else []), *([TextDisplay("\n".join(foot))] if foot else []),
            *([MediaGallery(discord.MediaGalleryItem("attachment://goal.png", description=cards.goal_alt(*goal_card(goal))))] if goal else []),
            ActionRow(*([WaitingButton()] if waiting else []), AddRewardButton(), *([ChangeRewardButton()] if items else []),
                      *([OpenStoreButton()] if len(items) > MOST else []), GoalButton()),
            accent_color=ui.COLOR))

    async def drawings(self) -> dict[str, bytes]:
        goal = store.active_goal(self.bot.conn)
        return {"goal.png": (await self.bot.render(cards.goal, *goal_card(goal))).fp.read()} if goal else {}


async def setup(bot):
    await bot.add_cog(Rewards(bot))
    bot.add_dynamic_items(GetButton, AddRewardButton, ChangeRewardButton, WaitingButton, GoalButton)
