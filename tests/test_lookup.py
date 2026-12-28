from fractions import Fraction

import pytest

from homebase.core import food, lookup
from homebase.core.errors import UserError


@pytest.mark.parametrize("asked,first", [
    ("egg", "Egg, whole, cooked"), ("Eggs", "Egg, whole, cooked"), ("banana", "Banana, raw"), ("strawberries", "Strawberries, raw"),
    ("white rice", "Rice, white, cooked"), ("salmon", "Salmon"), ("ground beef", "Beef, ground"), ("a glass of milk", "Milk"),
    ("chiken brest", "Chicken breast, skin eaten"), ("Big Mac", "Big Mac (McDonalds)"), ("diet coke", "Soft drink, cola, diet"),
    ("greek yogurt", "Yogurt, Greek"), ("black coffee", "Coffee"),
    ("coke", "Soft drink, cola"), ("tofu", "Tofu"), ("fish sticks", "Fish, stick")])
def test_the_likely_food_comes_first(asked, first):
    found = lookup.find(asked)
    assert found[0].name == first and len(found) <= 24 and lookup.get(found[0].id) is found[0]


def test_without_something_is_understood():
    assert not any("sugar" in item.name or "sweetened" in item.name for item in lookup.find("coffee no sugar")[:3])


@pytest.mark.parametrize("text,value", [("1,050", 1050), ("7,5", 7.5), ("12.5", 12.5), ("1,234,567", 1234567), ("200", 200)])
def test_commas_in_a_number(text, value):
    assert lookup.number(text) == value


@pytest.mark.parametrize("asked", ["", "  ", "a", "with the", "🍕", "寿司", "zzzqqq", "x" * 80, "%_*"])
def test_nothing_like_it_is_an_empty_answer(asked):
    assert lookup.find(asked) == []


def test_an_amount_is_worked_out_from_100_grams():
    banana = lookup.find("banana")[0]
    assert (banana.portions[0], banana.group) == (lookup.Portion("1 banana", 126), "fruit")
    assert banana.inside(126) == {"calories": 122, "protein": 1, "carbs": 29, "fat": 0}
    assert banana.inside(0.1) == dict.fromkeys(food.MOST, 0)


def test_every_food_fits_on_a_menu():
    foods = lookup._foods()
    assert len(foods) > 5000
    for item in foods:
        labels = [portion.label for portion in item.portions]
        assert item.name and item.group in ("", *food.GROUPS) and len(item.macros) == 4 and min(item.macros) >= 0
        assert 3 <= len(labels) <= 25 and all(labels) and all(portion.grams > 0 for portion in item.portions)
    assert not any("NFS" in item.name or "infant" in item.name.lower() for item in foods)


@pytest.mark.parametrize("text,count", [("1", 1), (" 2 ", 2), ("1.5", 1.5), ("1,5", 1.5), ("1/2", 0.5), ("1 1/2", 1.5), ("1½", 1.5), ("½", 0.5), ("150", 150), ("1,000", 1000)])
def test_how_many(text, count):
    assert lookup.how_many(text) == count


@pytest.mark.parametrize("text", ["", "x", "0", "-1", "1/0", "nan", "inf", "1e99999999", "5001", "two", "1 -1", "9" * 30])
def test_how_many_needs_a_sensible_number(text):
    with pytest.raises(UserError):
        lookup.how_many(text)


def test_an_amount_reads_well():
    cup, gram = lookup.Portion("1 cup", 240), lookup.Portion("1 gram", 1)
    assert [lookup.amount_text(cup, Fraction(1)), lookup.amount_text(cup, Fraction(3, 2)), lookup.amount_text(gram, Fraction(150))] == [
        "1 cup", "1.5 × cup", "150 grams"]
