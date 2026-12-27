import asyncio
import re
from datetime import timedelta
from pathlib import Path

import pytest

from homebase import ui
from homebase.bot import HomebaseBot
from homebase.cogs import groceries as grocery_cog
from homebase.config import Config
from homebase.core import db, groceries, meals, points
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def test_dinner_pays_once_and_undo_replan_does_not_farm(conn, now):
    today = now.date()
    for _ in range(4):
        meal = meals.plan(conn, today, "dinner", "Tacos")
        assert meals.cook(conn, meal, ANN, now)["points"] == 20
        for blocked in (lambda: meals.cook(conn, meal, BEN, now), lambda: meals.clear(conn, today, "dinner"),
                        lambda: meals.plan(conn, today, "dinner", "Soup")):
            with pytest.raises(UserError):
                blocked()
        meals.uncook(conn, meal, now)
        with pytest.raises(UserError):
            meals.uncook(conn, meal, now)
        meals.clear(conn, today, "dinner")
        assert points.balance(conn, ANN) == 0
    meals.cook(conn, meals.plan(conn, today, "dinner", "Soup"), ANN, now)
    assert points.balance(conn, ANN) == 20


def test_uncook_checks_the_version_and_the_48_hours(conn, now):
    meal = meals.plan(conn, now.date(), "dinner", "Tacos")
    old = meals.cook(conn, meal, ANN, now)
    assert meals.uncook(conn, meal, now, old["rev"]) == "Tacos"
    new = meals.cook(conn, meal, BEN, now)
    assert new["rev"] == old["rev"] + 1
    for rev, when in ((old["rev"], now), (new["rev"], now + timedelta(hours=49))):
        with pytest.raises(UserError):
            meals.uncook(conn, meal, when, rev)
    assert points.balance(conn, BEN) == 20
    meals.uncook(conn, meal, now + timedelta(hours=47), new["rev"])
    assert points.balance(conn, BEN) == 0


def test_replace_keeps_id_and_rev(conn, now):
    first = meals.plan(conn, now.date(), "dinner", "Tacos")
    meals.cook(conn, first, ANN, now)
    meals.uncook(conn, first, now)
    assert meals.plan(conn, now.date(), "dinner", "Soup", cook=BEN) == first
    assert meals.get(conn, first)["rev"] == 1
    assert meals.summary(conn, now.date()) == ["🍽️ Dinner: Soup (Ben cooking)"]


@pytest.mark.parametrize("back,slot,paid", [(0, "dinner", 20), (1, "dinner", 20), (2, "dinner", 0), (0, "lunch", 0)])
def test_what_pays(conn, now, back, slot, paid):
    meal = meals.plan(conn, now.date() - timedelta(days=back), slot, "Food")
    assert meals.cook(conn, meal, ANN, now)["points"] == paid


def test_future_meal_cannot_be_cooked(conn, now):
    meal = meals.plan(conn, now.date() + timedelta(days=1), "dinner", "Food")
    with pytest.raises(UserError):
        meals.cook(conn, meal, ANN, now)


def test_recipes_and_shopping(conn, now):
    recipe = meals.add_recipe(conn, "Tacos", "tortillas, 2 avocados\nlimes x3,")
    with pytest.raises(UserError):
        meals.add_recipe(conn, "tacos", "")
    with pytest.raises(UserError):
        meals.add_recipe(conn, "Pie", "", "javascript:x")
    with pytest.raises(UserError):
        meals.plan(conn, now.date(), "dinner", "")
    meals.plan(conn, now.date(), "dinner", "", recipe)
    meals.plan(conn, now.date() + timedelta(days=2), "lunch", "Again", recipe)
    assert meals.shop(conn, ANN, now) == ["tortillas", "avocados", "limes"]
    assert [(i["name"], i["qty"]) for i in groceries.items(conn)] == [("tortillas", ""), ("avocados", "2"), ("limes", "3")]
    meals.remove_recipe(conn, recipe)
    assert meals.find(conn, now.date(), "dinner")["recipe_id"] is None
    with pytest.raises(UserError):
        meals.shop(conn, ANN, now)


def test_grocery_parsing():
    assert groceries.parse("2 milk, eggs x12,\n 7up , 2% milk, 3x  soda") == [
        ("milk", "2"), ("eggs", "12"), ("7up", ""), ("2% milk", ""), ("soda", "3")]


def test_dedupe_check_and_clear(conn, now):
    assert groceries.add(conn, "Milk, milk, bread", ANN, now) == {"added": ["Milk", "bread"], "already": ["Milk"]}
    milk, bread = (i["id"] for i in groceries.items(conn))
    groceries.set_checked(conn, milk, True)
    groceries.set_checked(conn, milk, True)
    assert groceries.open_count(conn) == 1
    assert groceries.add(conn, "MILK", BEN, now)["added"] == ["Milk"]
    assert groceries.open_count(conn) == 2
    groceries.set_checked(conn, bread, True)
    assert groceries.clear_checked(conn) == 1
    with pytest.raises(UserError):
        groceries.set_checked(conn, bread, False)
    assert groceries.add(conn, "bread", ANN, now)["added"] == ["bread"]
    with pytest.raises(UserError):
        groceries.add(conn, " , ", ANN, now)


def test_list_view_pages_and_custom_ids_round_trip(conn, now):
    async def run():
        groceries.add(conn, ",".join(f"item{i}" for i in range(45)), ANN, now)
        groceries.set_checked(conn, 1, True)
        db.set_setting(conn, grocery_cog.PAGE_KEY, 9)
        last = grocery_cog.list_view(conn)
        db.set_setting(conn, grocery_cog.PAGE_KEY, 0)
        first = grocery_cog.list_view(conn)
        first, last = ([i for i in view.walk_children() if isinstance(i, ui.GatedButton)] for view in (first, last))
        assert len(first) == 24 and len(last) == 5 + 4
        buttons = [*first, grocery_cog.OpenListButton()]
        ids = [b.item.custom_id for b in buttons]
        assert len(set(ids)) == len(ids)
        for button in buttons:
            cls = type(button)
            match = re.fullmatch(cls.__discord_ui_compiled_template__, button.item.custom_id)
            again = await cls.from_custom_id(None, button.item, match)
            assert again.item.custom_id == button.item.custom_id

    asyncio.run(run())


def test_cogs_load(conn):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        for name in ("meals", "groceries"):
            await bot.load_extension(f"homebase.cogs.{name}")
        assert {c.name for c in bot.tree.get_commands()} == {"meal", "grocery"}
        for command in bot.tree.get_commands():
            command.to_dict(bot.tree)

    asyncio.run(run())
