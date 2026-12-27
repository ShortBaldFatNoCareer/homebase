"""PNG charts for Discord, dark background, sized to be read on a phone. Plain data in, BytesIO out.

Object-oriented matplotlib only (no pyplot), so rendering is safe off the event loop.
"""
from datetime import date
from io import BytesIO

from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

SURFACE, INK, MUTED, GRID = "#1e1f22", "#f2f3f5", "#b5bac1", "#383a40"
# Fixed order, checked with the dataviz palette validator against SURFACE (dark mode).
PALETTE = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
MAX_ROWS = 10


def _text(value: str, limit: int = 24) -> str:
    """A label safe to draw: no emoji (the font lacks them), no mathtext, not too long."""
    plain = "".join(c for c in str(value) if ord(c) < 0x2190 or 0x3000 <= ord(c) < 0xD800)
    plain = " ".join(plain.split()).lstrip("_") or "?"  # a leading _ hides a legend entry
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


def weight_trend(points: list[tuple[date, float]]) -> BytesIO:
    title = "Weight over time"
    if not points:
        return _empty(title, "No weight entries yet")
    points = sorted(points)
    days, values = [d for d, _ in points], [v for _, v in points]
    fig, ax = _figure(title)
    _value_axis(ax, integer=False)
    xs = [(d - days[0]).days for d in days]
    ax.plot(xs, values, color=PALETTE[0], linewidth=2.5, marker="o" if len(points) <= 30 else None,
            markersize=8, markeredgecolor=SURFACE, markeredgewidth=1.5)
    low, high = min(values), max(values)
    pad = max((high - low) * 0.2, 2)
    ax.set_ylim(low - pad, high + pad)
    span = xs[-1]
    if span:
        ax.set_xlim(-span * 0.04, span * 1.1)
        ticks = sorted({round(span * i / 4) for i in range(5)})
    else:
        ax.set_xlim(-1, 1)
        ticks = [0]
    ax.set_xticks(ticks, [_day(date.fromordinal(days[0].toordinal() + t)) for t in ticks])
    ax.annotate(f"{values[-1]:.1f}", (xs[-1], values[-1]), xytext=(0, 12), textcoords="offset points",
                ha="center", color=INK, fontsize=15, fontweight="bold")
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
