import pytest

from homebase.core import food, groceries, ingredients, lookup, meals, prefs
from homebase.core.errors import UserError

from .conftest import ANN, BEN


@pytest.mark.parametrize("line,name,count,unit,food,grams", [
    ("1 cup rice", "rice", 1, "cup", "rice", 185), ("2 cups cooked rice", "cooked rice", 2, "cup", "Rice, cooked", 316),
    ("3 large eggs", "large eggs", 3, None, "egg", 150), ("200g spaghetti", "spaghetti", 200, "g", "pasta", 200),
    ("1 onion, chopped", "onion", 1, None, "onion", 110), ("2-3 cloves garlic, minced", "garlic", 2, "clove", "garlic", 6),
    ("½ cup grated parmesan", "parmesan", 0.5, "cup", "parmesan", 50), ("- 1 1/2 lbs boneless, skinless chicken breast, cubed", "skinless chicken breast", 1.5, "lb", "chicken breast", 680),
    ("1 (15 oz) can black beans, drained", "black beans", 1, "can", "black bean", 425), ("14.5-oz can diced tomatoes", "diced tomatoes", 1, "can", "diced tomatoes", 411),
    ("1 stick butter, softened", "butter", 1, "stick", "butter", 113), ("1 bunch of cilantro", "cilantro", 1, "bunch", "cilantro", 80),
    ("1 cup almond milk", "almond milk", 1, "cup", "Almond milk", 244), ("10 fl oz milk", "milk", 10, "floz", "milk", 305),
    ("a pinch of salt", "salt", 1, "pinch", "salt", 0), ("1 lb ground beef (80/20)", "ground beef", 1, "lb", "ground beef", 454),
    ("1 can crushed tomatoes", "crushed tomatoes", 1, "can", "crushed tomatoes", 411), ("1 cup dried apple", "dried apple", 1, "cup", "Apple, dried", 90), ("2 diced tomatoes", "tomatoes", 2, None, "tomato", 246),
    ("1 cup dried black beans", "dried black beans", 1, "cup", "dried black bean", 194), ("1 lb dry pasta", "dry pasta", 1, "lb", "pasta", 454),
    ("1 tsp crushed red pepper", "crushed red pepper", 1, "tsp", "cayenne", 2), ("1 large whole chicken", "large whole chicken", 1, None, "whole chicken", 1000),
    ("1 lb extra-lean ground beef", "extra-lean ground beef", 1, "lb", "lean ground beef", 454), ("1 (8 ounce) container sour cream", "sour cream", 1, "container", "sour cream", 227),
    ("1 cup/240 ml milk", "milk", 1, "cup", "milk", 244), ("2x400g cans chopped tomatoes", "chopped tomatoes", 2, "can", "diced tomatoes", 800),
    ("2 T butter", "butter", 2, "tbsp", "butter", 28), ("a dozen eggs", "eggs", 12, None, "egg", 600), ("half an onion", "onion", 0.5, None, "onion", 55),
    ("Two eggs", "eggs", 2, None, "egg", 100), ("half and half", "half and half", None, None, "Cream, half and half", None), ("five spice powder", "five spice powder", None, None, None, None),
    ("half a dozen eggs", "eggs", 6, None, "egg", 300), ("1 lb dried penne", "dried penne", 1, "lb", "pasta", 454), ("1 cup dried lentils", "dried lentils", 1, "cup", "lentil", 192),
    ("1 cup fresh basil leaves", "fresh basil leaves", 1, "cup", "basil", 24), ("1 whole chicken", "whole chicken", 1, None, "whole chicken", 1000), ("4 C flour", "flour", 4, "cup", "flour", 500)])
def test_a_line_is_read_and_weighed(line, name, count, unit, food, grams):
    item = ingredients.weigh(line)
    assert (item.need.name, item.need.count, item.need.unit, item.food) == (name, count, unit, food) and (item.grams and round(item.grams)) == grams


@pytest.mark.parametrize("line", ["magic dust", "1 packet taco seasoning", "olive oil for frying", "tortillas", "3 scoops of joy", "some rice", "1 can spinach", "1 cup dried papaya leather", "1 cup dry lima beans"])
def test_what_cant_be_weighed_is_left_out(line):
    assert ingredients.weigh(line).macros is None


def test_salt_to_taste_is_nothing():
    assert [ingredients.weigh(line).macros for line in ("Salt", "salt and pepper to taste")] == [(0, 0, 0, 0)] * 2


@pytest.mark.parametrize("line", ["2 cups rice, uncooked", "1 can tuna, in water", "olive oil, extra virgin", "3 eggs, room temperature", "parsley, to garnish", "1 lb ground beef, lean",
                                  "garlic, smashed", "4 chicken thighs, bone-in, skin-on", "2 chicken breasts, cooked and shredded", "1 carrot, peeled and cut into sticks"])
def test_a_note_after_a_comma_is_not_an_ingredient(line):
    assert ingredients.split(line) == [line]


def test_lines_and_commas():
    assert ingredients.split("beef, shredded cheese, fresh basil, salt, eggs") == ["beef", "shredded cheese", "fresh basil", "salt", "eggs"]
    assert ingredients.split("salad, toasted pine nuts, sliced sourdough bread") == ["salad", "toasted pine nuts", "sliced sourdough bread"]
    assert ingredients.split("tortillas, 2 avocados\nlimes x3,") == ["tortillas", "2 avocados", "limes x3"]
    assert ingredients.split("1 onion, chopped, 2 eggs, salt, to taste\n\n2 lb boneless, skinless chicken thighs, cubed") == [
        "1 onion, chopped", "2 eggs", "salt, to taste", "2 lb boneless, skinless chicken thighs, cubed"]


@pytest.mark.parametrize("line", ["", " ", "1", "1/0 cups milk", "9" * 100, "()", ",", "½", "1 cup", "🍕", "x3", "1 (", "\\d+", "0 eggs", "-3 eggs"])
def test_odd_lines_never_break(line):
    item = ingredients.weigh(line)
    assert item.macros is None or min(item.macros) >= 0


def test_every_ingredient_has_its_own_names():
    names = [name for line in ingredients.INGREDIENTS.read_text(encoding="utf-8").splitlines() for name in line.split("|")[0].split(",")]
    assert len(names) > 300
    for name in names:
        assert lookup.words(name) and ingredients.weigh(f"100 g {name}").grams == 100


def test_a_serving_is_a_share_of_the_whole(conn, now):
    recipe = meals.add_recipe(conn, "Rice bowl", "2 cups rice\n4 eggs", "", 4)
    macros, weighed = meals.serving(meals.get_recipe(conn, recipe))
    assert macros == {"calories": 409, "protein": 13, "carbs": 74, "fat": 5}  # 370 g rice and 200 g egg, over 4
    assert [item.grams for item in weighed] == [370, 200]
    meals.eat(conn, ANN, recipe, 2, now)
    assert food.day(conn, ANN, now.date())[0]["calories"] is None  # they don't follow numbers
    prefs.change(conn, ANN, numbers=True)
    meals.eat(conn, ANN, recipe, lookup.how_many("1/2"), now, slot="lunch")
    row = food.day(conn, ANN, now.date())[-1]
    assert (row["what"], row["slot"], row["calories"], row["protein"]) == ("Rice bowl, 0.5 servings", "lunch", 204, 6)
    for count in (0, 21, -1):
        with pytest.raises(UserError):
            meals.eat(conn, ANN, recipe, count, now)
    old = meals.add_recipe(conn, "Old one", "2 eggs")  # saved before servings were asked
    assert set(meals.serving(meals.get_recipe(conn, old))[0].values()) == {None}


def test_typed_numbers_go_when_the_ingredients_change(conn):
    recipe = meals.add_recipe(conn, "Soup", "1 onion", "", 2)
    meals.set_recipe_macros(conn, recipe, calories=100)
    meals.change_recipe(conn, recipe, "Onion soup", "1 onion", "", 2)
    assert meals.serving(meals.get_recipe(conn, recipe)) == ({"calories": 100, "protein": None, "carbs": None, "fat": None}, None)
    meals.change_recipe(conn, recipe, "Onion soup", "2 onions", "", 2)
    assert meals.serving(meals.get_recipe(conn, recipe))[0]["calories"] == 44
    meals.add_recipe(conn, "Pie", "")
    for wrong in (("pie", "", "", 2), ("Soup", "", "", 0), ("Soup", "", "", 51), ("Soup", "x\n" * 26, "", 2), ("Soup", "x" * 101, "", 2), (" ", "", "", 2)):
        with pytest.raises(UserError):
            meals.change_recipe(conn, recipe, *wrong)
    with pytest.raises(UserError):
        meals.set_recipe_macros(conn, recipe, calories=99999)


def test_groceries_keep_what_is_waiting_there(conn, now):
    recipe = meals.add_recipe(conn, "Salsa", "3 tomatoes\n1 tomato, diced\n2 cans corn\n1 cup water\n2 cups rice")
    groceries.add(conn, "Tomato x9, Rice", BEN, now)
    assert meals.to_buy(conn, recipe) == [("tomatoes", "4", True), ("corn", "2 cans", False), ("rice", "", True)]
    assert meals.buy(conn, recipe, ["tomatoes", "corn"], ANN, now) == ["corn"] and meals.buy(conn, recipe, ["corn"], ANN, now) == []
    assert [(i["name"], i["qty"]) for i in groceries.items(conn)] == [("Tomato", "9"), ("Rice", ""), ("corn", "2 cans")]
    groceries.set_checked(conn, 1, True)  # bought and in the cart, and needed again
    assert meals.to_buy(conn, recipe)[0] == ("tomatoes", "4", False)


def test_how_many_to_buy(conn):
    recipe = meals.add_recipe(conn, "All", "2 eggs\n3 eggs\n1 lb ground beef\n8 oz ground beef\n200 g feta\n100 g feta\n1 can diced tomatoes\n1 can crushed tomatoes\n2 tomatoes\n2 cups flour\n1 cup flour\n2 boxes pasta")
    assert [(name, many) for name, many, _ in meals.to_buy(conn, recipe)] == [("eggs", "5"), ("ground beef", ""), ("feta", "300 g"), ("diced tomatoes", "1 can"),
                                                                              ("crushed tomatoes", "1 can"), ("tomatoes", "2"), ("flour", ""), ("pasta", "2 boxes")]


def test_a_removed_recipe_never_lends_its_number(conn):
    first = meals.add_recipe(conn, "Soup", "")
    meals.remove_recipe(conn, first)
    assert meals.add_recipe(conn, "Cake", "") > first


def test_far_too_much_points_at_the_servings(conn, now):
    recipe = meals.add_recipe(conn, "Party lasagna", "2 lb ground beef\n1 lb pasta\n2 lb mozzarella", "", 1)
    with pytest.raises(UserError, match="how many servings the recipe makes"):
        meals.eat(conn, ANN, recipe, 1, now)
