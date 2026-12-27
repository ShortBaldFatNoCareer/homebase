import asyncio
from datetime import date, timedelta
from pathlib import Path

import pytest

from homebase.bot import HomebaseBot
from homebase.cogs.bills import PaidButton, UnpayButton
from homebase.config import Config
from homebase.core import bills, recur
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def open_one(conn):
    (row,) = bills.open_instances(conn)
    return row


def rent(conn, **kwargs):
    return bills.add(conn, "Rent", 120000, "monthly:15", date(2027, 1, 13), category="housing", **kwargs)


def test_money():
    assert [bills.parse_money(t) for t in ("$1,234.56", "45", " $ 7.5 ", "0")] == [123456, 4500, 750, 0]
    for bad in ("", "-4", "1,23", "4.567", "abc", "10000000"):
        with pytest.raises(UserError):
            bills.parse_money(bad)
    assert bills.money(123456) == "$1,234.56"


def test_add_and_pay_advances_one_at_a_time(conn, now):
    rent(conn)
    row = open_one(conn)
    assert (row["due"], row["category"]) == ("2027-01-15", "Housing")
    paid = bills.pay(conn, row["id"], row["rev"], ANN, None, now)
    assert (paid["cents"], paid["next_due"]) == (120000, date(2027, 2, 15))
    bills.reconcile(conn, now.date())
    assert open_one(conn)["due"] == "2027-02-15"
    with pytest.raises(UserError):
        bills.pay(conn, row["id"], row["rev"], BEN, None, now)


def test_add_rejects_duplicates_and_strangers(conn):
    rent(conn)
    for kwargs in ({"name": "rent"}, {"name": "Gas", "payer": 999}, {"name": " "}):
        with pytest.raises(UserError):
            bills.add(conn, kwargs.pop("name"), 100, "once", date(2027, 1, 20), **kwargs)
    assert len(bills.active_bills(conn)) == 1


def test_undo_leaves_one_open_even_after_the_next_date_moved(conn, now):
    bill = rent(conn)
    row = open_one(conn)
    bills.pay(conn, row["id"], 0, ANN, None, now)
    bills.edit(conn, bill, now.date(), rule="monthly:5", start=date(2027, 1, 5))
    bills.unpay(conn, row["id"], now)
    assert open_one(conn)["id"] == row["id"]


def test_a_rule_moves_with_its_day():
    for rule, day, new in (("monthly:31", date(2027, 2, 10), "monthly:10"), ("yearly:02-29", date(2027, 3, 5), "yearly:03-05"),
                           ("weekly:mon", date(2027, 1, 13), "weekly:wed"), ("weekly:mon,thu", date(2027, 1, 13), "weekly:mon,thu"),
                           ("every:14", date(2027, 1, 13), "every:14"), ("once", date(2027, 1, 13), "once")):
        assert recur.moved(rule, day) == new


def test_once_bill_does_not_repeat(conn, now):
    bills.add(conn, "Permit", 5000, "once", date(2027, 1, 20))
    row = open_one(conn)
    assert bills.pay(conn, row["id"], 0, ANN, 4000, now)["next_due"] is None
    bills.reconcile(conn, now.date())
    assert bills.open_instances(conn) == []


def test_unpay_within_48h_removes_the_next_one(conn, now):
    rent(conn)
    first = open_one(conn)
    bills.pay(conn, first["id"], 0, ANN, 99, now)
    with pytest.raises(UserError):
        bills.unpay(conn, first["id"], now + timedelta(hours=49))
    bills.unpay(conn, first["id"], now + timedelta(hours=47))
    row = open_one(conn)
    assert (row["id"], row["due"], row["rev"]) == (first["id"], "2027-01-15", 2)
    with pytest.raises(UserError):
        bills.unpay(conn, first["id"], now)
    with pytest.raises(UserError):
        bills.pay(conn, first["id"], 0, ANN, None, now)


def test_skip_edit_remove(conn, now):
    bill_id = rent(conn)
    assert bills.skip(conn, open_one(conn)["id"], 0, now.date()) == "Rent"
    assert open_one(conn)["due"] == "2027-02-15"
    bills.edit(conn, bill_id, now.date(), cents=125000, rule="monthly:1")
    assert (open_one(conn)["due"], open_one(conn)["cents"]) == ("2027-03-01", 125000)
    with pytest.raises(UserError):
        bills.edit(conn, bill_id, now.date(), rule="once", start=date(2027, 1, 15))
    bills.remove(conn, bill_id)
    bills.reconcile(conn, now.date())
    assert bills.open_instances(conn) == []
    rent(conn)


def test_summary_overdue_collapses(conn, now):
    for name, day in (("Gas", 2), ("Water", 5), ("Net", 14), ("Far", 25)):
        bills.add(conn, name, 1000, "once", date(2027, 1, day))
    assert bills.summary(conn, now.date()) == ["🧾 Still open: Gas (Jan 2), Water (Jan 5)", "🧾 Net $10.00, due tomorrow"]


def test_reminder_stages_send_once_and_only_most_urgent(conn):
    rent(conn)

    def stages(day):
        out = bills.reminders(conn, date(2027, 1, day))
        for reminder in out:
            bills.mark_reminded(conn, reminder)
        return [r["stage"] for r in out]

    assert stages(11) == []
    assert stages(13) == [3]  # first run two days out
    assert stages(13) == []
    assert stages(14) == [1]
    assert stages(15) == [0]
    assert stages(16) == []


def test_autopay_only_reminds_on_the_day(conn):
    rent(conn, autopay=True, payer=BEN)
    assert bills.reminders(conn, date(2027, 1, 14)) == []
    (r,) = bills.reminders(conn, date(2027, 1, 15))
    assert (r["stage"], r["payer"], r["autopay"]) == (0, BEN, True)


def test_monthly_by_category_uses_paid_date(conn, now):
    rent(conn)
    bills.pay(conn, open_one(conn)["id"], 0, ANN, None, now)
    data = bills.monthly_by_category(conn, date(2027, 2, 1), months=3)
    assert data == {"2026-12": {}, "2027-01": {"Housing": 120000}, "2027-02": {}}


def test_cog_loads_and_buttons_round_trip(conn):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.bills")
        assert bot.tree.get_command("bill").get_command("paid")
        assert [j.name for j in bot.jobs] == ["bill_reminders"]
        for button in (PaidButton(1, 2, 3), UnpayButton(2, 4)):
            cls = type(button)
            match = cls.__discord_ui_compiled_template__.fullmatch(button.item.custom_id)
            assert (await cls.from_custom_id(None, button.item, match)).item.custom_id == button.item.custom_id

    asyncio.run(run())


def test_reminder_not_swallowed_by_reused_instance_id(conn, now):
    from datetime import date, timedelta

    from homebase.core import bills

    today = now.date()
    bills.add(conn, "gym", 100, "weekly:thu", today)
    first = bills.open_instances(conn)[0]
    bills.pay(conn, first["id"], first["rev"], 1001, None, now)
    nxt = bills.open_instances(conn)[0]
    due = date.fromisoformat(nxt["due"])
    for reminder in bills.reminders(conn, due - timedelta(days=3)):
        bills.mark_reminded(conn, reminder)
    bills.unpay(conn, first["id"], now)
    bills.add(conn, "rent", 100000, f"monthly:{due.day}", due)
    assert "rent" in [r["name"] for r in bills.reminders(conn, due - timedelta(days=3))]
