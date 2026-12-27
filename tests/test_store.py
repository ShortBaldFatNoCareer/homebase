import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from homebase.bot import HomebaseBot
from homebase.config import Config
from homebase.core import achievements, points, store
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def give(conn, now, user_id=ANN, amount=500):
    points.earn(conn, user_id, amount, "bonus", f"give:{user_id}:{amount}", "", now)


def reward(conn, cost=100):
    return store.add_reward(conn, "Dessert", cost)


def test_reward_rules_and_starter(conn):
    assert store.starter(conn) == 8 and store.starter(conn) == 0
    rid = store.add_reward(conn, "Tea", 5)
    with pytest.raises(UserError):
        store.add_reward(conn, "tea", 9)
    with pytest.raises(UserError):
        store.edit_reward(conn, rid, name="Sleep in")
    with pytest.raises(UserError):
        store.edit_reward(conn, rid, cost=0)
    assert store.edit_reward(conn, rid, cost=7)["cost"] == 7
    store.remove_reward(conn, rid)
    with pytest.raises(UserError):
        store.reward(conn, rid)
    store.add_reward(conn, "Tea", 5)  # the name is free again


def test_buy_needs_points_and_agreed_price(conn, now):
    item = reward(conn)
    with pytest.raises(UserError):
        store.buy(conn, item, ANN, now)
    assert store.pending(conn) == []
    give(conn, now)
    with pytest.raises(UserError):
        store.buy(conn, item, ANN, now, cost=90)
    store.buy(conn, item, ANN, now, cost=100)
    assert points.balance(conn, ANN) == 400 and len(store.pending(conn)) == 1
    assert store.summary(conn, now.date()) == ["🎁 Ann is waiting on: Dessert"]


def test_fulfil_is_for_the_other_person_and_final(conn, now):
    give(conn, now)
    rid = store.buy(conn, reward(conn), ANN, now)["id"]
    for act in (store.fulfil, store.decline):
        with pytest.raises(UserError):
            act(conn, rid, ANN, now)
    store.fulfil(conn, rid, BEN, now)
    for act, who in ((store.decline, BEN), (store.cancel, ANN), (store.fulfil, BEN)):
        with pytest.raises(UserError):
            act(conn, rid, who, now)
    assert points.balance(conn, ANN) == 400


def test_sole_member_resolves_their_own(conn, now):
    conn.execute("DELETE FROM members WHERE user_id=?", (BEN,))
    give(conn, now)
    rid = store.buy(conn, reward(conn), ANN, now)["id"]
    store.fulfil(conn, rid, ANN, now)


def test_decline_and_cancel_refund_once(conn, now):
    give(conn, now)
    item = reward(conn)
    first = store.buy(conn, item, ANN, now)["id"]
    store.decline(conn, first, BEN, now)
    with pytest.raises(UserError):
        store.decline(conn, first, BEN, now)
    second = store.buy(conn, item, ANN, now)["id"]
    with pytest.raises(UserError):
        store.cancel(conn, second, BEN, now)
    store.cancel(conn, second, ANN, now)
    assert points.balance(conn, ANN) == 500 and points.xp(conn, ANN) == 500


def test_expiry_after_14_days(conn, now):
    give(conn, now)
    store.buy(conn, reward(conn), ANN, now)
    assert store.expire(conn, now + timedelta(days=13)) == []
    assert len(store.expire(conn, now + timedelta(days=14))) == 1
    assert store.expire(conn, now + timedelta(days=15)) == []
    assert points.balance(conn, ANN) == 500


def test_goal_caps_reaches_and_is_announced(conn, now):
    give(conn, now)
    give(conn, now, BEN)
    store.create_goal(conn, "Trip", 300, now)
    with pytest.raises(UserError):
        store.create_goal(conn, "Other", 10, now)
    store.contribute(conn, ANN, 200, now)
    done = store.contribute(conn, BEN, 999, now)
    assert (done["added"], done["total"], done["status"]) == (100, 300, "reached")
    assert points.balance(conn, BEN) == 400 and store.active_goal(conn) is None
    with pytest.raises(UserError):
        store.cancel_goal(conn, now)
    titles = [t for t, _ in achievements.check(conn, BEN, now.date())]
    assert "🎯 Goal reached" in titles
    assert achievements.check(conn, BEN, now.date()) == []


def test_cancel_goal_refunds_every_contribution_once(conn, now):
    give(conn, now)
    give(conn, now, BEN)
    store.create_goal(conn, "Trip", 1000, now)
    for user_id, amount in ((ANN, 100), (ANN, 50), (BEN, 25)):
        store.contribute(conn, user_id, amount, now)
    with pytest.raises(UserError):
        store.contribute(conn, BEN, 600, now)
    assert store.active_goal(conn)["total"] == 175
    store.cancel_goal(conn, now)
    with pytest.raises(UserError):
        store.cancel_goal(conn, now)
    assert points.balance(conn, ANN) == points.balance(conn, BEN) == 500


def test_cog_loads_and_buttons_round_trip(conn):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.store")
        cog = bot.extensions["homebase.cogs.store"]
        buttons = [cog.OpenStoreButton(), *(cog.RedemptionButton(a, 7) for a in cog.ACTIONS)]
        for button in buttons:
            template = type(button).__discord_ui_compiled_template__
            match = template.fullmatch(button.item.custom_id)
            again = await type(button).from_custom_id(None, button.item, match)
            assert again.item.custom_id == button.item.custom_id
        assert {c.name for c in bot.tree.get_command("store").commands} == {
            "browse", "add", "edit", "remove", "pending", "goal_create", "goal_add", "goal_cancel"}
        cog.BrowseView([{"id": 1, "name": "Tea", "cost": 5}])

    asyncio.run(run())
