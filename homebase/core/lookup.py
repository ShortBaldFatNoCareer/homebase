"""Finding a food by name, with what is in it. The list is part of the bot, so what people eat is never sent to anyone.

It comes from the U.S. Department of Agriculture's FoodData Central, which is free to use. `tools/build_foods.py` makes it.
"""
import gzip
import re
from dataclasses import dataclass
from difflib import get_close_matches
from fractions import Fraction
from functools import cache
from pathlib import Path

from .errors import UserError
from .food import MOST

FOODS = Path(__file__).parent.parent / "assets/foods.tsv.gz"
MOST_FOUND, MOST_PORTIONS = 24, 24
MACROS = tuple(MOST)
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
SMALL_WORDS = {"a", "an", "and", "the", "of", "with", "in", "on", "my", "some", "for", "from", "or", "no", "without", "to"}
PLAIN = {"raw", "plain", "fresh", "whole", "cooked", "regular"}  # what someone means when they say nothing
NOT_ASKED = {"no", "without", "free", "diet", "light", "fat", "reduced", "low", "baby", "dry", "powder", "imitation", "substitute"}
HALVES = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅓": " 1/3", "⅔": " 2/3"}


def number(text: str) -> float:
    """1,050 is a thousand and fifty, and 7,5 is seven and a half. A ValueError when it isn't a number."""
    return float(THOUSANDS.sub("", text).replace(",", "."))


@dataclass(frozen=True)
class Portion:
    label: str
    grams: float


@dataclass(frozen=True)
class Food:
    id: int  # its place in the list
    name: str
    words: tuple[str, ...]
    first: tuple[str, ...]  # the words before the first comma
    more: frozenset[str]  # brands and other names it can be found by
    group: str
    macros: tuple[float, ...]  # in 100 g, in the order of MACROS
    portions: tuple[Portion, ...]  # the usual one first

    def inside(self, grams: float) -> dict[str, int]:
        return {macro: round(amount * grams / 100) for macro, amount in zip(MACROS, self.macros)}


def words(text: str) -> tuple[str, ...]:
    """Lower case and without a plural, so that eggs finds egg and berries finds berry."""
    out = []
    for word in re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("’", "")):
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 4 and word.endswith("oes"):
            word = word[:-2]
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return tuple(out)


def _portions(text: str, usual: float) -> tuple[Portion, ...]:
    """The one that weighs what people usually have comes first. Any amount fits in grams or ounces."""
    given = [Portion(label, float(grams)) for label, _, grams in (part.rpartition("=") for part in text.split(";") if part)]
    if usual and all(portion.grams != usual for portion in given):
        given.insert(0, Portion(f"1 usual portion ({usual:g} g)", usual))
    given.sort(key=lambda portion: portion.grams != usual)
    return *given[:MOST_PORTIONS - 2], Portion("1 gram", 1), Portion("1 ounce", 28.35)


@cache
def _foods() -> tuple[Food, ...]:
    out = []
    for number, line in enumerate(gzip.decompress(FOODS.read_bytes()).decode().split("\n")):
        name, more, group, macros, portions, usual = line.split("|")
        out.append(Food(number, name, words(name), words(name.partition(",")[0]), frozenset(words(more)), group, tuple(map(float, macros.split(","))), _portions(portions, float(usual))))
    return tuple(out)


@cache
def _known() -> frozenset[str]:
    return frozenset(word for food in _foods() for word in (*food.words, *food.more))


def get(number: int) -> Food:
    return _foods()[number]


def _spelled(word: str) -> str:
    """The nearest word on the list, for one that nothing on it starts with."""
    if len(word) < 4 or any(known.startswith(word) for known in _known()):
        return word
    return next(iter(get_close_matches(word, _known(), 1, 0.75)), word)


def find(text: str) -> list[Food]:
    """The best matches first: foods with every word, or with the most of them when none has all."""
    asked = [_spelled(word) for word in words(text) if word not in SMALL_WORDS]
    unwanted = set(words(" ".join(re.findall(r"\b(?:no|without)\s+(\w+)", text.lower()))))
    asked = [word for word in asked if word not in unwanted] or asked
    if not asked:
        return []
    scored = []
    for food in _foods():
        score = hits = 0
        for word in asked:
            if word in food.words:
                hits, score = hits + 1, score + 6
            elif any(own.startswith(word) for own in food.words):
                hits, score = hits + 1, score + 4
            elif word in food.more:
                hits, score = hits + 1, score + (6 if len(food.more) < 3 else 2)
        if hits:
            extra = [word for word in food.words if word not in asked and (word not in PLAIN or word == "raw" and food.group not in ("fruit", "veg"))]
            score += 5 * (food.words[0] == asked[0]) + 6 * (food.words[0] == asked[-1]) + 4 * (sorted(food.first) == sorted(asked))
            score -= 20 * any(own.startswith(word) for own in food.words for word in unwanted) + 20 * ("sugar" in unwanted and "sweetened" in extra)
            score -= len(extra) + 3 * len(NOT_ASKED.intersection(extra))
            scored.append((-hits, -score, food.id, food))
    scored.sort()
    return [food for hits, _, _, food in scored if hits == scored[0][0]][:MOST_FOUND]


def exact(text: str) -> Food | None:
    """The best match, when every word of it is in the name as it's typed."""
    asked, found = set(words(text)) - SMALL_WORDS, find(text)
    return found[0] if found and asked <= {*found[0].words, *found[0].more} else None


def how_many(text: str) -> Fraction:
    """1, 1.5, 1,5, 1/2, 1 1/2, 1½ or 1,000."""
    for sign, words in HALVES.items():
        text = text.replace(sign, words)
    try:
        if len(text) > 20 or "e" in text.lower():  # 1e999999 would keep it counting for ages
            raise ValueError
        amount = sum(map(Fraction, THOUSANDS.sub("", text).replace(",", ".").split()))
    except (ValueError, ZeroDivisionError):
        amount = 0
    if not 0 < amount <= 5000:
        raise UserError("How many should be a number, like 2, 1.5 or 1/2.")
    return amount


def amount_text(portion: Portion, count: Fraction) -> str:
    """1 cup, 1.5 × cup or 150 grams."""
    if count == 1:
        return portion.label
    unit, number = portion.label.removeprefix("1 "), f"{float(count):.4g}"
    return f"{number} {unit}s" if unit in ("gram", "ounce") else f"{number} × {unit}"
