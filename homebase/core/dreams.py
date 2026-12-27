"""Wilson's dreams. After a good day at home he dreams of a place and wakes up with a small find.

One row per night, and rows are only ever added: undoing a chore later never takes a dream away.
"""
import random
from datetime import date
from pathlib import Path
from typing import NamedTuple

from . import away, db, points

PER_PERSON = 20
ASSETS = Path(__file__).resolve().parent.parent / "assets" / "dreams"


class Place(NamedTuple):
    name: str
    line: str
    finds: tuple[tuple[str, str], ...]  # (emoji, name). dreams.find is a position in here, so only ever add to the end


PLACES = {
    "beach": Place("The beach", "Wilson raced the little waves along the beach and won every time.", (
        ("🐚", "Spiral shell"), ("🪨", "Perfectly round pebble"), ("🪶", "Gull feather"), ("🍾", "Message in a bottle"))),
    "woods": Place("The woods", "Wilson followed a winding path through the woods and sniffed every single tree.", (
        ("🪵", "The perfect stick"), ("🌰", "Shiny chestnut"), ("🍂", "Extra crinkly leaf"), ("🌿", "Curly fern"))),
    "mountain": Place("The mountain", "Wilson trotted all the way up the mountain and felt very tall.", (
        ("🔔", "Little goat bell"), ("💎", "Sparkly crystal"), ("❄️", "Snowflake that never melts"), ("🚩", "Summit flag"))),
    "moon": Place("The moon", "Wilson crossed the moon in big slow hops, ears floating behind him.", (
        ("🧀", "Crumb of moon cheese"), ("🚀", "Toy rocket"), ("⭐", "Pocket star"), ("☄️", "Tuft of comet tail"))),
    "lighthouse": Place("The lighthouse", "Wilson climbed the lighthouse stairs and helped the light go round.", (
        ("🔑", "Keeper's brass key"), ("🔭", "Folding telescope"), ("🧭", "Pocket compass"), ("⚓", "Tiny anchor"))),
    "orchard": Place("The orchard", "Wilson dozed in the orchard until an apple rolled over to say hello.", (
        ("🍎", "Rosy apple"), ("🍐", "Golden pear"), ("🍯", "Jar of honey"), ("🧺", "Little basket"))),
    "campfire": Place("The campfire", "Wilson picked the cosiest blanket by the campfire and watched the sparks dance.", (
        ("☕", "Tin mug"), ("🏮", "Glowing lantern"), ("🧦", "Toasty sock"), ("🎶", "Campfire song"))),
    "meadow": Place("The meadow", "Wilson bounded through the meadow with a butterfly for company.", (
        ("🌼", "Daisy chain"), ("🍀", "Four-leaf clover"), ("🪁", "Red kite"), ("🐞", "Lucky ladybird"))),
    "market": Place("The market", "Wilson said hello at every stall in the market and got a wave from each one.", (
        ("🎈", "Yellow balloon"), ("🪙", "Lucky coin"), ("🥐", "Warm croissant"), ("🎀", "Silk ribbon"))),
    "clouds": Place("The clouds", "Wilson hopped across the clouds and napped on the softest one.", (
        ("☁️", "Tuft of cloud"), ("🌈", "Scrap of rainbow"), ("💧", "Silver raindrop"), ("🎐", "Wind chime"))),
}
TOTAL = sum(len(place.finds) for place in PLACES.values())


def picture(code: str) -> Path:
    return ASSETS / f"{code}.png"


def target(conn, day: date) -> int | None:
    """Household points that earn a dream that night. None when nobody is home."""
    return PER_PERSON * sum(not away.is_away(conn, m["user_id"], day) for m in db.members(conn)) or None


def progress(conn, day: date) -> int:
    return points.earned(conn, day, day) - points.earned(conn, day, day, category="bonus")


def line(conn, today: date) -> str | None:
    """How tonight is looking, for the dashboard."""
    goal, have = target(conn, today), progress(conn, today)
    if goal is None:
        return None
    if have >= goal:
        return "🌙 Wilson has earned a lovely dream for tonight"
    filled = 10 * have // goal
    return f"🌙 To a good dream tonight: {have} of {goal} pts\n{'▰' * filled}{'▱' * (10 - filled)}"


def found(conn) -> dict[str, set[int]]:
    """Finds so far by place, without the places he hasn't dreamt of yet."""
    rows = conn.execute("SELECT DISTINCT place, find FROM dreams").fetchall()
    return {code: finds for code in PLACES if (finds := {row["find"] for row in rows if row["place"] == code})}


def settle(conn, day: date) -> None:
    """Write the dream for `day` if it met its target. Safe to repeat. Only for a day that is over, never today."""
    goal = target(conn, day)
    if goal is None or progress(conn, day) < goal:
        return
    chance = random.Random(day.toordinal())
    with db.tx(conn):
        have = found(conn)
        last = conn.execute("SELECT place FROM dreams ORDER BY day DESC LIMIT 1").fetchone()
        fewest = min(len(have.get(code, ())) for code in PLACES)
        least = [code for code in PLACES if len(have.get(code, ())) == fewest]
        place = chance.choice([code for code in least if last is None or code != last["place"]] or least)
        every = range(len(PLACES[place].finds))
        find = chance.choice([i for i in every if i not in have.get(place, ())] or every)
        conn.execute("INSERT OR IGNORE INTO dreams(day,place,find) VALUES(?,?,?)", (day.isoformat(), place, find))


def untold(conn):
    """The newest dream the morning post hasn't told yet, or None."""
    return conn.execute("SELECT * FROM dreams WHERE shown=0 ORDER BY day DESC LIMIT 1").fetchone()


def mark_told(conn, day: str) -> None:
    """That dream has been posted. Older ones that missed their morning go straight to the scrapbook."""
    with db.tx(conn):
        conn.execute("UPDATE dreams SET shown=1 WHERE day<=?", (day,))
