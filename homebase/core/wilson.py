"""Wilson, the household's Maltese: his mood, his treats and his wardrobe.

His moods only go from cosy to delighted. No wording here may suggest he is sad, hungry or let down.
"""
from datetime import date, datetime, timedelta
from pathlib import Path

from dateutil.easter import easter

from . import away, care, clock, db, points
from .errors import UserError

MOODS = (("sleepy", "Napping", 0), ("content", "Content", 20), ("happy", "Happy", 60), ("zoomies", "Zoomies!", 120))
TREAT_COST = 5
TREATS_PER_DAY = 2
TREAT_BOOST = 15
# His own bandanas, one for each season and holiday. Free, and by default he changes with the calendar.
BANDANAS = {
    "winter": "Winter bandana", "newyear": "New Year bandana", "valentines": "Valentine's bandana",
    "stpatricks": "St. Patrick's bandana", "spring": "Spring bandana", "easter": "Easter bandana",
    "summer": "Summer bandana", "july4": "Fourth of July bandana", "fall": "Fall bandana",
    "bandana": "Spiderweb bandana", "halloween": "Halloween bandana", "thanksgiving": "Thanksgiving bandana",
    "christmas": "Christmas bandana",
}
SEASONS = "seasons"  # the wardrobe choice that follows the calendar
OUTFITS = {
    **{code: (name, 0) for code, name in BANDANAS.items()},
    "flowers": ("Flower crown", 100),
    "bowtie": ("Bow tie", 120),
    "beanie": ("Beanie", 150),
    "sweater": ("Cosy sweater", 200),
    "party": ("Party hat", 250),
    "shades": ("Sunglasses", 300),
    "cowboy": ("Cowboy hat", 350),
    "pirate": ("Pirate hat", 400),
    "wizard": ("Wizard hat", 500),
    "crown": ("Crown", 600),
}
ASSETS = Path(__file__).resolve().parent.parent / "assets" / "wilson"

LINES = {
    "chore": (
        "Wilson inspects the result and gives one approving tail wag.",
        "Wilson trots a small victory lap around the room.",
        "Wilson sniffs the tidy spot and declares it acceptable.",
        "Wilson supervised the whole thing from a cushion. Excellent teamwork.",
        "Wilson does a full spin.",
        "Wilson perks up both ears, clearly impressed.",
    ),
    "workout": (
        "Wilson stretches into a perfect play bow, as a cool-down.",
        "Wilson does a full spin in solidarity.",
        "Wilson offers to hold the water bottle, then sits next to it.",
        "Wilson wags so hard his whole back half joins in.",
        "Wilson prances in place. He counts that as cardio.",
        "Wilson watches with the focus of a very small coach.",
    ),
    "meal": (
        "Wilson lifts his nose and gives the kitchen a thoughtful sniff.",
        "Wilson takes up his post by the table, looking very distinguished.",
        "Wilson's tail sweeps the kitchen floor in applause.",
        "Wilson tilts his head, as if asking for the recipe.",
        "Wilson sits very nicely, in case anyone is handing out reviews.",
        "Wilson follows the good smell with great professionalism.",
    ),
    "project": (
        "Wilson sniffs the handiwork and signs off on it.",
        "Wilson trots over to see the progress and sits right in the middle of it.",
        "Wilson tilts his head, then wags. The design is approved.",
        "Wilson carries a toy over to mark the occasion.",
        "Wilson gives the foreman's nod from his favourite spot.",
        "Wilson does a happy little hop beside the finished bit.",
    ),
    "reward": (
        "Wilson does a full spin to celebrate.",
        "Wilson hops twice, very pleased for you.",
        "Wilson rolls onto his back in celebration.",
        "Wilson fetches his favourite toy for the occasion.",
        "Wilson's ears go up and his tail goes round.",
        "Wilson gives a single cheerful boof of congratulations.",
    ),
    "morning": (
        "Wilson yawns, stretches both front paws and reports for duty.",
        "Wilson shakes his fluff into its morning shape.",
        "Wilson pads over, one ear still folded from sleeping.",
        "Wilson greets the day with a slow, luxurious stretch.",
        "Wilson's tail starts wagging before his eyes are fully open.",
        "Wilson takes his seat by the window to check on the neighbourhood.",
    ),
    "recap": (
        "Wilson listens to the weekly report with one ear up.",
        "Wilson rests his chin on the summary. He has reviewed it.",
        "Wilson wags at the chart, especially the tall parts.",
        "Wilson turns three circles and settles in for the highlights.",
        "Wilson thanks the team with a gentle paw.",
        "Wilson closes the week with a contented sigh.",
    ),
    "walk": (
        "Wilson trots home with his tail up and one ear inside out.",
        "Wilson has sniffed every important lamp post. A fine walk.",
        "Wilson comes back with news from the whole block.",
        "Wilson shakes off, very pleased with the route.",
        "Wilson prances through the door like he led the way. He did.",
        "Wilson flops down happily with his tennis ball.",
    ),
    "fed": (
        "Wilson licks his whiskers and gives the bowl a five star review.",
        "Wilson's tail wags the whole way through dinner.",
        "Wilson cleans the bowl with great care.",
        "Wilson does a happy little hop beside his bowl.",
        "Wilson sends his compliments to the chef.",
        "Wilson munches, then checks your face to say thanks.",
    ),
    "groom": (
        "Wilson shows off his freshly fluffed tail.",
        "Wilson's white blaze is looking extra sharp.",
        "Wilson shakes, fluffs up and strikes a pose.",
        "Wilson trots about, fully aware of how handsome he is.",
        "Wilson's long ears have never been silkier.",
        "Wilson does a victory spin in his tidy new fluff.",
    ),
    "treat": (
        "Wilson takes the treat very gently and trots off with it.",
        "Wilson does a full spin, then accepts the treat.",
        "Wilson sits so neatly that he practically sparkles.",
        "Wilson crunches happily and checks the floor for crumbs.",
        "Wilson offers a paw, a little early, and gets the treat anyway.",
        "Wilson's tail becomes a small feathery blur.",
    ),
    "pet": (
        "Wilson leans his whole tiny weight into your hand.",
        "Wilson rolls over to present his belly.",
        "Wilson closes his eyes and lifts his chin for more.",
        "Wilson's tail thumps softly against the couch.",
        "Wilson rests one paw on your wrist, so you stay a while.",
        "Wilson sighs happily and melts into a small black and white puddle.",
    ),
    "sleepy": (
        "Wilson is curled into a neat black and white donut, tail over his nose.",
        "Wilson snoozes with one paw twitching. A fine dream.",
        "Wilson has found the warmest spot and is putting it to good use.",
        "Wilson opens one eye, wags once and drifts off again.",
        "Wilson naps belly-up without a care in the world.",
        "Wilson is tucked into the blankets, fluff and all.",
    ),
    "content": (
        "Wilson lounges with his paws crossed.",
        "Wilson watches the room with a soft, steady wag.",
        "Wilson chews a toy at a leisurely pace.",
        "Wilson rests his chin on a slipper, perfectly settled.",
        "Wilson follows a sunbeam across the floor.",
        "Wilson gives his paw a tidy lick and relaxes.",
    ),
    "happy": (
        "Wilson trots about with his tail held high.",
        "Wilson brings you a toy, just to share the mood.",
        "Wilson does a full spin.",
        "Wilson bounces over, ears flapping.",
        "Wilson wears his biggest open-mouthed grin.",
        "Wilson wiggles from nose to tail.",
    ),
    "zoomies": (
        "Wilson is doing laps around the couch at remarkable speed.",
        "Wilson is a fluffy black and white comet crossing the living room.",
        "Wilson skids round the corner, ears streaming, and goes again.",
        "Wilson has launched into a spin, then another, then another.",
        "Wilson pounces on a toy, flings it and chases it down.",
        "Wilson play-bows, then takes off before anyone can answer.",
    ),
    "night": (
        "Wilson turns three circles and settles in. Goodnight, you two.",
        "Wilson tucks his nose under his tail. Sleep well.",
        "Wilson has claimed the softest spot. Time to get cosy.",
        "Wilson gives one last slow tail wag. Goodnight.",
        "Wilson rests his chin on his tennis ball. Sweet dreams.",
        "Wilson yawns a very big yawn for a small dog. Night night.",
        "Wilson is keeping the blankets warm. Goodnight.",
        "Wilson closes one eye, then the other. See you in the morning.",
    ),
}


def line(kind: str, seed: int) -> str:
    options = LINES[kind]
    return options[seed % len(options)]


def score(conn, today: date) -> int:
    """Recent household earnings, fading over three days, plus today's treats."""
    now, before, earlier = (points.earned(conn, day, day) for day in (today - timedelta(days=i) for i in range(3)))
    treats = conn.execute("SELECT COUNT(*) FROM ledger WHERE category='treat' AND local_date=?", (today.isoformat(),)).fetchone()[0]
    return now + before // 2 + earlier // 4 + TREAT_BOOST * treats


def mood(conn, today: date) -> dict:
    total = score(conn, today)
    if away.household_away(conn, today):
        return {"key": "sleepy", "label": "On vacation", "score": total, "next_label": None, "next_at": None}
    key, label, _ = [m for m in MOODS if total >= m[2] or m[2] == 0][-1]
    upcoming = next((m for m in MOODS if m[2] > total), None)
    return {"key": key, "label": label, "score": total,
            "next_label": upcoming[1] if upcoming else None, "next_at": upcoming[2] if upcoming else None}


def summary(conn, today: date) -> list[str]:
    now = mood(conn, today)
    if now["next_at"] is not None:
        more = now["next_at"] - now["score"]
        tail = f"Next mood: {now['next_label'].rstrip('!')}, {more} point{'' if more == 1 else 's'} away"
    elif now["key"] == "zoomies":
        tail = "Running laps of pure joy"
    else:
        tail = "Enjoying a holiday snooze"
    return [f"🐶 **Wilson: {now['label']}** · {tail}", *care.day_lines(conn, today)]


def give_treat(conn, user_id: int, now: datetime) -> int:
    """Spend points on a treat. Returns which of the person's treats today this was."""
    day = clock.household_day(now).isoformat()
    with db.tx(conn):
        had = conn.execute("SELECT COUNT(*) FROM ledger WHERE user_id=? AND category='treat' AND local_date=?",
                           (user_id, day)).fetchone()[0]
        if had >= TREATS_PER_DAY:
            raise UserError("Wilson has had both of your treats for today. He is delighted with them.")
        points.spend(conn, user_id, TREAT_COST, "treat", f"treat:{user_id}:{day}:{had + 1}", "Treat for Wilson", now)
    return had + 1


def owned(conn) -> list[str]:
    have = {*BANDANAS} | {row[0] for row in conn.execute("SELECT code FROM wilson_items")}
    return [code for code in OUTFITS if code in have]


def _outfit(code: str) -> tuple[str, int]:
    if code not in OUTFITS:
        raise UserError("That isn't in Wilson's wardrobe.")
    return OUTFITS[code]


def buy_outfit(conn, code: str, user_id: int, now: datetime) -> str:
    """Buy an outfit for the household. Returns its name."""
    name, cost = _outfit(code)
    with db.tx(conn):
        if code in owned(conn):
            raise UserError(f"Wilson already has the {name.lower()}.")
        points.spend(conn, user_id, cost, "outfit", f"outfit:{code}", f"{name} for Wilson", now)
        conn.execute("INSERT INTO wilson_items(code,bought_by,bought_on) VALUES(?,?,?)",
                     (code, user_id, clock.household_day(now).isoformat()))
    return name


def wear(conn, code: str | None) -> None:
    """Dress Wilson in something owned, SEASONS to follow the calendar, or nothing with None."""
    if code not in (None, SEASONS):
        name, _ = _outfit(code)
        if code not in owned(conn):
            raise UserError(f"Wilson doesn't have the {name.lower()} yet. It's in /wilson shop.")
    db.set_setting(conn, "wilson:wearing", code or "")


def follows_seasons(conn) -> bool:
    return db.get_setting(conn, "wilson:wearing", SEASONS) == SEASONS


def wearing(conn, today: date) -> str | None:
    return bandana_for(today) if follows_seasons(conn) else db.get_setting(conn, "wilson:wearing") or None


def bandana_for(day: date) -> str:
    """Holidays first, then the season."""
    thanksgiving = date(day.year, 11, 22 + (3 - date(day.year, 11, 22).weekday()) % 7)
    holidays = (
        ("newyear", date(day.year, 1, 1), date(day.year, 1, 5)), ("newyear", date(day.year, 12, 27), date(day.year, 12, 31)),
        ("valentines", date(day.year, 2, 1), date(day.year, 2, 14)),
        ("easter", easter(day.year) - timedelta(days=9), easter(day.year)),
        ("stpatricks", date(day.year, 3, 10), date(day.year, 3, 17)),
        ("july4", date(day.year, 6, 28), date(day.year, 7, 4)),
        ("bandana", date(day.year, 10, 1), date(day.year, 10, 15)), ("halloween", date(day.year, 10, 16), date(day.year, 10, 31)),
        ("thanksgiving", thanksgiving - timedelta(days=13), thanksgiving),
        ("christmas", date(day.year, 12, 1), date(day.year, 12, 26)),
    )
    for code, start, end in holidays:
        if start <= day <= end:
            return code
    return ("winter", "spring", "summer", "fall")[day.month % 12 // 3]


def picture(mood_key: str, outfit: str | None, *, banner: bool = False) -> Path:
    return ASSETS / f"{'banner_' if banner else ''}{mood_key}_{outfit or 'plain'}.png"
