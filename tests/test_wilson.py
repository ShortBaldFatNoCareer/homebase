import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from homebase.bot import COGS, HomebaseBot
from homebase.config import Config
from homebase.core import points, wilson
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def give(conn, now, amount, user_id=ANN, ref="g"):
    points.earn(conn, user_id, amount, "chore", f"{ref}:{user_id}", "", now)


def test_score_fades_over_three_days_and_ignores_undone(conn, now):
    for back, amount in enumerate((10, 21, 43, 500)):
        give(conn, now - timedelta(days=back), amount, ref=f"d{back}")
    give(conn, now, 5, BEN)
    assert wilson.score(conn, now.date()) == 15 + 10 + 10
    points.reverse(conn, f"d0:{ANN}", "undo", now)
    assert wilson.score(conn, now.date()) == 25


@pytest.mark.parametrize("earned,key,next_at", [
    (0, "sleepy", 20), (19, "sleepy", 20), (20, "content", 60), (60, "happy", 120), (120, "zoomies", None)])
def test_mood_thresholds(conn, now, earned, key, next_at):
    if earned:
        give(conn, now, earned)
    mood = wilson.mood(conn, now.date())
    assert (mood["key"], mood["next_at"]) == (key, next_at)


def test_summary_and_vacation(conn, now):
    give(conn, now, 86)
    assert wilson.summary(conn, now.date()) == ["🐶 **Wilson: Happy** · 34 more points today for Zoomies!", "Not logged yet today"]
    day = now.date().isoformat()
    conn.execute("INSERT INTO away(user_id,start,end) VALUES(NULL,?,?)", (day, day))
    mood = wilson.mood(conn, now.date())
    assert (mood["key"], mood["label"], mood["next_at"]) == ("sleepy", "On vacation", None)
    assert "On vacation" in wilson.summary(conn, now.date())[0]


def test_treats_cost_points_boost_and_stop_at_two(conn, now):
    with pytest.raises(UserError):
        wilson.give_treat(conn, ANN, now)
    give(conn, now, 20)
    assert [wilson.give_treat(conn, ANN, now) for _ in range(2)] == [1, 2]
    with pytest.raises(UserError):
        wilson.give_treat(conn, ANN, now)
    assert points.balance(conn, ANN) == 10 and points.xp(conn, ANN) == 20
    assert wilson.score(conn, now.date()) == 20 + 30
    # still the same household day before 03:00, a new one after
    with pytest.raises(UserError):
        wilson.give_treat(conn, ANN, now + timedelta(hours=8))
    assert wilson.give_treat(conn, ANN, now + timedelta(hours=10)) == 1


def test_outfits_are_household_owned_and_worn_one_at_a_time(conn, now):
    with pytest.raises(UserError):
        wilson.buy_outfit(conn, "halloween", ANN, now)
    assert wilson.owned(conn) == ["bandana"] and wilson.wearing(conn) == "bandana"
    give(conn, now, 500)
    give(conn, now, 500, BEN)
    with pytest.raises(UserError):
        wilson.wear(conn, "halloween")
    wilson.buy_outfit(conn, "halloween", ANN, now)
    with pytest.raises(UserError):
        wilson.buy_outfit(conn, "halloween", BEN, now)
    with pytest.raises(UserError):
        wilson.buy_outfit(conn, "cape", BEN, now)
    assert points.balance(conn, ANN) == 420 and points.balance(conn, BEN) == 500
    wilson.buy_outfit(conn, "bowtie", BEN, now)
    wilson.wear(conn, "halloween")
    wilson.wear(conn, "bowtie")
    assert wilson.wearing(conn) == "bowtie" and wilson.owned(conn) == ["bandana", "halloween", "bowtie"]
    wilson.wear(conn, None)
    assert wilson.wearing(conn) is None


def test_lines_and_pictures_are_complete():
    kinds = {"chore", "workout", "meal", "project", "reward", "morning", "recap", "treat", "pet", "walk", "fed", "groom", "night",
             *(key for key, _, _ in wilson.MOODS)}
    assert set(wilson.LINES) == kinds
    for kind, options in wilson.LINES.items():
        assert len(set(options)) >= 6
        assert wilson.line(kind, 1) == wilson.line(kind, 1 + len(options))
    for key, _, _ in wilson.MOODS:
        for outfit in (None, *wilson.OUTFITS):
            assert wilson.picture(key, outfit).is_file(), (key, outfit)


def test_cog_loads_embed_and_buttons_round_trip(conn):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        await bot.load_extension("homebase.cogs.wilson")
        cog = bot.extensions["homebase.cogs.wilson"]
        for button in (cog.TreatButton(), cog.PetButton(), cog.WilsonButton(), cog.FedButton(), cog.UndoCareButton(7)):
            template = type(button).__discord_ui_compiled_template__
            match = template.fullmatch(button.item.custom_id)
            again = await type(button).from_custom_id(None, button.item, match)
            assert again.item.custom_id == button.item.custom_id
        assert {c.name for c in bot.tree.get_command("wilson").commands} == {"see", "treat", "pet", "shop", "fed", "walked", "groomed"}
        assert len(cog.ShopView(conn).pick.options) == len(wilson.OUTFITS) + 1
        embed, file = cog.wilson_embed(bot)
        assert embed.image.url == "attachment://wilson.png" and file.filename == "wilson.png"
        file.close()

    asyncio.run(run())
    assert "wilson" in COGS
