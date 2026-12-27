import asyncio
import re
import sys
import types
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from homebase.core import away, chores, points, undo
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ

TODAY = date(2027, 1, 13)  # Wednesday
DAY = timedelta(days=1)


def make(conn, name="Dishes", value=10, rule="daily", **kwargs):
    chores.add(conn, name, value, rule, TODAY, **kwargs)
    return item(conn, name)


def item(conn, name="Dishes", today=TODAY):
    return next((i for i in chores.listing(conn, today) if i["name"] == name), None)


def do(conn, it, now, user=ANN, **kwargs):
    return chores.complete(conn, it["id"], it["rev"], user, now, **kwargs)


def test_complete_pays_once_and_schedules_next(conn, now):
    it = make(conn)
    assert do(conn, it, now)["next_due"] == TODAY + DAY
    with pytest.raises(UserError):
        do(conn, it, now)
    assert points.balance(conn, ANN) == 10
    with pytest.raises(UserError):  # daily: never early
        do(conn, item(conn), now)


def test_early_limit(conn, now):
    for name, rule in (("a", "every:3"), ("b", "every:1")):
        chores.add(conn, name, 5, rule, TODAY, first_due=TODAY + DAY)
    chores.add(conn, "c", 5, "every:3", TODAY, first_due=TODAY + 2 * DAY)
    do(conn, item(conn, "a"), now)
    for name in ("b", "c"):
        with pytest.raises(UserError):
            do(conn, item(conn, name), now)


def test_daily_cap_pays_remainder_then_zero(conn, now):
    for n in range(6):
        chores.add(conn, f"c{n}", 45, "daily", TODAY)
    paid = [do(conn, item(conn, f"c{n}"), now)["paid"][ANN] for n in range(6)]
    assert paid == [45, 45, 45, 45, 20, 0]
    assert points.balance(conn, ANN) == 200


def test_split_rounds_up_and_each_is_capped(conn, now):
    result = do(conn, make(conn, value=5), now, split=True)
    assert result["paid"] == {ANN: 3, BEN: 3}
    assert points.balance(conn, BEN) == 3


def test_rotation_skips_away_and_undo_restores(conn, now):
    it = make(conn, assign="rotate", assignee=ANN)
    assert it["assignee"] == ANN
    assert do(conn, it, now)["next_assignee"] == BEN
    chores.undo(conn, it["id"], now)
    assert item(conn)["assignee"] == ANN
    away.add(conn, BEN, TODAY, TODAY + 3 * DAY, TODAY)
    assert do(conn, item(conn), now)["next_assignee"] == ANN


def test_away_assignee_shows_as_anyone(conn):
    make(conn, assign="person", assignee=BEN)
    away.add(conn, BEN, TODAY, TODAY, TODAY)
    assert item(conn)["assignee"] is None


def test_undo_reverses_and_blocks_nothing_afterwards(conn, now):
    it = make(conn)
    for _ in range(3):
        do(conn, item(conn), now)
        chores.undo(conn, it["id"], now)
    assert points.balance(conn, ANN) == 0
    do(conn, item(conn), now)
    assert points.balance(conn, ANN) == 10
    assert len(chores.listing(conn, TODAY)) == 1


def test_undo_refuses_stale_late_and_after_successor(conn, now):
    it = make(conn)
    do(conn, it, now)
    with pytest.raises(UserError, match="48 hours"):
        chores.undo(conn, it["id"], now + timedelta(hours=49))
    do(conn, item(conn), now + DAY)
    with pytest.raises(UserError, match="already done"):
        chores.undo(conn, it["id"], now + DAY)
    with pytest.raises(UserError):
        chores.undo(conn, it["id"], now, rev=5)
    assert points.balance(conn, ANN) == 20


def test_once_chore_retires_and_undo_brings_it_back(conn, now):
    it = make(conn, "Fix shelf", rule="once")
    do(conn, it, now)
    chores.reconcile(conn, TODAY)
    assert chores.listing(conn, TODAY) == []
    chores.undo(conn, it["id"], now)
    assert item(conn, "Fix shelf")["rev"] == 1


def test_undo_after_remove_takes_points_without_reopening(conn, now):
    it = make(conn)
    do(conn, it, now)
    chores.remove(conn, it["chore_id"])
    chores.undo(conn, it["id"], now)
    assert points.balance(conn, ANN) == 0 and chores.listing(conn, TODAY) == []


def test_together_converts_keeping_the_date(conn, now):
    it = make(conn, value=20, assign="rotate")
    do(conn, it, now)
    result = chores.together(conn, it["id"], 0, now + DAY)
    assert result["paid"] == {ANN: 10, BEN: 10} and result["next_due"] == TODAY + DAY
    assert (points.balance(conn, ANN), points.earned(conn, TODAY, TODAY)) == (10, 20)
    with pytest.raises(UserError):
        chores.together(conn, it["id"], 0, now)


def test_skip_keeps_the_turn_and_pays_nothing(conn, now):
    it = make(conn, assign="rotate")
    assert chores.skip(conn, it["id"], 0, BEN, now)["next_assignee"] == ANN
    assert points.balance(conn, BEN) == 0


def test_edit_cannot_reopen_a_day_already_done(conn, now):
    it = make(conn)
    do(conn, it, now)
    chores.edit(conn, it["chore_id"], TODAY, rule="every:1")
    assert item(conn)["due"] == TODAY + DAY


def test_validation(conn):
    make(conn)
    for args in (("dishes", 10, "daily"), ("x", 51, "daily"), ("x", 5, "sometimes")):
        with pytest.raises(UserError):
            chores.add(conn, *args, TODAY)
    with pytest.raises(UserError):
        chores.add(conn, "y", 5, "daily", TODAY, assign="person", assignee=999)


def test_household_away_moves_chores_and_early_return_moves_them_back(conn):
    make(conn)
    away.add(conn, None, TODAY, TODAY + 4 * DAY, TODAY)
    chores.reconcile(conn, TODAY)
    chores.reconcile(conn, TODAY)
    assert item(conn)["due"] == TODAY + 5 * DAY
    assert chores.due(conn, TODAY) == [] and chores.summary(conn, TODAY) == []
    away.cancel(conn, None, TODAY + DAY)
    chores.reconcile(conn, TODAY + DAY)
    assert item(conn)["due"] == TODAY + DAY


def test_summary_collapses_overdue(conn):
    for name in ("a", "b"):
        chores.add(conn, name, 5, "daily", TODAY)
    chores.add(conn, "c", 5, "daily", TODAY, first_due=TODAY + DAY)
    lines = chores.summary(conn, TODAY + DAY)
    assert lines[0] == "🕓 Still waiting: a, b" and len(lines) == 2


def test_starter_only_when_empty(conn):
    assert chores.starter(conn, TODAY) == 11
    assert chores.starter(conn, TODAY) == 0
    due = {c["name"]: (c["due"] - TODAY).days for c in chores.listing(conn, TODAY)}
    assert (due["Dishes"], due["Trash"], due["Change sheets"]) == (0, 1, 7)  # TODAY is a Wednesday


def test_undo_last_picks_latest_and_dispatches(conn, now, monkeypatch):
    with pytest.raises(UserError):
        undo.undo_last(conn, ANN, now)
    do(conn, make(conn), now)
    called = []
    for module, function, kind in (("meals", "uncook", "meal"), ("projects", "reopen_task", "project")):
        ref = f"{kind}:7:0"

        def fake(c, item_id, when, *rev, ref=ref):
            called.append(ref)
            points.reverse(c, ref, "undo", when)

        stub = types.SimpleNamespace(**{function: fake})
        monkeypatch.setitem(sys.modules, f"homebase.core.{module}", stub)
        monkeypatch.setattr(f"homebase.core.{module}", stub, raising=False)
        points.earn(conn, ANN, 5, kind, ref, kind, now + timedelta(minutes=len(called) + 1))
        undo.undo_last(conn, ANN, now + timedelta(hours=1))
    assert called == ["meal:7:0", "project:7:0"]
    assert undo.undo_last(conn, ANN, now + timedelta(hours=1)) == "↩️ Undid Dishes."
    assert points.balance(conn, ANN) == 0


def test_cog_loads_and_done_button_works(conn, now, monkeypatch):
    from homebase.bot import HomebaseBot
    from homebase.config import Config

    announce = AsyncMock()
    monkeypatch.setitem(sys.modules, "homebase.cogs.household", types.SimpleNamespace(announce=announce))
    it = make(conn)

    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.chores")
        assert {c.name for c in bot.tree.get_commands()} == {"chore", "undo"}
        module = sys.modules["homebase.cogs.chores"]
        for cls in (module.DoneButton, module.UndoButton, module.TogetherButton):
            button = cls(12, 3)
            match = re.fullmatch(cls.__discord_ui_compiled_template__, button.custom_id)
            again = await cls.from_custom_id(None, button.item, match)
            assert again.custom_id == button.custom_id

        bot.now = lambda: now
        interaction = MagicMock(client=bot)
        interaction.user.id = ANN
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        await module.DoneButton(it["id"], 0).press(interaction)
        assert "Ann did **Dishes**" in interaction.followup.send.call_args.args[0]
        announce.assert_awaited_once_with(bot, ANN)

    asyncio.run(run())


def test_working_ahead_only_once_a_day(conn, now):
    today = now.date()
    cid = chores.add(conn, "Every day weekly", 50, "weekly:mon,tue,wed,thu,fri,sat,sun", today)
    first = chores.listing(conn, today)[0]
    chores.complete(conn, first["id"], first["rev"], 1001, now)
    ahead = chores.listing(conn, today)[0]
    with pytest.raises(UserError):
        chores.complete(conn, ahead["id"], ahead["rev"], 1001, now)
    chores.edit(conn, cid, today, rule="every:4")
    moved = chores.listing(conn, today)[0]
    with pytest.raises(UserError):
        chores.complete(conn, moved["id"], moved["rev"], 1001, now)
    assert points.balance(conn, 1001) == 50


def test_pick_walks_through_what_is_yours_then_offers_your_partners(conn, now):
    assert chores.pick(conn, ANN, TODAY, 0) is None
    for name, who in (("Dishes", None), ("Mop", ANN), ("Trash", BEN), ("Vacuum", None)):
        make(conn, name, **({"assign": "person", "assignee": who} if who else {}))
    make(conn, "Later", first_due=TODAY + DAY)
    shown = [chores.pick(conn, ANN, TODAY, 5)]
    while len(shown) < 4:
        shown.append(chores.pick(conn, ANN, TODAY, 5, shown[-1]["id"]))
    assert {i["name"] for i in shown[:3]} == {"Dishes", "Mop", "Vacuum"} and shown[3]["id"] == shown[0]["id"]
    assert not shown[0]["only"]
    for it in shown[:3]:
        do(conn, it, now)
    left = chores.pick(conn, ANN, TODAY, 5)
    assert left["name"] == "Trash" and left["only"]
    do(conn, left, now)
    assert chores.pick(conn, ANN, TODAY, 5) is None


def test_pick_is_empty_while_the_household_is_away(conn):
    make(conn)
    away.add(conn, None, TODAY, TODAY, TODAY)
    assert chores.pick(conn, ANN, TODAY, 0) is None
