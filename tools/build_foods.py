"""Make homebase/assets/foods.tsv.gz, the list behind the food lookup, from the USDA's free FNDDS foods.

Download "FNDDS" and "SR Legacy" as JSON from https://fdc.nal.usda.gov/download-datasets, unzip them, then:
python tools/build_foods.py surveyDownload.json FoodData_Central_sr_legacy_food_json_2018-04.json
One row per food: name | other words to find it by | food group | calories, protein, carbs and fat in 100 g | portion=grams;... | grams of a usual amount
And homebase/assets/ingredients.tsv, what recipes are made of, from tools/ingredients.txt: names | the same four in 100 g | grams of a cup, a spoon, one...
"""
import gzip
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).parent.parent / "homebase/assets/foods.tsv.gz"
SKIP = re.compile(r"formula|baby|human milk", re.I)  # of the USDA's categories
FISH = re.compile(r"^Fish, (?=anchovy|bass|carp|catfish|cod|croaker|eel|flounder|haddock|halibut|herring|mackerel|mullet|perch|pike|pompano|salmon|sardine|shark|snapper"
                  r"|swordfish|tilapia|trout|tuna|whiting)")
GROUPS = {"1": "dairy", "2": "protein", "3": "protein", "4": "protein", "5": "grain", "6": "fruit", "7": "veg"}  # a food code's first digit
NUTRIENTS = ("208", "203", "205", "204")
USUAL = "Quantity not specified"


def plain(text: str) -> str:
    """Without the notes that surveyors leave: not further specified, not specified as to. Salmon and tofu go by those names."""
    text = FISH.sub("", text).replace("Soybean curd", "Tofu")
    text = re.sub(r",? ?\bNS as to [^,;)]*|,? ?\(?\bNFS\b\)?", "", text)
    text = " ".join(text.replace("|", " ").split()).strip(" ,;")
    return text[:1].upper() + text[1:]


def row(food: dict) -> str | None:
    if SKIP.search(food["wweiaFoodCategory"]["wweiaFoodCategoryDescription"]):
        return None
    held = {n["nutrient"]["number"]: n.get("amount") for n in food["foodNutrients"]}
    if any(held.get(number) is None for number in NUTRIENTS):
        return None
    portions, usual = {}, 0
    for portion in sorted(food["foodPortions"], key=lambda p: p["sequenceNumber"]):
        grams, label = portion["gramWeight"], portion["portionDescription"]
        if label == USUAL:
            usual = grams
        elif grams and not label.startswith("Guideline"):
            portions.setdefault(re.sub(r"[=;]", ",", plain(label)), grams)
    also = " ".join(a["value"] for a in food["foodAttributes"] if a.get("foodAttributeType", {}).get("name") == "Additional Description")
    return "|".join((plain(food["description"]), " ".join(also.replace("|", " ").split()), GROUPS.get(food["foodCode"][0], ""),
                     ",".join(f"{held[number]:g}" for number in NUTRIENTS), ";".join(f"{label}={grams:g}" for label, grams in portions.items()),
                     f"{usual:g}"))


def measures(portions: list[dict]) -> dict[str, float]:
    """Grams of a cup, a tablespoon and a teaspoon. A cup is the chopped or shredded one when there are more."""
    out = {}
    for unit, names in (("cup", ("cup",)), ("tbsp", ("tbsp", "tablespoon")), ("tsp", ("tsp", "teaspoon"))):
        fits = [p for p in portions if p.get("modifier", "").lower().startswith(names) and not re.search("melted|pureed|whipped|serving|puffed", p["modifier"])]
        fits.sort(key=lambda p: not re.search("chopped|shredded|diced|pieces", p["modifier"]))
        if fits:
            out[unit] = round(fits[0]["gramWeight"] / fits[0]["amount"], 2)
    return out


def ingredients(foods: list[dict]) -> list[str]:
    by_number, out = {str(food["ndbNumber"]): food for food in foods}, []
    for line in (Path(__file__).parent / "ingredients.txt").read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            number, names, *more = (part.strip() for part in line.split("|"))
            food = by_number[number]
            held = {n["nutrient"]["number"]: n.get("amount") for n in food["foodNutrients"]}
            by_hand = {unit: float(grams) for unit, _, grams in (part.strip().partition("=") for text in more for part in text.split(","))}
            grams = measures(food["foodPortions"]) | by_hand
            out.append("|".join((names, ",".join(f"{held[n]:g}" for n in NUTRIENTS), ";".join(f"{unit}={g:g}" for unit, g in grams.items()))))
    return out


def main() -> None:
    foods = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["SurveyFoods"]
    rows = {}
    for made in filter(None, map(row, sorted(foods, key=lambda f: f["foodCode"]))):
        rows.setdefault(made.split("|")[0].casefold(), made)
    OUT.write_bytes(gzip.compress("\n".join(rows.values()).encode(), mtime=0))
    made = ingredients(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["SRLegacyFoods"])
    OUT.with_name("ingredients.tsv").write_text("\n".join(made), encoding="utf-8")
    print(f"{len(rows)} foods, {len(made)} ingredients")


if __name__ == "__main__":
    main()
