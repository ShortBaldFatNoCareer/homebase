"""/store: spend points on rewards from each other, and save together for a shared goal."""
import discord
from discord import app_commands
from discord.ext import commands
from discord.utils import escape_markdown

from .. import ui
from ..bot import HomebaseBot, say
from ..core import db, points, store
from ..core.errors import UserError
from .household import announce
from .quick import Field, Form, QuickModal, whole_number

ACTIONS = {  # key: (core function, button label, style, past tense)
    "ok": (store.fulfil, "✅ It happened", discord.ButtonStyle.success, "made this happen:"),
    "no": (store.decline, "Decline", discord.ButtonStyle.secondary, "declined"),
    "cancel": (store.cancel, "Changed my mind", discord.ButtonStyle.secondary, "cancelled"),
}


class RedemptionButton(ui.GatedButton, template=r"hb:store:(?P<action>ok|no|cancel):(?P<rid>\d+)"):
    def __init__(self, action: str, rid: int, label: str | None = None):
        _, default, style, _ = ACTIONS[action]
        super().__init__(discord.ui.Button(label=ui.clip(label or default, 80), style=style, custom_id=f"hb:store:{action}:{rid}"))
        self.action, self.rid = action, rid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["rid"]), item.label)

    async def press(self, interaction: discord.Interaction) -> None:
        bot: HomebaseBot = interaction.client
        act, _, _, done = ACTIONS[self.action]
        row = act(bot.conn, self.rid, interaction.user.id, bot.now())
        actor = escape_markdown(db.member_name(bot.conn, interaction.user.id))
        text = f"🎁 {actor} {done} **{escape_markdown(row['name'])}**."
        if self.action != "ok":
            text += f" {row['cost']} points are back with {escape_markdown(db.member_name(bot.conn, row['buyer']))}."
        await interaction.response.edit_message(content=text, embed=None, view=None)
        bot.refresh_dashboard()
        # an edit doesn't notify anyone, so tell the buyer when their partner answers
        if row["buyer"] != interaction.user.id:
            await bot.post("home", text, ping=[row["buyer"]])
        if self.action == "ok":
            await announce(bot, row["buyer"])


class OpenStoreButton(ui.GatedButton, template=r"hb:store:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="All rewards", emoji="🎁", custom_id="hb:store:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await browse(interaction)


async def browse(interaction: discord.Interaction) -> None:
    bot: HomebaseBot = interaction.client
    items = store.rewards(bot.conn)
    if not items:
        await say(interaction, f"No rewards yet. Tap **➕ Add a reward** in {bot.where('rewards')}.")
        return
    rows = [f"**{escape_markdown(r['name'])}**: {r['cost']} pts" + (f" ({escape_markdown(r['note'])})" if r["note"] else "")
            for r in items]
    goal = store.active_goal(bot.conn)
    if goal:
        rows.append(f"\n🎯 {escape_markdown(goal['name'])}: {goal['total']}/{goal['target']}")
    embed = ui.embed("🎁 Rewards", ui.lines(rows, 4096))
    embed.set_footer(text=f"You have {points.balance(bot.conn, interaction.user.id)} points")
    await say(interaction, embed=embed, view=BrowseView(items))


class BrowseView(ui.GatedView):
    def __init__(self, items):
        super().__init__()
        self.pick.options = [discord.SelectOption(label=ui.clip(r["name"], 100), value=str(r["id"]),
                                                  description=f"{r['cost']} points") for r in items[:25]]

    @discord.ui.select(placeholder="Pick a reward")
    async def pick(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        text, view = offer(interaction, int(select.values[0]))
        if view:
            await interaction.response.edit_message(content=text, embed=None, view=view)
        else:
            await interaction.response.send_message(text, ephemeral=True)


def offer(interaction: discord.Interaction, reward_id: int) -> tuple[str, "ConfirmView | None"]:
    """Ask before taking the points, or say how many are still missing."""
    conn = interaction.client.conn
    item, have = store.reward(conn, reward_id), points.balance(conn, interaction.user.id)
    name = escape_markdown(item["name"])
    if have < item["cost"]:
        return f"**{name}** costs {item['cost']}. You have {have}, so {item['cost'] - have} to go.", None
    return f"Get **{name}** for {item['cost']} points? You'll have {have - item['cost']} left.", ConfirmView(item["id"], item["cost"])


class ConfirmView(ui.GatedView):
    def __init__(self, reward_id: int, cost: int):
        super().__init__()
        self.reward_id, self.cost = reward_id, cost

    @discord.ui.button(label="Buy", style=discord.ButtonStyle.success)
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        bot: HomebaseBot = interaction.client
        user_id = interaction.user.id
        row = store.buy(bot.conn, self.reward_id, user_id, bot.now(), self.cost)
        self.stop()
        name = escape_markdown(row["name"])
        await interaction.response.edit_message(
            content=f"🎁 **{name}** is yours. Your partner taps ✅ It happened once it has. "
                    f"You have {points.balance(bot.conn, user_id)} points left.", view=None)
        bot.refresh_dashboard()
        partners = [m["user_id"] for m in db.members(bot.conn) if m["user_id"] != user_id]
        buttons = ui.persistent(*(RedemptionButton(action, row["id"]) for action in ACTIONS))
        posted = await bot.post(
            "home", f"🎁 {escape_markdown(db.member_name(bot.conn, user_id))} got **{name}** ({row['cost']} points).\n"
            "Once you've done it for them, tap ✅ It happened.",
            ping=partners, view=buttons)
        if posted is None:
            await interaction.followup.send(f"I couldn't post it to {bot.where('home')}. It's under **⏳ Waiting** in {bot.where('rewards')}.", ephemeral=True)

    @discord.ui.button(label="Never mind", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="No problem, nothing spent.", view=None)


async def show_waiting(interaction: discord.Interaction) -> None:
    """What was bought and hasn't happened yet, with the buttons this person may press."""
    conn, me = interaction.client.conn, interaction.user.id
    rows, solo = store.pending(conn), len(db.members(conn)) == 1
    if not rows:
        await interaction.response.send_message("Nothing is waiting.", ephemeral=True)
        return
    text, buttons = [], []
    for row in rows:
        text.append(f"**{escape_markdown(row['name'])}** for {escape_markdown(db.member_name(conn, row['buyer']))} ({row['cost']})")
        if row["buyer"] != me or solo:
            buttons.append(RedemptionButton("ok", row["id"], f"✅ {row['name']}"))
            buttons.append(RedemptionButton("no", row["id"], f"Decline: {row['name']}"))
        if row["buyer"] == me:
            buttons.append(RedemptionButton("cancel", row["id"], f"Cancel: {row['name']}"))
    await interaction.response.send_message(
        embed=ui.embed("🎁 Waiting", ui.lines(text, 4096)), view=ui.persistent(*buttons), ephemeral=True)


async def changed(interaction: discord.Interaction, text: str) -> None:
    """Reply, and tell #home, since it changes what points are worth."""
    bot: HomebaseBot = interaction.client
    bot.refresh_dashboard()
    await interaction.response.send_message(text, ephemeral=True)
    await bot.post("home", f"{escape_markdown(db.member_name(bot.conn, interaction.user.id))}: {text}")


async def start_goal(interaction: discord.Interaction, name: str, target: int) -> None:
    goal = store.create_goal(interaction.client.conn, name, target, interaction.client.now())
    await changed(interaction, f"🎯 New shared goal: **{escape_markdown(goal['name'])}**, {target} points.")


async def add_to_goal(interaction: discord.Interaction, amount: int, goal_id: int | None = None) -> None:
    bot: HomebaseBot = interaction.client
    goal = store.contribute(bot.conn, interaction.user.id, amount, bot.now(), goal_id)
    who = escape_markdown(db.member_name(bot.conn, interaction.user.id))
    text = f"🎯 {who} added {goal['added']} to **{escape_markdown(goal['name'])}**: {goal['total']}/{goal['target']}."
    reached = goal["status"] == "reached"
    bot.refresh_dashboard()
    await ui.tell_both(interaction, text + (" You made it! 🎉" if reached else ""), picture="goal" if reached else None)
    if reached:
        for user_id in store.contributors(bot.conn, goal["id"]):
            await announce(bot, user_id)


GOAL_ART = {"trip": "trip travel holiday vacation weekend flight beach camping", "datenight": "date anniversary restaurant dinner",
            "gaming": "game console playstation xbox nintendo", "movie": "movie cinema concert show", "bath": "spa massage sauna",
            "coffee": "coffee espresso", "takeout": "takeout sushi pizza"}


def goal_card(goal: dict) -> tuple:
    """The shared goal as cards.goal draws it, with a picture at the end of the trail that fits its name."""
    words = set(goal["name"].casefold().split())
    return goal["name"], goal["total"], goal["target"], next((art for art, fits in GOAL_ART.items() if words & set(fits.split())), None)


async def open_goal(interaction: discord.Interaction) -> None:
    """A form to add points to the shared goal, or to start one."""
    conn = interaction.client.conn
    goal = store.active_goal(conn)
    if goal:
        have = points.balance(conn, interaction.user.id)
        form = Form(f"Save for {goal['name']}", (
            Field(f"How many points? You have {have}", f"{goal['total']} of {goal['target']} so far", True, 6),),
            lambda sent, amount: add_to_goal(sent, whole_number(amount, 0), goal["id"]))
    else:
        form = Form("Start a shared goal", (
            Field("What are you saving for?", "Weekend trip", True, 80), Field("How many points?", "2000", True, 6)),
            lambda sent, name, target: start_goal(sent, name, whole_number(target, 0)))
    await interaction.response.send_modal(QuickModal(form))


class Store(commands.Cog):
    group = app_commands.Group(name="store", description="Rewards and your shared goal")

    def __init__(self, bot: HomebaseBot):
        self.bot = bot

    @group.command(description="See the rewards and get one")
    async def browse(self, interaction: discord.Interaction) -> None:
        await browse(interaction)

    @group.command(description="Add a reward")
    async def add(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 80],
                  cost: app_commands.Range[int, 1, 100000], note: app_commands.Range[str, 1, 200] | None = None) -> None:
        store.add_reward(self.bot.conn, name, cost, note or "")
        await changed(interaction, f"🎁 Added **{escape_markdown(name.strip())}** for {cost} points.")

    @group.command(description="Change a reward")
    async def edit(self, interaction: discord.Interaction, reward: str, name: app_commands.Range[str, 1, 80] | None = None,
                   cost: app_commands.Range[int, 1, 100000] | None = None,
                   note: app_commands.Range[str, 1, 200] | None = None) -> None:
        if name is None and cost is None and note is None:
            raise UserError("Tell me what to change: name, cost or note.")
        row = store.edit_reward(self.bot.conn, ui.picked_id(reward), name, cost, note)
        await changed(interaction, f"✏️ **{escape_markdown(row['name'])}** now costs {row['cost']} points.")

    @group.command(description="Remove a reward")
    async def remove(self, interaction: discord.Interaction, reward: str) -> None:
        name = store.remove_reward(self.bot.conn, ui.picked_id(reward))
        await changed(interaction, f"🗑️ Removed **{escape_markdown(name)}**.")

    @edit.autocomplete("reward")
    @remove.autocomplete("reward")
    async def reward_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(f"{r['name']} ({r['cost']})", str(r["id"])) for r in store.rewards(self.bot.conn)], current)

    @group.command(description="Rewards waiting to happen")
    async def pending(self, interaction: discord.Interaction) -> None:
        await show_waiting(interaction)

    @group.command(description="Start saving for something together")
    async def goal_create(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 80],
                          target: app_commands.Range[int, 1, 1000000]) -> None:
        await start_goal(interaction, name, target)

    @group.command(description="Put points into the shared goal")
    async def goal_add(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 1000000]) -> None:
        await add_to_goal(interaction, amount)

    @group.command(description="Drop the shared goal and refund everyone")
    async def goal_cancel(self, interaction: discord.Interaction) -> None:
        goal = store.cancel_goal(self.bot.conn, self.bot.now())
        self.bot.refresh_dashboard()
        await interaction.response.send_message(
            f"🎯 Cancelled **{escape_markdown(goal['name'])}**. All {goal['total']} points went back.")


async def setup(bot: HomebaseBot) -> None:
    await bot.add_cog(Store(bot))
    bot.add_dynamic_items(RedemptionButton, OpenStoreButton)
