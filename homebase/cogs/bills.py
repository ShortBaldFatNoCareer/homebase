from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import charts, ui
from ..core import bills, db, events, recur
from ..core.errors import UserError

REPEATS = [app_commands.Choice(name=r, value=r) for r in events.REPEATS if r != "daily"]


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


def _name(text: str) -> str:
    return discord.utils.escape_markdown(text)


def _pay(interaction: discord.Interaction, instance_id: int, rev: int, cents: int | None) -> tuple[str, discord.ui.View]:
    bot = interaction.client
    paid = bills.pay(bot.conn, instance_id, rev, interaction.user.id, cents, bot.now())
    bot.refresh_dashboard()
    text = f"✅ {_name(paid['name'])} paid: {bills.money(paid['cents'])} by {db.member_name(bot.conn, interaction.user.id)}."
    if paid["next_due"]:
        text += f" Next one {_day(paid['next_due'])}."
    return text, ui.persistent(UnpayButton(instance_id, paid["rev"]))


def add_bill(bot, name: str, cents: int, rule: str, first: date, *, category: str = "Other",
             payer: int | None = None, autopay: bool = False) -> str:
    bill_id = bills.add(bot.conn, name, cents, rule, first, category=category, payer=payer, autopay=autopay)
    bot.refresh_dashboard()
    row = next(r for r in bills.open_instances(bot.conn) if r["bill_id"] == bill_id)
    return (f"🧾 Added {_name(row['name'])}: {bills.money(cents)}, {recur.describe(row['rule'])}, "
            f"first due {_day(date.fromisoformat(row['due']))}.")


class AmountModal(ui.GatedModal, title="Confirm the amount"):
    amount = discord.ui.TextInput(label="Amount paid", max_length=20)

    def __init__(self, instance_id: int, rev: int, cents: int):
        super().__init__()
        self.instance_id, self.rev = instance_id, rev
        self.amount.default = bills.money(cents)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text, view = _pay(interaction, self.instance_id, self.rev, bills.parse_money(self.amount.value))
        await interaction.response.send_message(text, view=view)


class PaidButton(ui.GatedButton, template=r"hb:bill:paid:(?P<bill>\d+):(?P<id>\d+):(?P<rev>\d+)"):
    def __init__(self, bill_id: int, instance_id: int, rev: int, label: str = "Paid"):
        super().__init__(discord.ui.Button(label=label[:80], emoji="✅", style=discord.ButtonStyle.success,
                                           custom_id=f"hb:bill:paid:{bill_id}:{instance_id}:{rev}"))
        self.bill_id, self.instance_id, self.rev = bill_id, instance_id, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["bill"]), int(match["id"]), int(match["rev"]), item.label or "Paid")

    async def press(self, interaction: discord.Interaction) -> None:
        row = bills.instance(interaction.client.conn, self.instance_id)
        # instance ids can be reused after an undo, so the bill has to match too
        if row["bill_id"] != self.bill_id or row["status"] != "open" or row["rev"] != self.rev:
            raise UserError("That one is already taken care of.")
        if row["autopay"]:
            await interaction.response.send_modal(AmountModal(self.instance_id, self.rev, row["cents"]))
            return
        text, view = _pay(interaction, self.instance_id, self.rev, None)
        await interaction.response.send_message(text, view=view)


class UnpayButton(ui.GatedButton, template=r"hb:bill:unpay:(?P<id>\d+):(?P<rev>\d+)"):
    def __init__(self, instance_id: int, rev: int):
        super().__init__(discord.ui.Button(label="Undo", custom_id=f"hb:bill:unpay:{instance_id}:{rev}"))
        self.instance_id, self.rev = instance_id, rev

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["rev"]))

    async def press(self, interaction: discord.Interaction) -> None:
        bot = interaction.client
        if bills.instance(bot.conn, self.instance_id)["rev"] != self.rev:
            raise UserError("That payment has already changed.")
        name = bills.unpay(bot.conn, self.instance_id, bot.now())
        bot.refresh_dashboard()
        await interaction.response.send_message(f"↩️ {_name(name)} is open again.")


class Bills(commands.Cog):
    group = app_commands.Group(name="bill", description="Household bills")

    def __init__(self, bot):
        self.bot = bot

    async def remind(self, day: date) -> None:
        bills.reconcile(self.bot.conn, day)
        failed = False
        for r in bills.reminders(self.bot.conn, day):
            when = {0: "today", 1: "tomorrow"}.get((r["due"] - day).days, _day(r["due"]))
            text = f"🧾 {_name(r['name'])}: {bills.money(r['cents'])} due {when}."
            if r["autopay"]:
                text = f"🧾 {_name(r['name'])} autopays {when}. Confirm the amount (expected {bills.money(r['cents'])})."
            button = PaidButton(r["bill_id"], r["instance_id"], r["rev"])
            if await self.bot.post("home", text, ping=[r["payer"]], silent=False, view=ui.persistent(button)):
                bills.mark_reminded(self.bot.conn, r)
            else:
                failed = True
        if failed:
            raise RuntimeError("some bill reminders were not posted")  # the job runner retries

    # ---- autocomplete
    async def open_choices(self, interaction: discord.Interaction, current: str):
        bills.reconcile(self.bot.conn, self.bot.today())
        pairs = [(f"{r['name']} · {bills.money(r['cents'])} · {_day(date.fromisoformat(r['due']))}", str(r["id"]))
                 for r in bills.open_instances(self.bot.conn)]
        return ui.choices(pairs, current)

    async def bill_choices(self, interaction: discord.Interaction, current: str):
        return ui.choices([(r["name"], str(r["id"])) for r in bills.active_bills(self.bot.conn)], current)

    async def category_choices(self, interaction: discord.Interaction, current: str):
        used = [r["category"] for r in bills.active_bills(self.bot.conn)]
        return ui.choices([(c, c) for c in dict.fromkeys([*bills.CATEGORIES, *used])], current)

    # ---- commands
    @group.command(name="add", description="Add a bill")
    @app_commands.describe(amount="Expected amount, like 45 or $1,200", due="First due date: 1/15, friday, 2027-02-01",
                           autopay="Paid automatically; you just confirm the amount")
    @app_commands.choices(repeats=REPEATS)
    @app_commands.autocomplete(category=category_choices)
    async def add(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 60],
                  amount: app_commands.Range[str, 1, 20], due: app_commands.Range[str, 1, 20], repeats: str = "monthly",
                  category: app_commands.Range[str, 1, 40] = "Other", payer: discord.Member | None = None, autopay: bool = False):
        cents = bills.parse_money(amount)
        first = ui.parse_day(due, self.bot.today())
        await interaction.response.send_message(add_bill(
            self.bot, name, cents, events.rule_for(repeats, first), first, category=category,
            payer=payer.id if payer else None, autopay=autopay))

    @group.command(name="list", description="Open bills")
    async def list_(self, interaction: discord.Interaction):
        bills.reconcile(self.bot.conn, self.bot.today())
        rows = []
        for r in bills.open_instances(self.bot.conn):
            payer = f" · {db.member_name(self.bot.conn, r['payer'])}" if r["payer"] else ""
            auto = " · autopay" if r["autopay"] else ""
            rows.append(f"{_day(date.fromisoformat(r['due']))}: **{_name(r['name'])}** {bills.money(r['cents'])}{payer}{auto}")
        await interaction.response.send_message(embed=ui.embed("🧾 Bills", ui.lines(rows, limit=4000, empty="No open bills.")))

    @group.command(name="paid", description="Mark a bill as paid")
    @app_commands.describe(amount="Only if it differs from the expected amount")
    @app_commands.autocomplete(bill=open_choices)
    async def paid(self, interaction: discord.Interaction, bill: str, amount: app_commands.Range[str, 1, 20] | None = None):
        row = bills.instance(self.bot.conn, ui.picked_id(bill))
        cents = bills.parse_money(amount) if amount else None
        text, view = _pay(interaction, row["id"], row["rev"], cents)
        await interaction.response.send_message(text, view=view)

    @group.command(name="skip", description="Skip this one (nothing was due)")
    @app_commands.autocomplete(bill=open_choices)
    async def skip(self, interaction: discord.Interaction, bill: str):
        row = bills.instance(self.bot.conn, ui.picked_id(bill))
        name = bills.skip(self.bot.conn, row["id"], row["rev"], self.bot.today())
        self.bot.refresh_dashboard()
        await interaction.response.send_message(f"⏭️ Skipped {_name(name)} for {_day(date.fromisoformat(row['due']))}.")

    @group.command(name="edit", description="Change a bill")
    @app_commands.describe(due="New date for the next payment")
    @app_commands.choices(repeats=REPEATS)
    @app_commands.autocomplete(bill=bill_choices, category=category_choices)
    async def edit(self, interaction: discord.Interaction, bill: str, name: app_commands.Range[str, 1, 60] | None = None,
                   amount: app_commands.Range[str, 1, 20] | None = None, due: app_commands.Range[str, 1, 20] | None = None,
                   repeats: str | None = None, category: app_commands.Range[str, 1, 40] | None = None,
                   payer: discord.Member | None = None, autopay: bool | None = None):
        bill_id, today = ui.picked_id(bill), self.bot.today()
        start = ui.parse_day(due, today) if due else None
        rule = None
        if repeats:
            current = [r["due"] for r in bills.open_instances(self.bot.conn) if r["bill_id"] == bill_id]
            anchor = start or (date.fromisoformat(current[0]) if current else today)
            rule = events.rule_for(repeats, anchor)
        bills.edit(self.bot.conn, bill_id, today, name=name, cents=bills.parse_money(amount) if amount else None, rule=rule,
                   start=start, category=category, payer=payer.id if payer else None, autopay=autopay)
        self.bot.refresh_dashboard()
        row = bills.get(self.bot.conn, bill_id)
        await interaction.response.send_message(f"🧾 Updated {_name(row['name'])}: {bills.money(row['cents'])}.")

    @group.command(name="remove", description="Stop tracking a bill (history is kept)")
    @app_commands.autocomplete(bill=bill_choices)
    async def remove(self, interaction: discord.Interaction, bill: str):
        name = bills.remove(self.bot.conn, ui.picked_id(bill))
        self.bot.refresh_dashboard()
        await interaction.response.send_message(f"🗑️ Removed {_name(name)}.")

    @group.command(name="chart", description="Monthly spending by category")
    async def chart(self, interaction: discord.Interaction):
        data = bills.monthly_by_category(self.bot.conn, self.bot.today())
        if not any(data.values()):
            raise UserError("Nothing paid yet, so there's nothing to chart.")
        await interaction.response.defer()
        await interaction.followup.send(file=await self.bot.render(charts.bill_spend, data))


async def setup(bot):
    cog = Bills(bot)
    await bot.add_cog(cog)
    bot.add_dynamic_items(PaidButton, UnpayButton)
    bot.add_job("bill_reminders", time(9, 0), cog.remind, grace=timedelta(hours=11))
