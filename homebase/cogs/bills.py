import re
from datetime import date, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import cards, charts, ui
from ..core import bills, db, events, recur
from ..core.errors import UserError

REPEATS = [app_commands.Choice(name=r, value=r) for r in events.REPEATS if r != "daily"]


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


def _name(text: str) -> str:
    return discord.utils.escape_markdown(text)


def owed_line(conn) -> str:
    """Who owes whom over all bills together, or nothing when it's even."""
    if (now := bills.owed(conn)) is None:
        return ""
    debtor, creditor, cents = now
    return f"{_name(db.member_name(conn, debtor))} owes {_name(db.member_name(conn, creditor))} **{bills.money(cents)}**"


def in_all(conn) -> str:
    """The total as a line under a post. Nothing while one person lives here alone."""
    return f"\n⚖️ In all, {owed_line(conn) or 'you two are even'}." if len(db.members(conn)) > 1 else ""


def split_words(conn, row, me: int | None = None) -> str:
    """How a bill is split, in words parse_split reads back. Nothing when it's half each."""
    if row["split_user"] is None:
        return ""
    who = "me" if row["split_user"] == me else db.member_name(conn, row["split_user"])
    return who if row["split_pct"] == 100 else f"{who} {row['split_pct']}%"


def split_text(conn, row) -> str:
    if row["split_user"] is None:
        return "half each"
    parts = [(m["name"], row["split_pct"] if m["user_id"] == row["split_user"] else 100 - row["split_pct"]) for m in db.members(conn)]
    return ", ".join(f"{_name(name)} {percent}%" for name, percent in parts)


def parse_split(bot, text: str, me: int) -> tuple[int | None, int]:
    """Empty or "half": half each. "me 60" or "ann 60%": that person pays 60%. A person alone: all of it."""
    if text.casefold() in ("", "half", "half each", "even", "evenly", "50/50"):
        return bills.EVEN
    if text.casefold() in (m["name"].casefold() for m in db.members(bot.conn)):  # it may end in a number
        return ui.person(bot, text, me), 100
    match = re.fullmatch(r"(.*?)\s*(\d{1,3})\s*%?", text)
    who, percent = (match[1] or "me", int(match[2])) if match else (text, 100)
    return ui.person(bot, who, me), percent


def _pay(interaction: discord.Interaction, instance_id: int, rev: int, cents: int | None, payer: int, bill_id: int | None = None) -> tuple[str, discord.ui.View]:
    bot = interaction.client
    paid = bills.pay(bot.conn, instance_id, rev, payer, cents, bot.now(), bill_id)
    bot.refresh_dashboard()
    text = f"✅ {_name(paid['name'])} paid: {bills.money(paid['cents'])} by {_name(db.member_name(bot.conn, payer))}."
    row = bills.instance(bot.conn, instance_id)
    if row["owed_cents"]:
        text += f" {_name(db.member_name(bot.conn, row['owed_by']))}'s part is {bills.money(row['owed_cents'])}."
    text += in_all(bot.conn)
    if paid["next_due"]:
        text += f"\nNext one {_day(paid['next_due'])}."
    return text, ui.persistent(UnpayButton(instance_id, paid["rev"]))


def add_bill(bot, name: str, cents: int, rule: str, first: date, *, category: str = "Other",
             payer: int | None = None, autopay: bool = False, split: tuple[int | None, int] = bills.EVEN) -> str:
    bill_id = bills.add(bot.conn, name, cents, rule, first, category=category, payer=payer, autopay=autopay, split=split)
    bot.refresh_dashboard()
    row = next(r for r in bills.open_instances(bot.conn) if r["bill_id"] == bill_id)
    return (f"🧾 Added {_name(row['name'])}: {bills.money(cents)}, {recur.describe(row['rule'])}, "
            f"first due {_day(date.fromisoformat(row['due']))}, {split_text(bot.conn, row)}.")


def paid_form(bot, row):
    """How much, and who paid. Filled in, so a bill that went as expected is one more tap."""
    from .quick import Field, Form, QuickModal  # quick imports this module

    async def save(interaction: discord.Interaction, amount: str, who: str) -> None:
        payer = ui.person(bot, who or "me", interaction.user.id)
        text, view = _pay(interaction, row["id"], row["rev"], bills.parse_money(amount), payer, row["bill_id"])
        await ui.tell_both(interaction, text, view)

    return QuickModal(Form(f"Paid: {row['name']}", (Field("How much was it?", "45", True, 20), Field("Who paid?", "me, or a name")),
                           save), (bills.money(row["cents"]), "me"))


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
        await interaction.response.send_modal(paid_form(interaction.client, row))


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
        now = "is open again" if bills.instance(bot.conn, self.instance_id)["active"] else "wasn't paid after all"
        bot.refresh_dashboard()
        await interaction.response.edit_message(content=f"↩️ {_name(name)} {now}.{in_all(bot.conn)}", view=None)


async def pay_back(interaction: discord.Interaction, amount: str, owes: int) -> None:
    bot = interaction.client
    cents = bills.parse_money(amount)
    payback = bills.pay_back(bot.conn, cents, bot.now(), owes)
    bot.refresh_dashboard()
    other = next(m["name"] for m in db.members(bot.conn) if m["user_id"] != owes)
    text = f"💸 {_name(db.member_name(bot.conn, owes))} paid {_name(other)} back {bills.money(cents)}.{in_all(bot.conn)}"
    await ui.tell_both(interaction, text, ui.persistent(UndoPayBackButton(payback)))


def pay_back_form(bot):
    """The whole total, filled in. A smaller amount is fine too."""
    from .quick import Field, Form, QuickModal  # quick imports this module

    if (now := bills.owed(bot.conn)) is None:
        raise UserError("You two are even, so there's nothing to pay back.")
    debtor, creditor, cents = now
    form = Form("Paid back", (Field(ui.clip(f"How much did {db.member_name(bot.conn, debtor)} pay back?", 45), "45", True, 20),),
                lambda interaction, amount: pay_back(interaction, amount, debtor))
    return QuickModal(form, (bills.money(cents),))


class UndoPayBackButton(ui.GatedButton, template=r"hb:bill:unback:(?P<id>\d+)"):
    def __init__(self, payback_id: int):
        super().__init__(discord.ui.Button(label="Undo", emoji="↩️", custom_id=f"hb:bill:unback:{payback_id}"))
        self.payback_id = payback_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def press(self, interaction: discord.Interaction) -> None:
        bot = interaction.client
        cents = bills.undo_pay_back(bot.conn, self.payback_id, bot.now())
        bot.refresh_dashboard()
        await interaction.response.edit_message(
            content=f"↩️ The {bills.money(cents)} wasn't paid back after all.{in_all(bot.conn)}", view=None)


async def show_spending(interaction: discord.Interaction, *, private: bool = False) -> None:
    """The latest month with something paid, and the last six next to each other."""
    bot = interaction.client
    data = bills.monthly_by_category(bot.conn, bot.today())
    if not any(data.values()):
        raise UserError("Nothing paid yet, so there's nothing to show.")
    await interaction.response.defer(ephemeral=private, thinking=True)
    month = max(key for key, spent in data.items() if spent)
    card = f"{date.fromisoformat(month + '-01'):%B}", list(data[month].items())
    files = [await bot.render(cards.bills, *card, filename="month.png", alt=cards.bills_alt(*card))]
    if sum(map(bool, data.values())) > 1:
        files.append(await bot.render(charts.bill_spend, data))
    await interaction.followup.send(files=files, ephemeral=private)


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
                           autopay="Paid automatically; you just confirm the amount", split="Half each, or like: me 60")
    @app_commands.choices(repeats=REPEATS)
    @app_commands.autocomplete(category=category_choices)
    async def add(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 60],
                  amount: app_commands.Range[str, 1, 20], due: app_commands.Range[str, 1, 20], repeats: str = "monthly",
                  category: app_commands.Range[str, 1, 40] = "Other", payer: discord.Member | None = None, autopay: bool = False,
                  split: app_commands.Range[str, 1, 60] = ""):
        cents = bills.parse_money(amount)
        first = ui.parse_day(due, self.bot.today())
        await interaction.response.send_message(add_bill(
            self.bot, name, cents, events.rule_for(repeats, first), first, category=category,
            payer=payer.id if payer else None, autopay=autopay, split=parse_split(self.bot, split.strip(), interaction.user.id)))

    @group.command(name="list", description="Open bills")
    async def list_(self, interaction: discord.Interaction):
        bills.reconcile(self.bot.conn, self.bot.today())
        rows = []
        for r in bills.open_instances(self.bot.conn):
            payer = f" · {db.member_name(self.bot.conn, r['payer'])}" if r["payer"] else ""
            auto = " · autopay" if r["autopay"] else ""
            rows.append(f"{_day(date.fromisoformat(r['due']))}: **{_name(r['name'])}** {bills.money(r['cents'])}{payer}{auto}")
        await interaction.response.send_message(embed=ui.embed("🧾 Bills", ui.lines(rows, limit=3900, empty="No open bills.") + in_all(self.bot.conn)))

    @group.command(name="paid", description="Mark a bill as paid")
    @app_commands.describe(amount="Only if it differs from the expected amount", by="Who paid, if it wasn't you")
    @app_commands.autocomplete(bill=open_choices)
    async def paid(self, interaction: discord.Interaction, bill: str, amount: app_commands.Range[str, 1, 20] | None = None,
                   by: discord.Member | None = None):
        row = bills.instance(self.bot.conn, ui.picked_id(bill))
        cents = bills.parse_money(amount) if amount else None
        text, view = _pay(interaction, row["id"], row["rev"], cents, (by or interaction.user).id)
        await interaction.response.send_message(text, view=view)

    @group.command(name="payback", description="One of you paid the other back")
    async def payback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(pay_back_form(self.bot))

    @group.command(name="skip", description="Skip this one (nothing was due)")
    @app_commands.autocomplete(bill=open_choices)
    async def skip(self, interaction: discord.Interaction, bill: str):
        row = bills.instance(self.bot.conn, ui.picked_id(bill))
        name = bills.skip(self.bot.conn, row["id"], row["rev"], self.bot.today())
        self.bot.refresh_dashboard()
        await interaction.response.send_message(f"⏭️ Skipped {_name(name)} for {_day(date.fromisoformat(row['due']))}.")

    @group.command(name="edit", description="Change a bill")
    @app_commands.describe(due="New date for the next payment", split="Like: half, or me 60")
    @app_commands.choices(repeats=REPEATS)
    @app_commands.autocomplete(bill=bill_choices, category=category_choices)
    async def edit(self, interaction: discord.Interaction, bill: str, name: app_commands.Range[str, 1, 60] | None = None,
                   amount: app_commands.Range[str, 1, 20] | None = None, due: app_commands.Range[str, 1, 20] | None = None,
                   repeats: str | None = None, category: app_commands.Range[str, 1, 40] | None = None,
                   payer: discord.Member | None = None, autopay: bool | None = None,
                   split: app_commands.Range[str, 1, 60] | None = None):
        bill_id, today = ui.picked_id(bill), self.bot.today()
        start = ui.parse_day(due, today) if due else None
        rule = None
        if repeats:
            current = [r["due"] for r in bills.open_instances(self.bot.conn) if r["bill_id"] == bill_id]
            anchor = start or (date.fromisoformat(current[0]) if current else today)
            rule = events.rule_for(repeats, anchor)
        bills.edit(self.bot.conn, bill_id, today, name=name, cents=bills.parse_money(amount) if amount else None, rule=rule,
                   start=start, category=category, payer=payer.id if payer else None, autopay=autopay,
                   split=parse_split(self.bot, split.strip(), interaction.user.id) if split else None)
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
        await show_spending(interaction)


async def setup(bot):
    cog = Bills(bot)
    await bot.add_cog(cog)
    bot.add_dynamic_items(PaidButton, UndoPayBackButton, UnpayButton)
    bot.add_job("bill_reminders", time(9, 0), cog.remind, grace=timedelta(hours=11))
