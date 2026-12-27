import re
from pathlib import Path

import pytest
from PIL import Image

from homebase import cards
from homebase.core.achievements import ACHIEVEMENTS

LONG = "Extraordinarily long name 🐶 for $5 " + "x" * 120
MIXED = ["done", "done", "quiet", "done", "away", "done", "next"]
NEXT = ["next"] * 7
EMPTY_DAY = {"groups": set(), "water": 0, "meals": 0}
FULL_DAY = {"groups": set(cards.FOODS), "water": 14, "meals": 9}
CASES = [
    (cards.week, ("Dec 21 to 27", 312, 400, MIXED, [("broom", "chore", 12), ("workout", "workout", 0), ("heart", "thank-you", 1)], 280)),
    (cards.week, (LONG, 1_234_567, 400, ["done"] * 7, [("broom", LONG, 10**6)] * 4, None)),
    (cards.week, ("", 0, None, ["away"] * 7, [], None)),
    (cards.me, ("Ann", 7, 35, 100, 240, MIXED, 12, ["first_chore", "goal"], ("workouts50", "50 workouts", 22, 50))),
    (cards.me, (LONG, 1000, 0, 100, 10**7, NEXT, 0, list(ACHIEVEMENTS), None)),
    (cards.me, ("Мария", 1, 99, 100, 0, NEXT, 0, [], ("goal", LONG, 0, 1))),
    (cards.me, ("🐶", 1, 0, 100, -5, NEXT, 0, [], None)),
    (cards.goal, ("Lake $5", 0, 800)),
    (cards.goal, (LONG, 900, 800, "trip")),
    (cards.bills, ("December", [("Rent", 150000), ("Refund", -5), (LONG, 1)])),
    (cards.bills, ("December", [(f"kind {i}", 10**i) for i in range(12)])),
    (cards.bills, ("January", [])),
    (cards.workouts, ("This week", 3, [{"name": LONG, "days": ["none", "rest", "planned", *MIXED[:4]], "done": 2, "target": 3, "next": LONG}])),
    (cards.workouts, ("This week", 0, [{"name": n, "days": ["none"] * 7, "done": 0, "target": 3} for n in ("Ann", "Ben")])),
    (cards.food, (LONG, [FULL_DAY, *[EMPTY_DAY] * 6])),
]


@pytest.mark.parametrize("card,args", CASES)
def test_draws_whatever_people_type(card, args):
    png = card(*args)
    with Image.open(png) as page:
        assert page.format == "PNG" and page.width == cards.WIDTH
    assert len(png.getvalue()) < 500_000


@pytest.mark.parametrize("text", ["", "Ann", LONG, "🐶🐶", "Мария" * 40, "ワンワン" * 30, "two\nlines"])
def test_words_stay_inside_their_space(text):
    fitted = cards._fit(text, 44, 300)
    assert cards._pick(fitted, 44).getlength(fitted) <= 300 and "\n" not in fitted


@pytest.fixture
def written(monkeypatch):
    """Every word that went on the cards."""
    words = []
    real = cards._Card.text
    monkeypatch.setattr(cards._Card, "text", lambda self, x, y, text, *rest, **look: words.append(text) or real(self, x, y, text, *rest, **look))
    return words


@pytest.mark.parametrize("many", [1, 2, 3, 4])
def test_counts_are_never_cut_short(written, many):
    counts = [("broom", "chore", 123), ("workout", "workout", 100), ("heart", "thank-you", 120), ("dinner", "dinner", 14)][:many]
    cards.week("Dec 21 to 27", 312, 400, MIXED, counts)
    assert {f"{n} {word}s" for _, word, n in counts} <= set(written)


def test_names_no_font_can_draw_get_a_stand_in(written):
    cards.me("ゆき", 1, 0, 100, 0, NEXT, 0, [])
    cards.goal("🏖️", 5, 10)
    cards.bills("December", [("電気", 100)])
    cards.workouts("This week", 0, [{"name": n, "days": NEXT, "done": 0, "target": 3} for n in ("ゆき", "🐶")])
    assert {"You", "Our goal", "Other", "Person 1", "Person 2"} <= set(written)


def test_the_longest_bill_bar_is_the_largest_amount(monkeypatch):
    shares = []
    monkeypatch.setattr(cards._Card, "bar", lambda self, x, y, wide, tall, share: shares.append(share))
    cards.bills("December", [(f"kind {i}", 10_000) for i in range(14)])
    assert shares == [1 / 8] * 6 + [1]


def test_every_picture_a_card_names_is_there():
    source = Path(cards.__file__).read_text()
    names = {f"cards/day_{state}" for state in [*cards.STATES, "none"]} | {f"emoji/{food}" for food in cards.FOODS}
    names |= {f"badges/{code}" for code in ACHIEVEMENTS} | {f"levels/{n + 1}" for n in range(len(cards.TAG_LEVELS))}
    names |= set(re.findall(r'"((?:cards|emoji)/\w+)"', source))
    assert [n for n in sorted(names) if not (cards.ASSETS / f"{n}.png").exists()] == []


def test_alt_text_says_the_same_facts():
    said = cards.week_alt("Dec 21 to 27", 312, 400, MIXED, [("broom", "chore", 1), ("workout", "workout", 0)], 280)
    assert said == ("Dec 21 to 27: 312 points together, goal 400, your usual week is 280. "
                    "Days: active Mon, Tue, Thu, Sat; away Fri; still to come Sun; quiet Wed. 1 chore.")
    assert "no goal this week" in cards.week_alt("x", 0, None, ["away"] * 7, [])
    said = cards.workouts_alt("This week", 0, [{"name": "Ann", "days": ["none"] * 7, "done": 0, "target": 3}])
    assert said == "This week. Ann: 0 of 3 days. Days: nothing yet."
    said = cards.me_alt("Ann", 7, 35, 100, 240, MIXED, 12, ["goal"], ("workouts50", "50 workouts", 22, 50))
    assert said.endswith("Best streak: 12 days. Badges: Goal reached. Next badge: 50 workouts, 22 of 50.")
    said = cards.food_alt("My food", [{"groups": {"fruit"}, "water": 6, "meals": 2}, *[EMPTY_DAY] * 6])
    assert said == "My food. Fruit on Mon. Meals: Mon 2. Water: Mon 6."
    assert "$12.50" in cards.bills_alt("December", [("Power", 1250)])


@pytest.mark.parametrize("card,args", CASES)
def test_alt_text_fits_what_discord_allows(card, args):
    assert 0 < len(getattr(cards, f"{card.__name__}_alt")(*args)) <= 1024
