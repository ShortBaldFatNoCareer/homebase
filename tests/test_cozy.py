from datetime import timedelta

from homebase.core import evening, events, meals

from .conftest import ANN


def test_surprise_order_is_never_cooked_then_longest_ago(conn, now):
    old, recent, never = (meals.add_recipe(conn, n, "") for n in ("Old", "Recent", "Never"))
    for recipe, back in ((old, 9), (recent, 1)):
        meal = meals.plan(conn, now.date() - timedelta(days=back), "dinner", "", recipe)
        meals.cook(conn, meal, ANN, now)
    assert [r["id"] for r in meals.suggestions(conn)] == [never, old, recent]


def test_countdowns_skip_today_tomorrow_and_far_off(conn, now):
    today = now.date()
    for title, days in (("Today", 0), ("Tomorrow", 1), ("Soon", 2), ("Year", 365), ("Far", 366)):
        events.add(conn, title, today + timedelta(days=days), today, countdown=True)
    events.add(conn, "Plain", today + timedelta(days=5), today)
    assert events.countdowns(conn, today) == [(2, "Soon"), (365, "Year")]


def test_tuck_in_is_silent_on_an_empty_day_and_when_away(conn, now):
    today = now.date()
    assert evening.lines(conn, today) == []
    meals.plan(conn, today + timedelta(days=1), "dinner", "Soup")
    assert evening.lines(conn, today) == ["🍽️ Tomorrow's dinner: Soup"]
    conn.execute("INSERT INTO away(user_id,start,end) VALUES(NULL,?,?)", (today.isoformat(), today.isoformat()))
    assert evening.lines(conn, today) == []
