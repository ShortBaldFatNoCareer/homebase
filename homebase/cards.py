"""Warm picture cards for Discord. Plain data in, PNG BytesIO out, and a matching `<card>_alt` sentence for screen readers.

A page is 1120 wide and a phone shows it about 350 wide, so text is never smaller than 28.
"""
from functools import cache
from io import BytesIO
from pathlib import Path

from matplotlib.font_manager import findfont, get_font
from PIL import Image, ImageDraw, ImageFont

from .charts import CELL, CREAM, FONT, PAGE, SOFT, drawable
from .core.achievements import ACHIEVEMENTS

ASSETS = Path(__file__).parent / "assets"
WIDTH, EDGE = 1120, 48
ACCENT, TRACK, LINE = "#e76624", "#3b322e", "#f7b267"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
STATES = {"done": "active", "planned": "planned", "rest": "rest", "away": "away", "next": "still to come", "quiet": "quiet"}  # day state -> how alt text says it. "none" is left out
FOODS = {"vegetables": "Vegetables", "fruit": "Fruit", "protein": "Protein", "grains": "Grains", "dairy": "Dairy"}
TAG_LEVELS = (1, 3, 5, 10, 15, 25)  # the level at which each collar tag in assets/levels starts
FREDOKA, FALLBACK = str(ASSETS / "fonts" / "Fredoka-SemiBold.ttf"), findfont(FONT)
LETTERS = frozenset(get_font(FREDOKA).get_charmap())


@cache
def _font(size: int, path: str) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _pick(text: str, size: int) -> ImageFont.FreeTypeFont:
    """Fredoka, or the plainer font for names it has no letters for."""
    return _font(size, FREDOKA if all(ord(c) in LETTERS for c in text) else FALLBACK)


def _fit(text: str, size: int, width: float, instead: str = "?") -> str:
    """What people typed, on one line and no wider than `width`, or `instead` when no font here can draw any of it."""
    text = drawable(text) or instead
    font = _pick(text, size)
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


class _Card:
    """Shapes are drawn at twice the size, which smooths their edges. Pictures and words go on top at the final size."""

    def __init__(self, height: int, background: str = PAGE):
        self.shapes = Image.new("RGB", (WIDTH * 2, height * 2), background)
        self.pen = ImageDraw.Draw(self.shapes)
        self.above = []

    def box(self, x, y, wide, tall, corner, color) -> None:
        self.pen.rounded_rectangle([round(v * 2) for v in (x, y, x + wide, y + tall)], round(corner * 2), fill=color)

    def bar(self, x, y, wide, tall, share: float) -> None:
        self.box(x, y, wide, tall, tall / 2, TRACK)
        if share > 0:
            self.box(x, y, max(tall, wide * min(share, 1)), tall, tall / 2, ACCENT)

    def text(self, x, y, text, size, color=CREAM, anchor="ls") -> float:
        """`y` is the baseline. Returns the width."""
        font = _pick(text, size)
        self.above.append(lambda page: ImageDraw.Draw(page).text((x, y), text, color, font, anchor))
        return font.getlength(text)

    def art(self, name: str, x, y, size, *, opacity: float = 1) -> None:
        """A picture from assets, centred on (x, y) and at most `size` across."""
        def paste(page):
            with Image.open(ASSETS / f"{name}.png") as file:
                art = file.convert("RGBA")
            scale = size / max(art.size)
            art = art.resize((round(art.width * scale), round(art.height * scale)), Image.LANCZOS)
            mask = art.getchannel("A").point(lambda a: round(a * opacity))
            page.paste(art, (round(x - art.width / 2), round(y - art.height / 2)), mask)
        self.above.append(paste)

    def png(self) -> BytesIO:
        page = self.shapes.reduce(2)
        for put in self.above:
            put(page)
        buffer = BytesIO()
        page.save(buffer, "PNG")
        buffer.seek(0)
        return buffer


def _week_dots(card: _Card, y: float, days: list[str], today: int | None = None) -> None:
    step = (WIDTH - 2 * EDGE) / 7
    for index, (name, state) in enumerate(zip(DAYS, days)):
        x = EDGE + step * (index + 0.5)
        card.art(f"cards/day_{state}", x, y, 104)
        card.text(x, y + 98, name, 32, CREAM if index == today else SOFT, "ms")


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def _days_alt(days: list[str]) -> str:
    named = [(says, [name for name, state in zip(DAYS, days) if state == key]) for key, says in STATES.items()]
    return "Days: " + ("; ".join(f"{says} {', '.join(names)}" for says, names in named if names) or "nothing yet") + "."


# ---- the household's week
def week(title: str, toward: int, target: int | None, days: list[str], counts: list[tuple[str, str, int]], usual: int | None = None) -> BytesIO:
    """`days` holds seven STATES from Monday. `counts` is (emoji picture, word for one, number)."""
    counts = [c for c in counts if c[2]][:4]
    card = _Card(596 + 106 * ((len(counts) + 1) // 2) + (24 if counts else 0))
    card.text(EDGE, 84, _fit(title, 44, 640), 44, SOFT)
    met = target is not None and toward >= target > 0
    wide = card.text(EDGE, 212, f"{toward:,}", 136)
    card.text(EDGE + wide + 22, 212, "points together", 44, SOFT)
    card.art("cards/cheer" if met else "cards/happy", 960, 178, 300)
    if target:
        card.bar(EDGE, 256, 720, 52, toward / target)
        usual_line = f" Your usual week is {usual:,}." if usual else ""
        card.text(EDGE, 358, "We made our goal!" if met else f"Goal: {target:,}.{usual_line}", 36, CREAM if met else SOFT)
    else:
        card.text(EDGE, 300, "Time away, so no goal this week.", 36, SOFT)
    _week_dots(card, 460, days)
    for index, (icon, word, number) in enumerate(counts):
        step = (WIDTH - 2 * EDGE + 16) / 2
        x, y = EDGE + step * (index % 2), 598 + 106 * (index // 2)
        card.box(x, y, step - 16, 90, 28, CELL)
        card.art(f"emoji/{icon}", x + 56, y + 45, 62)
        card.text(x + 104, y + 58, _fit(_plural(number, word), 38, step - 136), 38)
    return card.png()


def week_alt(title: str, toward: int, target: int | None, days: list[str], counts: list[tuple[str, str, int]], usual: int | None = None) -> str:
    goal = "no goal this week" if not target else f"goal {target:,}" + (", reached" if toward >= target else f", your usual week is {usual:,}" if usual else "")
    did = ", ".join(_plural(number, word) for _, word, number in [c for c in counts if c[2]][:4])
    return f"{title}: {toward:,} points together, {goal}. {_days_alt(days)}" + (f" {did}." if did else "")


# ---- one person's progress, for their eyes
def me(name: str, level: int, into: int, size: int, balance: int, days: list[str], streak: int, badges: list[str],
       upcoming: tuple[str, str, int, int] | None = None) -> BytesIO:
    """`badges` are earned codes. `upcoming` is the next badge: (code, title, done, needed)."""
    rows = [badges[i:i + 7] for i in range(0, len(badges), 7)]
    top = 588 + (156 if upcoming else 0)
    card = _Card(top + 150 * len(rows) + 20)
    tag = sum(level >= start for start in TAG_LEVELS)
    card.art(f"levels/{max(tag, 1)}", 158, 162, 230)
    card.text(300, 184, f"Level {level}", 96)
    card.bar(300, 218, 772, 44, into / size)
    card.text(300, 312, f"{into:,} of {size:,} points to level {level + 1}", 36, SOFT)
    card.art("emoji/treat_coin", 1040, 74, 64)
    wide = card.text(996, 88, f"{balance:,}", 44, anchor="rs")
    card.text(300, 88, _fit(name, 44, 660 - wide, "You"), 44, SOFT)
    _week_dots(card, 410, days)
    if streak > 2:
        card.art("emoji/flame", 76, 554, 52)
        card.text(114, 566, f"Best streak: {streak} days", 34, SOFT)
    if upcoming:
        code, title, done, needed = upcoming
        card.box(EDGE, 592, WIDTH - 2 * EDGE, 136, 32, CELL)
        card.art(f"badges/{code}", EDGE + 74, 660, 112, opacity=0.55)
        card.text(EDGE + 150, 646, _fit(f"Next badge: {title}", 36, 660), 36)
        card.bar(EDGE + 150, 670, 640, 30, done / needed)
        card.text(WIDTH - EDGE - 30, 698, f"{done:,} of {needed:,}", 36, SOFT, "rs")
    for row, codes in enumerate(rows):
        for index, code in enumerate(codes):
            card.art(f"badges/{code}", EDGE + 73 + index * 146, top + 75 + row * 150, 134)
    return card.png()


def me_alt(name: str, level: int, into: int, size: int, balance: int, days: list[str], streak: int, badges: list[str],
           upcoming: tuple[str, str, int, int] | None = None) -> str:
    out = f"{name}: level {level}, {into:,} of {size:,} points to level {level + 1}, {balance:,} to spend. {_days_alt(days)}"
    if streak > 2:
        out += f" Best streak: {streak} days."
    if badges:
        out += f" Badges: {', '.join(drawable(ACHIEVEMENTS[code][0]) for code in badges)}."
    return out + (f" Next badge: {upcoming[1]}, {upcoming[2]:,} of {upcoming[3]:,}." if upcoming else "")


# ---- the shared goal, as a walk over the hills
def _trail(share: float) -> tuple[float, float]:
    """Where he is on the page after `share` of the way."""
    x = 140 + 720 * share
    return x, 500 - 56 * share + 26 * (1 - 2 * abs(share * 3 % 2 - 1))


def goal(name: str, total: int, target: int, reward: str | None = None) -> BytesIO:
    """`reward` is a picture from assets/rewards that waits at the end."""
    card = _Card(600)
    share = min(max(total / target, 0), 1)
    card.art("cards/trail", WIDTH / 2, 300, WIDTH)
    card.text(EDGE, 86, _fit(name, 52, WIDTH - 2 * EDGE, "Our goal"), 52)
    card.text(EDGE, 140, "We made it!" if share == 1 else f"{total:,} of {target:,} points", 40, "#f3dfd2")
    steps = 14
    for step in range(steps + 1):
        x, y = _trail(step / steps)
        card.art("cards/step", x, y + 20, 40, opacity=1 if step / steps <= share else 0.3)
    card.art(f"rewards/{reward}" if reward else "emoji/star", 1020, 420, 130)
    x, y = _trail(share)
    card.art("cards/cheer" if share == 1 else "cards/walk", x, y - 86, 230)
    return card.png()


def goal_alt(name: str, total: int, target: int, reward: str | None = None) -> str:
    return f"Wilson walking to our goal, {name[:200]}: {total:,} of {target:,} points" + (", reached." if total >= target else ".")


# ---- a week of training, each person only against their own plan
def workouts(title: str, today: int, rows: list[dict]) -> BytesIO:
    """`today` counts from Monday as 0. Each row has name, days (7 STATES, or "none"), done, target and maybe next."""
    card = _Card(150 + 350 * len(rows))
    card.text(EDGE, 84, _fit(title, 44, 800), 44, SOFT)
    card.art("emoji/workout", 1010, 72, 96)
    for index, row in enumerate(rows):
        top = 128 + 350 * index
        card.box(EDGE - 20, top, WIDTH - 2 * EDGE + 40, 330, 36, CELL)
        wide = card.text(WIDTH - EDGE - 16, top + 60, f"{row['done']} of {_plural(row['target'], 'day')}", 38, SOFT, "rs")
        card.text(EDGE + 16, top + 60, _fit(row["name"], 44, 920 - wide, f"Person {index + 1}"), 44)
        _week_dots(card, top + 142, row["days"], today)
        if drawable(row.get("next") or ""):
            card.text(EDGE + 16, top + 300, _fit(f"Next: {row['next']}", 36, 980), 36, SOFT)
    return card.png()


def workouts_alt(title: str, today: int, rows: list[dict]) -> str:
    return f"{title}. " + " ".join(
        f"{row['name']}: {row['done']} of {_plural(row['target'], 'day')}. {_days_alt(row['days'])}" + (f" Next: {row['next']}." if row.get("next") else "") for row in rows)[:900]


# ---- what one person ate in a week, for their eyes. It shows variety and never a score.
def food(title: str, days: list[dict]) -> BytesIO:
    """Seven days from Monday, each with groups (from FOODS), water (glasses) and meals (how many)."""
    card = _Card(850)
    card.text(EDGE, 84, _fit(title, 44, 700), 44, SOFT)
    card.art("cards/rest", 968, 96, 190)
    left, step = 318, 107
    for column, name in enumerate(DAYS):
        card.text(left + step * column + 53, 214, name, 32, SOFT, "ms")
    for index, (code, label) in enumerate(FOODS.items()):
        y = 278 + 92 * index
        card.box(EDGE - 20, y - 41, WIDTH - 2 * EDGE + 40, 82, 26, CELL)
        card.text(EDGE + 6, y + 13, label, 36)
        for column, day in enumerate(days):
            had = code in day["groups"]
            card.art(f"emoji/{code}" if had else "cards/day_none", left + step * column + 53, y, 64)
    for y, icon, key in ((750, "dinner", "meals"), (812, "water", "water")):
        card.art(f"emoji/{icon}", EDGE + 24, y - 12, 48)
        card.text(EDGE + 62, y, key.capitalize(), 36, SOFT)
        for column, day in enumerate(days):
            if day[key]:
                card.text(left + step * column + 53, y, str(day[key]), 38, anchor="ms")
    return card.png()


def food_alt(title: str, days: list[dict]) -> str:
    said = [f"{label} on {', '.join(names)}" for code, label in FOODS.items() if (names := [n for n, day in zip(DAYS, days) if code in day["groups"]])]
    said += [f"{key.capitalize()}: {', '.join(counts)}" for key in ("meals", "water") if (counts := [f"{n} {day[key]}" for n, day in zip(DAYS, days) if day[key]])]
    return f"{title}. {'. '.join(said) or 'Nothing yet'}."


# ---- a month of bills
def _largest(rows: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Largest first, with the small ones folded into one."""
    rows = sorted((r for r in rows if r[1] > 0), key=lambda r: -r[1])
    return rows if len(rows) <= 7 else [*rows[:6], ("Everything else", sum(cents for _, cents in rows[6:]))]


def bills(title: str, rows: list[tuple[str, int]]) -> BytesIO:
    """`rows` is (category, cents)."""
    rows = _largest(rows)
    card = _Card(270 + 104 * max(len(rows), 1))
    card.text(EDGE, 84, _fit(title, 44, 700), 44, SOFT)
    card.text(EDGE, 200, _money(sum(cents for _, cents in rows)), 112)
    card.art("emoji/bill", 990, 128, 150)
    if not rows:
        card.text(EDGE, 300, "Nothing paid yet this month.", 40, SOFT)
    for index, (category, cents) in enumerate(rows):
        y = 262 + 104 * index
        card.text(EDGE, y + 32, _fit(category, 38, 700, "Other"), 38)
        card.text(WIDTH - EDGE, y + 32, _money(cents), 38, anchor="rs")
        card.bar(EDGE, y + 50, WIDTH - 2 * EDGE, 26, cents / max(cents for _, cents in rows))
    return card.png()


def _money(cents: int) -> str:
    return f"${cents / 100:,.2f}".removesuffix(".00")


def bills_alt(title: str, rows: list[tuple[str, int]]) -> str:
    rows = _largest(rows)
    listed = ", ".join(f"{category} {_money(cents)}" for category, cents in rows)
    return f"{title}: {_money(sum(cents for _, cents in rows))} paid. {listed}".rstrip() + ("." if listed else "")
