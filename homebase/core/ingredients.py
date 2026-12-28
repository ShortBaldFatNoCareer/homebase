"""Reading a recipe's ingredients, and working out what is in them.

A raw ingredient comes from a short list of what recipes are made of (`tools/ingredients.txt`), and anything else from the foods in `lookup`.
What can't be read or weighed is left out and said, never guessed.
"""
import re
from dataclasses import dataclass
from functools import cache

from . import lookup
from .errors import UserError

INGREDIENTS = lookup.FOODS.with_name("ingredients.tsv")
MASS = {"g": 1, "gram": 1, "kg": 1000, "kilo": 1000, "oz": 28.35, "ounce": 28.35, "lb": 453.6, "pound": 453.6}
VOLUME = {"cup": 1, "tbsp": 1 / 16, "tablespoon": 1 / 16, "tsp": 1 / 48, "teaspoon": 1 / 48, "ml": 1 / 236.6, "l": 1000 / 236.6, "liter": 1000 / 236.6,
          "litre": 1000 / 236.6, "pint": 2, "quart": 4, "floz": 1 / 8}  # in cups
A_LITTLE = {"pinch": 0.3, "dash": 0.5}  # in grams
PACKS = {"can": "can", "tin": "can", "jar": "jar", "package": "package", "pack": "package", "pkg": "package", "packet": "packet", "envelope": "envelope", "box": "box",
         "bag": "bag", "carton": "carton", "bottle": "bottle", "block": "block", "stick": "stick", "bunch": "bunch", "head": "head", "container": "container", "tub": "container"}
PIECES = {"slice", "strip", "clove", "stalk", "rib", "ear", "cob", "spear", "leaf", "breast", "thigh", "fillet", "chop", "piece", "link", "patty", "sheet", "ball", "crown"}
UNITS = {*MASS, *VOLUME, *A_LITTLE, *PACKS, *PIECES}
# words about how it is cut or bought, which change neither what it is nor what's in it
PREPARED = set("chopped diced minced sliced shredded grated peeled crushed drained rinsed melted softened divided beaten cubed halved quartered trimmed thawed "
               "crumbled packed sifted toasted cut juiced zested seeded pitted cored torn mashed finely roughly coarsely thinly freshly lightly optional".split())
KIND = PREPARED | set("fresh large small medium big ripe boneless skinless organic extra virgin lean unsalted salted low sodium canned frozen raw uncooked cold warm hot "
                      "whole plain good quality pure".split())
SIZES = set("large small medium big extra fresh organic".split())
_ASIDE = KIND | set("skin bone on off in and or room temperature cooked smashed preferably".split())  # after a comma, these are about what came before it
_NUMBERS = {word: str(number) for number, word in enumerate("half one two three four five six seven eight nine ten eleven twelve".split())} | {"half": "1/2"}
_DRIED = set("parsley cilantro coriander dill mint rosemary sage bay chive basil pasta spaghetti penne macaroni noodle lentil split".split())  # the same thing, dried or not
_NUMBER = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?\s?[½¼¾⅓⅔]?|[½¼¾⅓⅔])"
_START = re.compile(rf"(?:(?P<count>{_NUMBER})(?:\s*(?:-|–|to)\s*{_NUMBER})?|(?P<one>an?)\b)\s*(?:x\s*(?=[\d(\s]))?(?P<rest>.*)", re.IGNORECASE)
_END = re.compile(r"(?P<rest>.+?)\s+x\s*(?P<count>\d+)", re.IGNORECASE)
_SIZE = re.compile(r"\(?\s*(\d+(?:\.\d+)?)[\s-]*(g|oz|ounces?|lb)\.?\s*\)?\s+(?=(?:can|tin|jar|pack|package|pkg|box|bag|block|carton|bottle|container|tub)s?\b)", re.IGNORECASE)


@dataclass(frozen=True)
class Need:
    """One line of a recipe, like 1 cup rice."""
    line: str
    name: str  # what to buy
    count: float | None  # None is some of it, like salt to taste
    unit: str | None  # None counts the things themselves
    each: float | None = None  # grams of one, when the line says how big a can is


def split(text: str) -> list[str]:
    """One for each line or comma, but not at the comma in "1 onion, chopped"."""
    out = []
    for line in text.splitlines():
        part_of = False
        for part in line.split(","):
            words = re.findall(r"[a-z]+", part.lower())
            if part_of and out[-1] and not set(lookup.words(re.sub(r"[\d/½¼¾⅓⅔.]+", " ", out[-1]))) - KIND - UNITS:  # 2 lb boneless, skinless chicken
                out[-1] += ", " + " ".join(part.split())
            elif part_of and words and (set(words) <= _ASIDE and not re.search(r"\d", part) or words[0] in ("to", "in", "for", "plus", "at", "or") or
                                        words[0] in PREPARED and re.match(r"[\s\w-]*? (?:into|with|and|or|for|in|to|on)\b", part)):
                out[-1] += ", " + " ".join(part.split())
            elif part.strip():
                out.append(" ".join(part.split()))
                part_of = True
    return out


def _unit(word: str) -> str | None:
    word = "tbsp" if word == "T" else word.lower().rstrip(".")
    for typed in (word, word.removesuffix("s"), word.removesuffix("es"), {"leaves": "leaf", "tbs": "tbsp", "c": "cup", "patties": "patty"}.get(word, "")):
        if typed in UNITS:
            return typed
    return None


def read(line: str) -> Need:
    text, each = re.sub(r"^\s*[-•*–]\s*", "", line), None
    text = re.sub(r"^(?:half a|1/2) dozen\b", "6", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:(half) (?:an? )?|(\w+) )(?!(?:and|spice|cheese|layer|bean|grain|up)\b|&)(?=\S)", lambda m: f"{_NUMBERS[word]} " if (word := (m[1] or m[2]).lower()) in _NUMBERS else m[0], text, flags=re.IGNORECASE)
    text = re.sub(r"^(an?|1) dozen\b", "12", text, flags=re.IGNORECASE)
    if _SIZE.match(text):  # 14.5-oz can diced tomatoes
        text = f"1 {text}"
    if match := _START.fullmatch(text) or _END.fullmatch(text):
        try:
            count, rest = 1.0 if match.groupdict().get("one") else float(lookup.how_many(match["count"])), match["rest"]
        except UserError:
            count, rest = None, text
    else:
        count, rest = None, text
    if count is not None:
        if size := _SIZE.match(rest):
            each, rest = float(size[1]) * MASS[_unit(size[2])], rest[size.end():]
        rest = re.sub(r"^(?:fl\.?|fluid)\s+(?:oz|ounces?)\b\.?", "floz", rest, flags=re.IGNORECASE)
        rest = re.sub(r"^([a-z]+)\s*/\s*\d+\s?(?:g|ml)\b", r"\1", rest, flags=re.IGNORECASE)  # 1 cup/240 ml milk
    word, _, after = rest.partition(" ")
    unit = _unit(word) if count is not None else None
    if unit and after.strip():
        rest = re.sub(r"^of\s+", "", after.strip(), flags=re.IGNORECASE)
    else:
        unit = None
    pieces = re.sub(r"\([^)]*\)", " ", rest).split(",")
    name = next((piece for piece in pieces if set(lookup.words(piece)) - KIND), pieces[0])
    name = re.sub(r"\s+to taste\b.*", "", name, flags=re.IGNORECASE)
    if unit and frozenset(lookup.words(name)) in _known():  # a can of diced tomatoes is a thing of its own
        return Need(line, name.strip(), count, unit, each)
    kept = [w for w in name.split() if w.lower() not in PREPARED]
    return Need(line, " ".join(kept) or name.strip() or line, count, unit, each)


@cache
def _known() -> dict[frozenset, tuple[str, tuple[float, ...], dict[str, float]]]:
    """By the words of each name an ingredient goes by: (its first name, macros in 100 g, grams of a cup, a can, one...)."""
    out = {}
    for line in INGREDIENTS.read_text(encoding="utf-8").splitlines():
        names, macros, grams = line.split("|")
        sizes = {unit: float(weight) for unit, _, weight in (part.partition("=") for part in grams.split(";") if part)}
        for name in names.split(","):
            out.setdefault(frozenset(lookup.words(name)), (names.partition(",")[0], tuple(map(float, macros.split(","))), sizes))
    return out


def _sizes(food: lookup.Food) -> dict[str, float]:
    """The cups and pieces of a food that isn't on the short list."""
    out = {}
    for portion in food.portions:
        for unit, starts in (("cup", "1 cup"), ("tbsp", "1 tablespoon"), ("tsp", "1 teaspoon"), ("slice", "1 medium slice"), ("slice", "1 slice"), ("can", "1 can")):
            if portion.label.startswith(starts):
                out.setdefault(unit, portion.grams)
        named = lookup.words(portion.label)
        if named[:1] == ("1",) and (named[1:2] in (("medium",), (food.words[0],))):
            out.setdefault("each", portion.grams)
    return out


def _find(name: str) -> tuple[str, tuple[float, ...], dict[str, float]] | None:
    asked = lookup.words(name)
    loose = KIND | {"ground", "leaf"} | ({"dried"} if _DRIED & {*asked} else set()) | ({"dry"} if "bean" not in asked else set())
    for words in (asked, [w for w in asked if w not in SIZES], [w for w in asked if w not in KIND], [w for w in asked if w not in loose]):
        if found := _known().get(frozenset(words)):
            return found
    food = lookup.exact(name)
    return food and (food.name, food.macros, _sizes(food))


def _grams(need: Need, sizes: dict[str, float]) -> float | None:
    unit = need.unit
    if need.each:
        return need.count * need.each
    if unit is None:
        weight = sizes.get("each")
    elif unit in MASS or unit in A_LITTLE:
        weight = MASS.get(unit) or A_LITTLE[unit]
    elif unit in VOLUME:
        cup = sizes.get("cup") or sizes.get("tbsp", 0) * 16 or sizes.get("tsp", 0) * 48
        spoon = {"tbsp": "tbsp", "tablespoon": "tbsp", "tsp": "tsp", "teaspoon": "tsp"}.get(unit)
        weight = sizes.get(spoon) or cup * VOLUME[unit]
    else:
        weight = sizes.get(PACKS.get(unit, unit))
    return need.count * weight if weight else None


@dataclass(frozen=True)
class Weighed:
    need: Need
    food: str | None  # what it was read as
    grams: float | None
    macros: tuple[float, ...] | None  # None is left out of the total


def weigh(line: str) -> Weighed:
    need = read(line)
    found = _find(need.name)
    if need.count is None:  # some salt is nothing, and some oil is a question
        nothing = "taste" in line.lower() or found is not None and found[1][0] == 0
        return Weighed(need, found and found[0], None, (0.0,) * 4 if nothing else None)
    if found is None:
        return Weighed(need, None, None, None)
    name, macros, sizes = found
    grams = _grams(need, sizes)
    return Weighed(need, name, grams, tuple(amount * grams / 100 for amount in macros) if grams else None)


def per_serving(weighed: list[Weighed], servings: int) -> dict[str, int | None]:
    """All of them None while nothing could be weighed."""
    known = [item.macros for item in weighed if item.macros is not None]
    return {macro: round(sum(macros[i] for macros in known) / servings) if known else None for i, macro in enumerate(lookup.MACROS)}
