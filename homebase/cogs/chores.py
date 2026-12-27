"""/chore commands, /undo and the chore buttons."""
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands
from discord.utils import escape_markdown

from .. import ui
from ..core import chores, db, recur, undo
from ..core.errors import UserError
from .notes import ThanksButton
from .wilson import cheer

SCHEDULES = [("Every day", "daily"), ("Just once", "once"), ("Every 3 days", "every:3"), ("Every 2 weeks", "every:14"),
             ("Saturdays", "weekly:sat"), ("Sundays", "weekly:sun"), ("Mondays and Thursdays", "weekly:mon,thu"),
             ("Monthly on the 1st", "monthly:1")]


def day_text(day: date, today: date) -> str:
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return f"{day:%a %b} {day.day}"


def done_text(bot, result: dict) -> str:
    name = f"**{escape_markdown(result['name'])}**"
    paid = result["paid"]
    who = " & ".join(db.member_name(bot.conn, i) for i in paid)
    if result["split"]:
        text = f"🤝 {who} did {name} together · " + ", ".join(f"{db.member_name(bot.conn, i)} +{n}" for i, n in paid.items())
    else:
        text = f"✅ {who} did {name} · +{sum(paid.values())} pts"
    if 0 in paid.values():
        text += f" (daily {chores.DAILY_CAP}-point limit reached, still counted)"
    if result["next_due"]:
        turn = f", {db.member_name(bot.conn, result['next_assignee'])}'s turn" if result["next_assignee"] else ""
        text += f"\nNext: {day_text(result['next_due'], bot.today())}{turn}"
    return text + cheer("chore", int(bot.now().timestamp()))


async def celebrate(bot, user_ids) -> None:
    from .household import announce
    for user_id in user_ids:
        await announce(bot, user_id)


async def tell(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None) -> None:
    """After an ephemeral defer: post to #home, or answer here if that isn't possible yet."""
    extra = {"view": view} if view else {}
    if await interaction.client.post("home", text, **extra):
        await interaction.followup.send(f"Done, it's in {interaction.client.where('home')}.", ephemeral=True)
    else:
        await interaction.followup.send(text, ephemeral=True, **extra)


async def finish(interaction: discord.Interaction, instance_id: int, rev: int, split: bool = False) -> None:
    bot = interaction.client
    await interaction.response.defer(ephemeral=True, thinking=True)
    result = chores.complete(bot.conn, instance_id, rev, interaction.user.id, bot.now(), split)
    buttons = [UndoButton(instance_id, rev)]
    if not split and len(db.members(bot.conn)) == 2:
        buttons = [ThanksButton(interaction.user.id), *buttons, TogetherButton(instance_id, rev)]
    await tell(interaction, done_text(bot, result), ui.persistent(*buttons))
    await celebrate(bot, result["paid"])
    bot.refresh_dashboard()


class DoneButton(ui.GatedButton, template=r"hb:chore:done:(?P<id>\d+):(?P<rev>\d+)"):
    def __init__(self, instance_id: int, rev: int, label: str = "Done"):
        super().__init__(discord.ui.Button(label=ui.clip(label, 80), emoji="✅", style=discord.ButtonStyle.success,
                                           custom_id=f"hb:chore:done:{instance_id}:{rev}"))
        self.instance_id, self.rev = instance_id, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["rev"]), item.label or "Done")

    async def press(self, interaction):
        await finish(interaction, self.instance_id, self.rev)


class UndoButton(ui.GatedButton, template=r"hb:chore:undo:(?P<id>\d+):(?P<rev>\d+)"):
    def __init__(self, instance_id: int, rev: int):
        super().__init__(discord.ui.Button(label="Undo", emoji="↩️", custom_id=f"hb:chore:undo:{instance_id}:{rev}"))
        self.instance_id, self.rev = instance_id, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["rev"]))

    async def press(self, interaction):
        bot = interaction.client
        name = chores.undo(bot.conn, self.instance_id, bot.now(), self.rev)
        who = db.member_name(bot.conn, interaction.user.id)
        await interaction.response.edit_message(content=f"↩️ {who} undid **{escape_markdown(name)}**.", view=None)
        bot.refresh_dashboard()


class TogetherButton(ui.GatedButton, template=r"hb:chore:together:(?P<id>\d+):(?P<rev>\d+)"):
    def __init__(self, instance_id: int, rev: int):
        super().__init__(discord.ui.Button(label="We did it together", emoji="🤝",
                                           custom_id=f"hb:chore:together:{instance_id}:{rev}"))
        self.instance_id, self.rev = instance_id, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["rev"]))

    async def press(self, interaction):
        bot = interaction.client
        result = chores.together(bot.conn, self.instance_id, self.rev, bot.now())
        view = ui.persistent(UndoButton(self.instance_id, result["rev"]))
        await interaction.response.edit_message(content=done_text(bot, result), view=view)
        await celebrate(bot, result["paid"])
        bot.refresh_dashboard()


class PickButton(ui.GatedButton, template=r"hb:chore:pick(?::(?P<last>\d+))?"):
    """Pick for me. Under a pick it is Another, which remembers the chore just shown and redraws that reply."""

    def __init__(self, last: int | None = None):
        super().__init__(discord.ui.Button(label="Another" if last else "Pick for me", emoji="🎲",
                                           custom_id=f"hb:chore:pick:{last}" if last else "hb:chore:pick"))
        self.last = last

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["last"]) if match["last"] else None)

    async def press(self, interaction):
        bot, user_id = interaction.client, interaction.user.id
        item = chores.pick(bot.conn, user_id, bot.today(), int(bot.now().timestamp()), self.last)
        text, buttons = "🐶 There's nothing left to pick today. Wilson suggests the sofa.", []
        if item:
            text = f"🎲 Wilson picked **{escape_markdown(item['name'])}** · {item['points']} pts"
            if item["assignee"] not in (None, user_id):
                who = escape_markdown(db.member_name(bot.conn, item["assignee"]))
                text = f"There's nothing left for you today. If you fancy surprising {who}:\n{text}"
            buttons = [DoneButton(item["id"], item["rev"], "Did it"), *([] if item["only"] else [PickButton(item["id"])])]
        if self.last:
            await interaction.response.edit_message(content=text, view=ui.persistent(*buttons))
        else:
            await interaction.response.send_message(text, view=ui.persistent(*buttons), ephemeral=True)


async def open_choices(interaction: discord.Interaction, current: str):
    bot, today = interaction.client, interaction.client.today()
    pairs = [(f"{i['name']} ({day_text(i['due'], today)})", str(i["id"])) for i in chores.listing(bot.conn, today)]
    return ui.choices(pairs, current)


async def chore_choices(interaction: discord.Interaction, current: str):
    rows = interaction.client.conn.execute("SELECT id, name FROM chores WHERE active=1 ORDER BY name")
    return ui.choices([(r["name"], str(r["id"])) for r in rows], current)


async def schedule_choices(interaction: discord.Interaction, current: str):
    found = ui.choices(SCHEDULES, current)
    typed = [app_commands.Choice(name=ui.clip(current, 100), value=ui.clip(current, 100))] if current and not found else []
    return found or typed


async def who_choices(interaction: discord.Interaction, current: str):
    pairs = [("Anyone", "anyone"), ("Take turns", "rotate")]
    pairs += [(m["name"], str(m["user_id"])) for m in db.members(interaction.client.conn)]
    return ui.choices(pairs, current)


def add_chore(bot, name: str, schedule: str, points: int, who: str | None = None, first: date | None = None) -> str:
    today = bot.today()
    chore_id = chores.add(bot.conn, name, points, schedule, today, first_due=first, **owner(who))
    item = next(i for i in chores.listing(bot.conn, today) if i["chore_id"] == chore_id)
    bot.refresh_dashboard()
    return (f"🧹 New chore: **{escape_markdown(item['name'])}** · {points} pts · "
            f"{recur.describe(item['rule'])} · first {day_text(item['due'], today)}")


def owner(who: str | None) -> dict:
    """The `who` option as core arguments."""
    if who is None:
        return {}
    if who in ("anyone", "rotate"):
        return {"assign": who}
    return {"assign": "person", "assignee": ui.picked_id(who)}


class Chores(commands.Cog):
    chore = app_commands.Group(name="chore", description="Household chores")

    def __init__(self, bot):
        self.bot = bot

    @chore.command(description="Add a chore")
    @app_commands.describe(schedule="every day, every week, mondays, every 3 days, monthly or once",
                           who="Anyone (default), one of you, or take turns", first="First due date, like friday or 1/15")
    @app_commands.autocomplete(schedule=schedule_choices, who=who_choices)
    async def add(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 60], schedule: str,
                  points: app_commands.Range[int, 1, 50] = 10, who: str | None = None, first: str | None = None):
        await interaction.response.defer(ephemeral=True)
        day = ui.parse_day(first, self.bot.today()) if first else None
        await tell(interaction, add_chore(self.bot, name, schedule, points, who, day))

    @chore.command(name="list", description="What's due and coming up")
    async def show(self, interaction: discord.Interaction):
        await interaction.response.defer()
        today = self.bot.today()
        chores.reconcile(self.bot.conn, today)
        items = chores.listing(self.bot.conn, today)
        if not items:
            await interaction.followup.send("No chores yet. `/chore starter` adds a sensible set.")
            return
        rows = []
        for item in items:
            who = f" · {db.member_name(self.bot.conn, item['assignee'])}" if item["assignee"] else ""
            when = "waiting" if item["overdue"] else day_text(item["due"], today)
            rows.append(f"**{escape_markdown(item['name'])}** · {when} · {item['points']} pts{who}")
        buttons = [DoneButton(i["id"], i["rev"], i["name"]) for i in chores.due(self.bot.conn, today)]
        extra = {"view": ui.persistent(*buttons)} if buttons else {}
        await interaction.followup.send(embed=ui.embed("🧹 Chores", ui.lines(rows, 4096)), **extra)

    @chore.command(description="Mark a chore done")
    @app_commands.describe(together="Split the points between you")
    @app_commands.autocomplete(chore=open_choices)
    async def done(self, interaction: discord.Interaction, chore: str, together: bool = False):
        instance_id = ui.picked_id(chore)
        row = self.bot.conn.execute("SELECT rev FROM chore_instances WHERE id=?", (instance_id,)).fetchone()
        await finish(interaction, instance_id, row["rev"] if row else 0, together)

    @chore.command(description="Skip a chore this time")
    @app_commands.autocomplete(chore=open_choices)
    async def skip(self, interaction: discord.Interaction, chore: str):
        instance_id = ui.picked_id(chore)
        row = self.bot.conn.execute("SELECT rev FROM chore_instances WHERE id=?", (instance_id,)).fetchone()
        result = chores.skip(self.bot.conn, instance_id, row["rev"] if row else 0, interaction.user.id, self.bot.now())
        then = f" Next: {day_text(result['next_due'], self.bot.today())}." if result["next_due"] else ""
        await interaction.response.send_message(f"⏭️ Skipped **{escape_markdown(result['name'])}** this time.{then}")
        self.bot.refresh_dashboard()

    @chore.command(description="Change a chore")
    @app_commands.autocomplete(chore=chore_choices, schedule=schedule_choices, who=who_choices)
    async def edit(self, interaction: discord.Interaction, chore: str, name: app_commands.Range[str, 1, 60] | None = None,
                   points: app_commands.Range[int, 1, 50] | None = None, schedule: str | None = None, who: str | None = None):
        chore_id = ui.picked_id(chore)
        if name is None and points is None and schedule is None and who is None:
            raise UserError("Tell me what to change: name, points, schedule or who.")
        await interaction.response.defer(ephemeral=True)
        chores.edit(self.bot.conn, chore_id, self.bot.today(), name=name, points_=points, rule=schedule, **owner(who))
        row = self.bot.conn.execute("SELECT * FROM chores WHERE id=?", (chore_id,)).fetchone()
        turns = {"anyone": "anyone", "rotate": "taking turns"}.get(row["assign"]) or db.member_name(self.bot.conn, row["assignee"])
        await tell(interaction, f"✏️ {db.member_name(self.bot.conn, interaction.user.id)} updated **{escape_markdown(row['name'])}**: "
                                f"{row['points']} pts · {recur.describe(row['rule'])} · {turns}")
        self.bot.refresh_dashboard()

    @chore.command(description="Remove a chore")
    @app_commands.autocomplete(chore=chore_choices)
    async def remove(self, interaction: discord.Interaction, chore: str):
        name = chores.remove(self.bot.conn, ui.picked_id(chore))
        await interaction.response.send_message(f"🗑️ Removed **{escape_markdown(name)}**.")
        self.bot.refresh_dashboard()

    @chore.command(description="Add a starter set of common chores")
    async def starter(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        count = chores.starter(self.bot.conn, self.bot.today())
        if not count:
            raise UserError("You already have chores, so I left them as they are.")
        await tell(interaction, f"🧹 Added {count} starter chores. See them with `/chore list`, tweak with `/chore edit`.")
        self.bot.refresh_dashboard()

    @app_commands.command(name="undo", description="Undo your latest chore, meal, task or Wilson log (48 hours)")
    async def undo_command(self, interaction: discord.Interaction):
        text = undo.undo_last(self.bot.conn, interaction.user.id, self.bot.now())
        await interaction.response.send_message(escape_markdown(text))
        self.bot.refresh_dashboard()


async def setup(bot):
    async def tidy(day: date):
        chores.reconcile(bot.conn, bot.today())
        bot.refresh_dashboard()

    await bot.add_cog(Chores(bot))
    bot.add_dynamic_items(DoneButton, UndoButton, TogetherButton, PickButton)
    bot.add_job("chores", time(3, 5), tidy, grace=timedelta(hours=23))
