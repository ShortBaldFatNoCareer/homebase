"""The bills room: one living message with who owes whom, a button for each bill to pay, and buttons to add, change and settle up."""
from datetime import date

import discord
from discord.ui import ActionRow, Container, Section, Separator, TextDisplay
from discord.utils import escape_markdown as esc

from .. import ui
from ..core import bills, db, recur
from ..core.errors import UserError
from .bills import PaidButton, owed_line, parse_split, pay_back_form, show_spending, split_text, split_words
from .quick import FORMS, Editable, Form, QuickModal, pick_to_change, typed_over

MOST = 8  # three components each, so that the message stays inside Discord's 40


def _day(text: str) -> str:
    day = date.fromisoformat(text)
    return f"{day:%a %b} {day.day}"


def change_form(bot, bill_id: int) -> QuickModal:
    """The bill form, filled in. Only the boxes someone typed in change, so two people can't undo each other's edits."""
    row = next((r for r in bills.open_instances(bot.conn) if r["bill_id"] == bill_id), None)
    if row is None:
        raise UserError("That bill isn't open any more.")
    due = date.fromisoformat(row["due"])
    filled = (row["name"], bills.money(row["cents"]), f"{due.month}/{due.day}/{due.year}", recur.words(row["rule"], due),
              split_words(bot.conn, row))

    async def save(interaction: discord.Interaction, *typed: str) -> None:
        name, amount, when, often, split = typed_over(typed, filled)
        start = ui.parse_day(when, bot.today()) if when is not None else None
        rule = recur.parse(often or "monthly", start or due) if often is not None else None
        if start and rule is None:
            rule = recur.moved(bills.get(bot.conn, bill_id)["rule"], start)
        bills.edit(bot.conn, bill_id, bot.today(), name=name, cents=None if amount is None else bills.parse_money(amount),
                   rule=rule, start=start,
                   split=None if split is None else parse_split(bot, split, interaction.user.id))
        bot.refresh_dashboard()
        new = bills.get(bot.conn, bill_id)
        due_now = next((_day(r["due"]) for r in bills.open_instances(bot.conn) if r["bill_id"] == bill_id), "later")
        text = (f"✏️ Changed {esc(new['name'])}: {bills.money(new['cents'])}, {recur.describe(new['rule'])}, next due {due_now}, "
                f"{split_text(bot.conn, new)}.")
        await ui.tell_both(interaction, text)

    return QuickModal(Form("Change a bill", FORMS["bill"].fields, save), filled)


BILLS = Editable("bill", lambda bot: [(r["bill_id"], r["name"], f"{bills.money(r['cents'])}, due {_day(r['due'])}") for r in bills.open_instances(bot.conn)],
                 change_form, lambda bot, bill_id: bills.remove(bot.conn, bill_id))


class AddBillButton(ui.GatedButton, template=r"hb:bills:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add a bill", emoji="➕", style=discord.ButtonStyle.primary, custom_id="hb:bills:add"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(QuickModal(FORMS["bill"]))


class ChangeBillButton(ui.GatedButton, template=r"hb:bills:change"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Change or remove", emoji="✏️", custom_id="hb:bills:change"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await pick_to_change(interaction, BILLS)


class PayBackButton(ui.GatedButton, template=r"hb:bills:back"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Paid back", emoji="💸", style=discord.ButtonStyle.success, custom_id="hb:bills:back"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(pay_back_form(interaction.client))


class SpendingButton(ui.GatedButton, template=r"hb:bills:spent"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="What we spent", emoji="📊", custom_id="hb:bills:spent"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def press(self, interaction: discord.Interaction) -> None:
        await show_spending(interaction, private=True)


class BillsRoom(ui.Board):
    room = "bills"

    def draw(self) -> discord.ui.LayoutView:
        conn, today = self.bot.conn, self.bot.today()
        bills.reconcile(conn, today)
        due, owed = bills.open_instances(conn), owed_line(conn)
        head = [*([f"⚖️ {owed or 'You two are even'}", "-# What each payment left the other one owing, minus what was paid back."]
                               if len(db.members(conn)) > 1 else [])]
        rows = []
        for r in due[:MOST]:
            when = f"still open from {_day(r['due'])}" if r["due"] < today.isoformat() else f"due {_day(r['due'])}"
            rows.append(Section(TextDisplay(f"**{ui.clip(esc(r['name']), 90)}** · {bills.money(r['cents'])}\n"
                                            f"-# {when} · {split_text(conn, r)}{' · pays itself' if r['autopay'] else ''}"),
                                accessory=PaidButton(r["bill_id"], r["id"], r["rev"])))
        if not rows:
            rows.append(TextDisplay("Nothing to pay. Tap **➕ Add a bill** for rent, power, or anything you share."))
        elif len(due) > MOST:
            rows.append(TextDisplay(f"-# and {len(due) - MOST} more in `/bill list`"))
        paid = [f"-# {_day(r['paid_on'])}: {esc(db.member_name(conn, r['paid_by']))} paid {esc(r['name'])}, {bills.money(r['paid_cents'])}"
                for r in bills.recent(conn, 5)]
        return ui.persistent_layout(Container(
            ui.board_picture("bills"), *([TextDisplay("\n".join(head)), Separator()] if head else []), *rows,
            *([Separator(), TextDisplay(ui.lines(["**Paid lately**", *paid], 1000))] if paid else []),
            ActionRow(AddBillButton(), *([PayBackButton()] if owed else []), *([ChangeBillButton()] if due else []),
                      *([SpendingButton()] if paid else [])),
            accent_color=ui.COLOR))


async def setup(bot):
    await bot.add_cog(BillsRoom(bot))
    bot.add_dynamic_items(AddBillButton, ChangeBillButton, PayBackButton, SpendingButton)
