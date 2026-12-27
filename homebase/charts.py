"""PNG charts for Discord, dark background, sized to be read on a phone. Plain data in, BytesIO out.

Object-oriented matplotlib only (no pyplot), so rendering is safe off the event loop.
"""
import calendar
from datetime import date, timedelta
from functools import cache
from io import BytesIO

from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties, findfont, get_font
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.textpath import text_to_path
from matplotlib.ticker import FuncFormatter, MaxNLocator

SURFACE, INK, MUTED, GRID = "#1e1f22", "#f2f3f5", "#b5bac1", "#383a40"
# Fixed order, checked with the dataviz palette validator against SURFACE (dark mode).
PALETTE = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
MAX_ROWS = 10
FONT = FontProperties(family="DejaVu Sans")  # comes with matplotlib, so it looks the same everywhere
GLYPHS = {code for code in get_font(findfont(FONT)).get_charmap() if code < 0x2190 and chr(code).isprintable()}  # what it can draw, without its stray emoji


def drawable(value: str) -> str:
    """Only what the font can draw, on one line. Emoji and scripts it lacks would come out as empty boxes."""
    return " ".join("".join(c if ord(c) in GLYPHS else " " if c.isspace() else "" for c in str(value)).split())


def _text(value: str, limit: int = 24) -> str:
    """A label safe to draw: no emoji, no mathtext, not too long."""
    plain = drawable(value).lstrip("_") or "?"  # a leading _ hides a legend entry
    if len(plain) > limit:
        plain = plain[: limit - 1].rstrip() + "…"
    return plain.replace("$", r"\$")


def _figure(title: str):
    fig = Figure(figsize=(8, 4.5), dpi=160, facecolor=SURFACE, layout="constrained")
    ax = fig.add_subplot()
    ax.set_facecolor(SURFACE)
    fig.suptitle(title.replace("$", r"\$"), x=0.02, ha="left", color=INK, fontsize=18, fontweight="bold")
    ax.tick_params(colors=MUTED, labelsize=14, length=0, pad=6)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    return fig, ax


def _value_axis(ax, axis: str = "y", integer: bool = True) -> None:
    ax.grid(axis=axis, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    getattr(ax, f"{axis}axis").set_major_locator(MaxNLocator(5, integer=integer))


def _legend(fig, columns: int) -> None:
    fig.legend(loc="outside lower center", ncols=columns, frameon=False, labelcolor=INK, fontsize=14,
               handlelength=1, handleheight=1, columnspacing=1.5)


def _png(fig) -> BytesIO:
    buffer = BytesIO()
    fig.savefig(buffer, format="png", facecolor=SURFACE)
    buffer.seek(0)
    return buffer


def _empty(title: str, message: str) -> BytesIO:
    fig, ax = _figure(title)
    ax.axis("off")
    ax.text(0.5, 0.5, message, ha="center", va="center", color=MUTED, fontsize=16, transform=ax.transAxes)
    return _png(fig)


def _day(day: date) -> str:
    return f"{day:%b} {day.day}"


def _grouped(ax, series: dict, keys: list, legend_total: str) -> list[str]:
    """One bar per person per key. People are sorted by name so each keeps their colour across charts."""
    names = sorted(series)[: len(PALETTE)]
    width = 0.8 / len(names)
    for index, name in enumerate(names):
        values = [series[name].get(key, 0) for key in keys]
        offsets = [i - 0.4 + width * (index + 0.5) for i in range(len(keys))]
        bars = ax.bar(offsets, values, width, color=PALETTE[index], edgecolor=SURFACE, linewidth=2,
                      label=f"{_text(name, 18)}: {sum(values):,} {legend_total}")
        if len(keys) * len(names) <= 16:
            for label in ax.bar_label(bars, labels=[f"{v:,}" if v else "" for v in values], color=INK,
                                      fontsize=13, padding=2, zorder=4):
                # a patch behind the figure keeps target lines from striking through it
                if label.get_text():
                    label.set_bbox({"facecolor": SURFACE, "edgecolor": "none", "pad": 0.5})
    ax.set_xlim(-0.6, max(len(keys), 3) - 0.4)
    ax.margins(y=0.12)
    return names


def points_by_day(series: dict[str, dict[date, int]]) -> BytesIO:
    title = "Points earned each day"
    days = sorted({day for values in series.values() for day in values})
    if not any(v for values in series.values() for v in values.values()):
        return _empty(title, "No points yet")
    fig, ax = _figure(title)
    _value_axis(ax)
    if len(days) <= 10:
        _grouped(ax, series, days, "pts")
        ax.set_xticks(range(len(days)), [f"{d:%a}\n{d.day}" for d in days])
    else:
        for index, name in enumerate(sorted(series)[: len(PALETTE)]):
            values = [series[name].get(d, 0) for d in days]
            ax.plot(range(len(days)), values, color=PALETTE[index], linewidth=2.5,
                    label=f"{_text(name, 18)}: {sum(values):,} pts")
        ticks = list(range(len(days) - 1, -1, -max(1, len(days) // 5)))[::-1]
        ax.set_xticks(ticks, [_day(days[i]) for i in ticks])
    ax.set_ylim(bottom=min(0, *(v for values in series.values() for v in values.values())))
    _legend(fig, 2)
    return _png(fig)


def workout_minutes(series: dict[str, dict[date, int]], targets: dict[str, int] | None = None) -> BytesIO:
    """series: name -> week start -> minutes. targets: optional name -> minutes per week, drawn as dashed lines."""
    title = "Workout minutes per week"
    weeks = sorted({week for values in series.values() for week in values})
    if not any(v for values in series.values() for v in values.values()):
        return _empty(title, "No workouts logged yet")
    fig, ax = _figure(title)
    _value_axis(ax)
    names = _grouped(ax, series, weeks, "min")
    for index, name in enumerate(names):
        if targets and targets.get(name):
            ax.axhline(targets[name], color=PALETTE[index], linewidth=1.5, linestyle="--")
    step = max(1, -(-len(weeks) // 6))
    ticks = list(range(len(weeks) - 1, -1, -step))[::-1]
    ax.set_xticks(ticks, [_day(weeks[i]) for i in ticks])
    ax.set_xlabel("week starting (dashed line = target)" if targets else "week starting", color=MUTED, fontsize=13)
    _legend(fig, 2)
    return _png(fig)


def bill_spend(data: dict[str, dict[str, int]]) -> BytesIO:
    """data: "YYYY-MM" -> category -> cents."""
    title = "Bills paid per month"
    months = sorted(data)
    totals: dict[str, int] = {}
    for month in months:
        for category, cents in data[month].items():
            totals[category] = totals.get(category, 0) + cents
    totals = {category: cents for category, cents in totals.items() if cents > 0}
    if not totals:
        return _empty(title, "No bills paid yet")
    # The biggest categories get their own colour; the rest fold into Other.
    ranked = sorted((c for c in totals if c != "Other"), key=lambda c: (-totals[c], c))
    shown = sorted(ranked[:6])
    folded = [c for c in totals if c not in shown]
    stacks = [(c, [data[m].get(c, 0) / 100 for m in months]) for c in shown]
    if folded:
        stacks.append(("Other", [sum(data[m].get(c, 0) for c in folded) / 100 for m in months]))

    fig, ax = _figure(title)
    _value_axis(ax, integer=False)
    bottom = [0.0] * len(months)
    for index, (category, values) in enumerate(stacks):
        ax.bar(range(len(months)), values, 0.62, bottom=bottom, color=PALETTE[index], edgecolor=SURFACE,
               linewidth=1.5, label=_text(category, 18))
        bottom = [b + v for b, v in zip(bottom, values)]
    for x, total in enumerate(bottom):
        if total and (len(months) <= 6 or x == len(months) - 1):
            ax.annotate(rf"\${total:,.0f}", (x, total), xytext=(0, 4), textcoords="offset points", ha="center",
                        color=INK, fontsize=13)
    labels = [f"{date.fromisoformat(m + '-01'):%b}" for m in months]
    ax.set_xticks(range(len(months)), labels)
    ax.set_xlim(-0.6, max(len(months), 3) - 0.4)
    ax.margins(y=0.14)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: rf"\${v:,.0f}"))
    _legend(fig, 3)
    return _png(fig)


def weight_trend(points: list[tuple[date, float]], title: str = "Weight over time", label: str = "{:.1f}", note: str = "") -> BytesIO:
    if not points:
        return _empty(title, "No weight entries yet")
    points = sorted(points)
    days, values = [d for d, _ in points], [v for _, v in points]
    fig, ax = _figure(title)
    _value_axis(ax)
    xs = [(d - days[0]).days for d in days]
    ax.plot(xs, values, color=PALETTE[0], linewidth=2.5, marker="o" if len(points) <= 30 else None,
            markersize=8, markeredgecolor=SURFACE, markeredgewidth=1.5)
    low, high = min(values), max(values)
    pad = max((high - low) * 0.2, 2)
    ax.set_ylim(max(0, low - pad), high + pad)
    span = xs[-1]
    if span:
        ax.set_xlim(-span * 0.04, span * 1.1)
        ticks = sorted({round(span * i / 4) for i in range(5)})
    else:
        ax.set_xlim(-1, 1)
        ticks = [0]
    ax.set_xticks(ticks, [_day(date.fromordinal(days[0].toordinal() + t)) for t in ticks])
    ax.annotate(label.format(values[-1]), (xs[-1], values[-1]), xytext=(0, 12), textcoords="offset points",
                ha="center", color=INK, fontsize=15, fontweight="bold")
    if note:
        ax.set_xlabel(note, color=MUTED, fontsize=15, labelpad=8)
    return _png(fig)


def _rows(ax, labels: list[str], values: list[float], notes: list[str], limit: float, track: bool) -> None:
    """Horizontal bars, first row on top, with the figure written after each."""
    ys = range(len(labels))
    if track:
        ax.barh(ys, [limit] * len(labels), 0.6, color=GRID)
    ax.barh(ys, values, 0.6, color=PALETTE[0])
    for y, value, note in zip(ys, values, notes):
        ax.annotate(note, (limit if track else value, y), xytext=(8, 0), textcoords="offset points",
                    va="center", color=INK, fontsize=14)
    ax.set_yticks(list(ys), labels, color=INK)
    ax.set_ylim(max(len(labels), 3) - 0.5, -0.5)
    ax.set_xlim(0, limit * 1.18)
    ax.set_xticks([])
    ax.spines["bottom"].set_visible(False)


def project_progress(rows: list[tuple[str, int, int]]) -> BytesIO:
    """rows: (name, tasks done, tasks total)."""
    title = "Project progress (tasks done)"
    if not rows:
        return _empty(title, "No projects yet")
    if len(rows) > MAX_ROWS:
        title = f"Project progress (first {MAX_ROWS} of {len(rows)})"
    rows = rows[:MAX_ROWS]
    fig, ax = _figure(title)
    _rows(ax, [_text(name) for name, _, _ in rows],
          [min(done / total, 1) if total else 0 for _, done, total in rows],
          [f"{done}/{total}" if total else "no tasks" for _, done, total in rows], 1.0, track=True)
    return _png(fig)


def earnings_mix(data: dict[str, int]) -> BytesIO:
    title = "Where the points came from"
    items = sorted(((k, v) for k, v in data.items() if v > 0), key=lambda kv: (-kv[1], kv[0]))
    if not items:
        return _empty(title, "No points yet")
    if len(items) > MAX_ROWS:
        items = items[: MAX_ROWS - 1] + [("other", sum(v for _, v in items[MAX_ROWS - 1:]))]
    total = sum(v for _, v in items)
    fig, ax = _figure(title)
    _rows(ax, [_text(k.capitalize(), 18) for k, _ in items], [v for _, v in items],
          [f"{v:,} pts ({v / total:.0%})" for _, v in items], max(v for _, v in items) * 1.15, track=False)
    return _png(fig)


# ---- the month, drawn in pixels on a page 1120 wide. A phone shows it about 350 wide, so text needs 28 or more.
PAGE, CELL, PAST, CREAM, SOFT, FAINT = "#1f1a18", "#342c28", "#26201e", "#fbf1e6", "#cdbcab", "#85766b"
KINDS = {"event": (PALETTE[1], "plans"), "bill": (PALETTE[2], "bills"), "away": (PALETTE[6], "away")}
EDGE, COLUMN, ROW, GAP, HEAD, CHIP, NEXT_LINE, TEXT = 14, 156, 178, 8, 146, 48, 35, 29


@cache
def _letter(char: str) -> float:
    return text_to_path.get_text_width_height_descent(char, FONT, ismath=False)[0] * TEXT / FONT.get_size_in_points()


def _fit(text: str, width: float) -> str:
    """As much of the text as fits. An ellipsis would cost two of the few letters there are."""
    for index, char in enumerate(text):
        width -= _letter(char)
        if width < 0:
            return text[:index].rstrip()
    return text


def _wrap(text: str, width: float) -> list[str]:
    """One or two lines, broken between words when there is a choice."""
    first = _fit(text, width)
    if first == text:
        return [text]
    if text[len(first)] != " " and " " in first:
        first = first[: first.rindex(" ")]
    return [first, _fit(text[len(first):].strip(), width)]


def month(title: str, first: date, weeks: int, today: date, items: dict[date, list[tuple[str, str]]]) -> BytesIO:
    """`weeks` rows of days from the Sunday `first`. items: day -> [(kind, title)], what matters most first."""
    width, height = 2 * EDGE + 7 * COLUMN, HEAD + weeks * ROW + EDGE
    fig = Figure(figsize=(width / 72, height / 72), dpi=72, facecolor=PAGE)  # at 72 dpi a point is a pixel
    ax = fig.add_axes((0, 0, 1, 1))
    ax.axis("off")
    ax.set(xlim=(0, width), ylim=(height, 0))

    def write(x, y, text, size=TEXT, color=CREAM, **look):
        ax.text(x, y + 0.36 * size, text, fontproperties=FONT, fontsize=size, color=color, va="baseline", parse_math=False, **look)

    def box(x, y, wide, tall, corner, **look):
        ax.add_patch(FancyBboxPatch((x, y), wide, tall, boxstyle=f"round,pad=0,rounding_size={corner}", **{"linewidth": 0, **look}))

    accent = KINDS["event"][0]
    write(EDGE + 6, 46, title, 48, weight="bold")
    shown = {kind for rows in items.values() for kind, _ in rows}
    right = width - EDGE - 6
    for kind in [k for k in reversed(KINDS) if k in shown and shown != {"event"}]:  # with plans alone there is nothing to tell apart
        colour, label = KINDS[kind]
        write(right, 48, label, color=SOFT, ha="right")
        right -= sum(map(_letter, label)) + 22
        ax.plot(right, 48, "o", color=colour, markersize=20)
        right -= 38
    for column in range(7):
        write(EDGE + (column + 0.5) * COLUMN, 114, calendar.day_abbr[(column - 1) % 7], color=SOFT, ha="center")

    for number in range(weeks * 7):
        day, rows = first + timedelta(days=number), items.get(first + timedelta(days=number), [])
        left, top, inner = EDGE + number % 7 * COLUMN + GAP / 2, HEAD + number // 7 * ROW, COLUMN - GAP
        past = day < today
        ink, fade = (FAINT, 0.35) if past else (CREAM, 1)
        box(left, top, inner, ROW - GAP, 14, facecolor=PAST if past else CELL)
        chips = [row for row in rows if row[0] != "away"]
        label = f"{day:%b} {day.day}" if day.day == 1 and len(chips) < 3 else str(day.day)  # "+2" needs the room
        if day == today:
            box(left, top, inner, ROW - GAP, 14, facecolor="none", edgecolor=accent, linewidth=5)
            box(left + 8, top + 8, 20 + 23 * len(label), 40, 18, facecolor=accent)
        write(left + 17, top + 29, label, 32, PAGE if day == today else ink, weight="bold")
        if len(chips) > 2:
            write(left + inner - 12, top + 29, f"+{len(chips) - 2}", color=FAINT if past else SOFT, ha="right")
        y = top + 54
        for kind, name in chips[:2]:
            colour, room = KINDS[kind][0], inner - 21
            text = drawable(name) or kind.capitalize()
            lines = _wrap(text, room) if len(chips) == 1 else [_fit(text, room)]
            tall = CHIP + NEXT_LINE * (len(lines) - 1)
            box(left + 5, y, inner - 10, tall, 8, facecolor=colour, alpha=0.3 * fade)
            box(left + 5, y, 6, tall, 3, facecolor=colour, alpha=fade)
            for index, line in enumerate(lines):
                write(left + 16, y + CHIP / 2 + index * NEXT_LINE, line, color=ink)
            y += tall + 5
        if len(chips) < len(rows):  # time away is one band along the bottom of its days
            ax.add_patch(Rectangle((left - GAP / 2, top + ROW - GAP - 11), COLUMN, 7, facecolor=KINDS["away"][0], alpha=fade))
    buffer = BytesIO()
    fig.savefig(buffer, format="png", facecolor=PAGE)
    buffer.seek(0)
    return buffer


# ---- workouts and food
MEASURES = {  # what the points of exercise_trend are: (how the latest is written, a line under it)
    "lb": ("{:g} lb", "the heaviest each day, in pounds"), "reps": ("{:g}", "the most reps in one set each day"),
    "sec": ("{:g}s", "the longest set each day, in seconds"), "min": ("{:g} min", "the longest each day, in minutes")}


def exercise_trend(name: str, unit: str, points: list[tuple[date, float]]) -> BytesIO:
    title = drawable(name)[:36].strip() or "Exercise"
    return weight_trend(points, title, *MEASURES[unit]) if points else _empty(title, "Not logged yet")


def food_week(days: dict[date, dict[str, bool]]) -> BytesIO:
    """days: day -> food group -> whether it was in something that day. One colour, because no group is better than another."""
    title = "What you had, last seven days"
    if not any(had for groups in days.values() for had in groups.values()):
        return _empty(title, "No food groups ticked yet")
    fig, ax = _figure(title)
    names = list(next(iter(days.values())))
    for x, groups in enumerate(days.values()):
        for y, had in enumerate(groups.values()):
            ax.plot(x, y, "o", markersize=26 if had else 8, color=PALETTE[0] if had else GRID, markeredgewidth=0)
    ax.set_xticks(range(len(days)), [f"{day:%a}\n{day.day}" for day in days], fontsize=17)
    ax.set_yticks(range(len(names)), [_text(name) for name in names], color=INK, fontsize=17)
    ax.set(xlim=(-0.5, len(days) - 0.5), ylim=(len(names) - 0.5, -0.5))
    ax.spines["bottom"].set_visible(False)
    return _png(fig)


def macro_week(days: dict[date, dict[str, int | None]], targets: dict[str, int]) -> BytesIO:
    """days: day -> macro -> how much, or None when nothing with that number was written down. A target is a thin line, and passing it looks the same."""
    title = "Calories and macros, last seven days"
    if not any(value is not None for macros in days.values() for value in macros.values()):
        return _empty(title, "No numbers written down yet")
    names = list(next(iter(days.values())))
    fig = Figure(figsize=(8, 6.4), dpi=160, facecolor=SURFACE, layout="constrained")
    fig.suptitle(title, x=0.02, ha="left", color=INK, fontsize=18, fontweight="bold")
    for index, (ax, name) in enumerate(zip(fig.subplots(2, 2).flat, names)):
        values, target = [macros[name] or 0 for macros in days.values()], targets.get(name)
        most = max(*values, target or 0, 1)
        ax.set_facecolor(SURFACE)
        ax.bar(range(len(values)), values, width=0.62, color=PALETTE[index])
        for x, (value, macros) in enumerate(zip(values, days.values())):
            if macros[name] is not None:
                ax.text(x, value + most * 0.03, f"{value:,}", ha="center", color=INK, fontsize=11, bbox={"facecolor": SURFACE, "edgecolor": "none", "pad": 1})
        if target:
            ax.axhline(target, color=MUTED, linewidth=1.2, linestyle="--", zorder=0)
        ax.set_title(name.capitalize() + ("" if name == "calories" else ", g") + (f" (your target: {target:,})" if target else ""),
                     loc="left", color=INK, fontsize=14)
        ax.set_xticks(range(len(days)), [f"{day:%a}"[:2] for day in days])
        ax.set(yticks=[], ylim=(0, most * 1.18), xlim=(-0.5, len(days) - 0.5))
        ax.tick_params(colors=MUTED, labelsize=13, length=0, pad=4)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
    return _png(fig)
