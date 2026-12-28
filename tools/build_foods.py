"""Make homebase/assets/foods.tsv.gz, the list behind the food lookup, from the USDA's free FNDDS foods.

Download "FNDDS" as JSON from https://fdc.nal.usda.gov/download-datasets, unzip it, then:
python tools/build_foods.py surveyDownload.json
One row per food: name | other words to find it by | food group | calories, protein, carbs and fat in 100 g | portion=grams;... | grams of a usual amount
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


def main() -> None:
    foods = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["SurveyFoods"]
    rows = {}
    for made in filter(None, map(row, sorted(foods, key=lambda f: f["foodCode"]))):
        rows.setdefault(made.split("|")[0].casefold(), made)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(gzip.compress("\n".join(rows.values()).encode(), mtime=0))
    print(f"{len(rows)} foods, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
