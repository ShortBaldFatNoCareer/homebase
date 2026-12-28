"""Workout plans. A plan is a piece of text people can read and change, and it's parsed when needed.

Which day is next follows from the newest workout logged from the plan, so undoing one or changing the plan needs nothing extra.
"""
import itertools
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import away, clock, db, fitness, prefs
from .errors import UserError

_EDGES = " :,-–•|"
UNITS = {"reps": (100, ""), "sec": (600, "s"), "min": (300, " min")}  # the most in one set, and how it's written
SET_MINUTES = {"reps": 2.5, "sec": 1.5}  # with the rest after it
MOST_DAYS, MOST_EXERCISES, MOST_LIFTS, MOST_SETS, MOST_NAME, MOST_TEXT, MOST_TENTHS = 7, 12, 20, 10, 40, 3000, 15000

_UNIT = r"\s*(s|secs?|seconds?|mins?|minutes?)?"
_EXERCISE = re.compile(r"(.+?)\s+(?:(\d{1,4})\s*[x×]\s*)?(\d{1,4})(?:\s*(?:-|–|to)\s*(\d{1,4}))?" + _UNIT, re.IGNORECASE)
_HALF_READ = re.compile(r".*\d\s*(?:[x×]|to)", re.IGNORECASE)  # a name that ends like this has taken part of the numbers
# the other ways people write a line, turned into ours
_BULLET = re.compile(r"^(?:[•*–-]\s*|\d{1,2}[.)]\s+)?(?:\[[ x]?\]\s*)?", re.IGNORECASE)
_TWO_GOALS = re.compile(r"\d\s*[x×]\s*\d", re.IGNORECASE)  # so has a name with sets in it, like Squat 3x10 rest
_SETS = re.compile(r"(\d)\s*sets?\s*(?:of|[x×,])?\s*(?=\d)", re.IGNORECASE)
_REPS = re.compile(r"(\d)\s*reps?\b\.?", re.IGNORECASE)
_SIDE = re.compile(r"(?:\s*/\s*|\s+(?:per|each|a)\s+)(side|leg|arm)$", re.IGNORECASE)
_FIRST = re.compile(r"(\d{1,2}\s*[x×]\s*\d{1,4}(?:\s*(?:-|–|to)\s*\d{1,4})?(?:\s*(?:secs?|seconds?|s|mins?|minutes?))?)\s+(\D.*)", re.IGNORECASE)
_POUNDS = re.compile(r"@|\d\s*(?:lbs?|pounds?|kgs?|kilos?)\b", re.IGNORECASE)
_WEIGHT = re.compile(r"(\d{1,5}(?:\.\d)?)\s*(?:lbs?|pounds?)\s*[x×]\s*(.+)", re.IGNORECASE)
_COUNT = re.compile(r"(\d{1,4})" + _UNIT, re.IGNORECASE)


@dataclass(frozen=True)
class Exercise:
    name: str
    sets: int
    low: int
    high: int
    unit: str = "reps"


@dataclass(frozen=True)
class Day:
    name: str
    exercises: tuple[Exercise, ...]


@dataclass(frozen=True)
class Lift:
    """One exercise as it was done, with the count of every set."""
    name: str
    counts: tuple[int, ...]
    unit: str = "reps"
    tenths: int | None = None  # of a pound


@dataclass(frozen=True)
class Plan:
    id: int
    name: str
    body: str
    weekdays: tuple[int, ...]  # Monday is 0
    days: tuple[Day, ...]


@dataclass(frozen=True)
class Today:
    """Where someone is in their plan."""
    plan: Plan
    last: tuple[int, str] | None  # their newest workout from this plan, with its time because ids are used again
    index: int  # the day that comes after it
    done: str | None  # what they did from a plan today, in the words both people saw
    due: bool  # planned for today and not done yet
    on: date  # when the next one is planned

    @property
    def day(self) -> Day:
        return self.plan.days[self.index]


# ---- the text of a plan, and of what was done
def _tidy(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.splitlines()]


def _quote(line: str) -> str:
    return f'"{line if len(line) <= 80 else line[:79] + "…"}"'


def _name(text: str, line: str) -> str:
    name = text.strip(_EDGES)  # with the bullet of a pasted list
    if not name or len(name) > MOST_NAME or name.replace(" ", "").isdigit():
        raise UserError(f"{_quote(line)} needs a name of up to {MOST_NAME} characters, and not only a number.")
    return name


def _unit(typed: str | None) -> str:
    return {"s": "sec", "m": "min"}.get((typed or "")[:1].lower(), "reps")


def _in_range(line: str, sets: int, counts: tuple[int, ...], unit: str) -> None:
    if not (1 <= sets <= MOST_SETS and 1 <= min(counts) and max(counts) <= UNITS[unit][0]):
        raise UserError(f"The numbers in {_quote(line)} are out of reach for me. I keep 1 to {MOST_SETS} sets of up to 100 reps, 600 seconds or 300 minutes.")


def _once(names: list[str]) -> None:
    twice = next((name for i, name in enumerate(names) if name.casefold() in map(str.casefold, names[:i])), None)
    if twice:
        raise UserError(f"{_quote(twice)} is there twice. Put it on one line, or give one of them another name.")


def _shape(line: str) -> str:
    """A line the way we write one, without its bullet."""
    return _REPS.sub(r"\1", _SETS.sub(r"\1x", _BULLET.sub("", line, count=1)))


def _numbers_first(line: str) -> re.Match | None:
    """A line like 3x12 Lateral raise."""
    text = _shape(line)
    side = _SIDE.search(text)
    return _FIRST.fullmatch(text[:side.start()] if side else text)


def _is_title(block: list[str]) -> bool:
    """Whether the first line names a day. "5x5 day" does, above exercises that are written the other way around."""
    return _exercise(block[0]) is None or bool(_numbers_first(block[0])) and not all(map(_numbers_first, block))


def _exercise(line: str) -> Exercise | None:
    """None when it doesn't read as an exercise."""
    text = _shape(line)
    side = _SIDE.search(text)
    text = text[:side.start()] if side else text
    if first := _numbers_first(line):
        text = f"{first[2]} {first[1]}"
    match = _EXERCISE.fullmatch(text)
    if not match or not (match[2] or match[5]):
        return None
    name = _name(f"{match[1].strip(_EDGES)} each {side[1].lower()}" if side else match[1], line)
    if _HALF_READ.fullmatch(name) or _TWO_GOALS.search(name) or match[2] and _unit(match[5]) == "sec" and " - " in text[match.end(1):]:  # 3x8 - 60s is a rest
        return None
    sets, low, unit = int(match[2] or 1), int(match[3]), _unit(match[5])
    high = int(match[4] or low)
    _in_range(line, sets, (low, high), unit)
    if low > high:
        raise UserError(f"In {_quote(line)}, put the smaller number first.")
    return Exercise(name, sets, low, high, unit)


def parse(text: str) -> tuple[Day, ...]:
    """Days with a blank line between them. The first line of each is its name, and the rest are exercises.

    Plans are kept as text, so a change here must still read every plan that someone has saved.
    """
    blocks = []
    for filled, lines in itertools.groupby(_tidy(text), key=bool):
        block = list(lines)
        if filled and blocks and not _is_title(block):  # a blank line inside a day, not before a new one
            blocks[-1] += block
        elif filled:
            blocks.append(block)
    if not 1 <= len(blocks) <= MOST_DAYS:
        raise UserError(f"A plan has 1 to {MOST_DAYS} days, with a blank line between them.")
    days = []
    for title, *rest in blocks:
        name = _name(title, title)
        if not _is_title([title, *rest]) or not _is_title([name, *rest]):  # kept without the colon it ends with, and that has to read as a name too
            raise UserError(f'Each day starts with its name. Put a line like "Full body A" above {_quote(title)}.')
        if not 1 <= len(rest) <= MOST_EXERCISES:
            raise UserError(f'{_quote(title)} needs 1 to {MOST_EXERCISES} exercises under it, one on each line, like "Squat 3x8-12".')
        exercises = []
        for line in rest:
            if _POUNDS.search(line):
                raise UserError(f"Leave the weight out of {_quote(line)}, like \"Squat 3x8-12\". You add weights when you log the workout.")
            if (exercise := _exercise(line)) is None:
                raise UserError(f'I can\'t read {_quote(line)}. Write it like "Squat 3x8-12", "Plank 3x30s" or "Walk 20 min".')
            exercises.append(exercise)
        _once([e.name for e in exercises])
        days.append(Day(name, tuple(exercises)))
    return tuple(days)


def goal(exercise: Exercise) -> str:
    """The numbers of an exercise in a plan, like 3x8-12."""
    sets = "" if exercise.unit == "min" and exercise.sets == 1 else f"{exercise.sets}x"
    high = "" if exercise.low == exercise.high else f"-{exercise.high}"
    return f"{sets}{exercise.low}{high}{UNITS[exercise.unit][1]}"


def render(days: tuple[Day, ...]) -> str:
    return "\n\n".join("\n".join([day.name, *(f"{e.name} {goal(e)}" for e in day.exercises)]) for day in days)


def parse_log(text: str, day: Day | None = None) -> tuple[Lift, ...]:
    """One line for each exercise that was done. A count without a unit means what it means in the day's plan."""
    units, lifts = {e.name.casefold(): e.unit for e in day.exercises} if day else {}, []
    for line in filter(None, _tidy(text)):
        before, colon, done = line.rpartition(":")
        weight = _WEIGHT.fullmatch(done.strip())
        sets = [_COUNT.fullmatch(part.strip()) for part in (weight[2] if weight else done).split(",") if part.strip()]
        said = {_unit(count[2]) for count in sets if count and count[2]}
        clock_time = re.search(r"\d:\d", line) and before.casefold() not in units  # 1:30 would be cut in two
        if not colon or not sets or not all(sets) or len(said) > 1 or clock_time:
            raise UserError(f'I can\'t read {_quote(line)}. Write it like "Push-up: 10, 10, 8", "Goblet squat: 25 lb x 10, 10, 10", "Plank: 30s, 30s" or "Walk: 20 min".')
        name, counts = _name(before, line), tuple(int(count[1]) for count in sets)
        unit = said.pop() if said else units.get(name.casefold(), "reps")
        _in_range(line, len(counts), counts, unit)
        tenths = round(float(weight[1]) * 10) if weight else None
        if tenths is not None and not 0 < tenths <= MOST_TENTHS:
            raise UserError(f"The weight in {_quote(line)} should be more than 0 and up to {MOST_TENTHS // 10} lb.")
        lifts.append(Lift(name, counts, unit, tenths))
    if len(lifts) > MOST_LIFTS:
        raise UserError(f"I can keep up to {MOST_LIFTS} exercises for one workout.")
    _once([lift.name for lift in lifts])
    return tuple(lifts)


def numbers(lift: Lift) -> str:
    """What was done, like 25 lb x 10, 10, 8."""
    counts = ", ".join(f"{n}{UNITS[lift.unit][1]}" for n in lift.counts)
    return f"{lift.tenths / 10:g} lb x {counts}" if lift.tenths else counts


def render_log(lifts: tuple[Lift, ...]) -> str:
    return "\n".join(f"{lift.name}: {numbers(lift)}" for lift in lifts)


# ---- someone's plan
def get(conn, user_id: int) -> Plan | None:
    row = conn.execute("SELECT * FROM plans WHERE user_id=?", (user_id,)).fetchone()
    return row and Plan(row["id"], row["name"], row["body"], tuple(map(int, row["weekdays"].split(","))), parse(row["body"]))


def _clean(name: str, body: str) -> tuple[str, str]:
    days = parse(body)
    body = render(days)
    if parse(body) != days:
        raise UserError('I can\'t keep that plan the way it\'s written. Try lines like "Squat 3x8-12", with a simple name for each day.')
    if len(body) > MOST_TEXT:
        raise UserError(f"That plan is {len(body)} characters long, and I can keep {MOST_TEXT}.")
    return " ".join(name.split())[:MOST_NAME] or "My plan", body


def _weekdays(days) -> str:
    if not days or not set(days) <= set(range(7)):
        raise UserError("Pick at least one day of the week.")
    return ",".join(str(day) for day in sorted(set(days)))


def save(conn, user_id: int, name: str, body: str, weekdays) -> None:
    """Start a plan, in place of the one before."""
    row = (user_id, *_clean(name, body), _weekdays(weekdays))
    with db.tx(conn):
        remove(conn, user_id)
        conn.execute("INSERT INTO plans(user_id,name,body,weekdays) VALUES(?,?,?,?)", row)


def _update(conn, user_id: int, **changes: str) -> None:
    fields = ", ".join(f"{field}=:{field}" for field in changes)
    if not conn.execute(f"UPDATE plans SET {fields} WHERE user_id=:user_id", {**changes, "user_id": user_id}).rowcount:
        raise UserError("You don't have a plan any more. Tap 📝 My plan to pick one.")


def edit(conn, user_id: int, name: str, body: str) -> None:
    """Change the text of a plan, and stay where they are in it."""
    name, body = _clean(name, body)
    _update(conn, user_id, name=name, body=body)


def set_weekdays(conn, user_id: int, weekdays) -> None:
    _update(conn, user_id, weekdays=_weekdays(weekdays))


def remove(conn, user_id: int) -> None:
    """The workouts logged from it stay."""
    conn.execute("DELETE FROM plans WHERE user_id=?", (user_id,))


def today(conn, user_id: int, day: date) -> Today | None:
    plan = get(conn, user_id)
    if plan is None:
        return None
    last = conn.execute("SELECT id, created_at, plan_day FROM workouts WHERE user_id=? AND plan_id=? ORDER BY id DESC LIMIT 1", (user_id, plan.id)).fetchone()
    done = conn.execute("SELECT kind FROM workouts WHERE user_id=? AND plan_id IS NOT NULL AND local_date=? ORDER BY id DESC LIMIT 1",
                        (user_id, day.isoformat())).fetchone()
    due = done is None and day.weekday() in plan.weekdays
    on = next(d for d in (day + timedelta(days=i) for i in range(not due, 8)) if d.weekday() in plan.weekdays)
    index = last["plan_day"] + 1 if last else 0
    return Today(plan, last and (last["id"], last["created_at"]), index if index < len(plan.days) else 0, done and done["kind"], due, on)


def shared_today(conn, user_id: int, day: date) -> Today | None:
    """today() for the places both people see. Someone who is away has nothing planned, only what they did anyway."""
    now = today(conn, user_id, day) if prefs.get(conn, user_id).share_plan else None
    return now if now and (now.done or not away.is_away(conn, user_id, day)) else None


# ---- doing it
def last(conn, user_id: int, exercise: Exercise) -> Lift | None:
    row = conn.execute(
        """SELECT l.* FROM lifts l JOIN workouts w ON w.id=l.workout_id WHERE w.user_id=? AND l.name=? AND l.unit=?
           ORDER BY l.workout_id DESC LIMIT 1""", (user_id, exercise.name, exercise.unit)).fetchone()
    return row and Lift(row["name"], _counts(row), row["unit"], row["tenths"])


def _counts(row) -> tuple[int, ...]:
    return tuple(map(int, row["counts"].split(",")))


def suggest(conn, user_id: int, day: Day) -> tuple[Lift, ...]:
    """The numbers to start from: last time's, or the low end of the plan."""
    out = []
    for exercise in day.exercises:
        before, sets = last(conn, user_id, exercise), exercise.sets
        counts = (before.counts + before.counts[-1:] * sets)[:sets] if before else (exercise.low,) * sets
        out.append(Lift(exercise.name, counts, exercise.unit, before and before.tenths))
    return tuple(out)


def hint(exercise: Exercise, before: Lift | None) -> str:
    """A gentle idea once every set reached the top of the range. A longer walk is nobody's business but theirs."""
    if before is None or exercise.unit == "min" or len(before.counts) < exercise.sets or min(before.counts) < exercise.high:
        return ""
    more = (f"Maybe {before.tenths / 10 + 5:g} lb?" if before.tenths else
            "Maybe a harder version, or a rep more?" if exercise.unit == "reps" else "Maybe a few seconds more?")
    return f"You did {exercise.high}{UNITS[exercise.unit][1]} in every set last time. {more}"


def estimate(day: Day) -> int:
    """About how many minutes a day takes."""
    total = sum(e.sets * SET_MINUTES.get(e.unit, e.high) for e in day.exercises)
    return min(600, max(1, math.ceil(total)))


def log_planned(conn, user_id: int, drawn: Today, index: int, minutes: int, lifts: tuple[Lift, ...], note: str, now: datetime) -> dict:
    """Log day `index` of the plan as it was `drawn`, by the same rules as any workout. Refused when that was logged already."""
    with db.tx(conn):
        current = today(conn, user_id, clock.household_day(now))
        if current is None or (current.plan.id, current.plan.days, current.last) != (drawn.plan.id, drawn.plan.days, drawn.last):
            raise UserError("That one is logged already, or your plan has changed since. Tap 💪 Workout to see what's next.")
        bests = [best for lift in lifts if (best := _new_best(conn, user_id, lift))]
        kind = drawn.plan.days[index].name if prefs.get(conn, user_id).share_plan else "Workout"
        result = fitness.log(conn, user_id, kind, minutes, note, now)
        conn.execute("UPDATE workouts SET plan_id=?, plan_day=? WHERE id=?", (drawn.plan.id, index, result["id"]))
        conn.executemany("INSERT INTO lifts(workout_id,name,tenths,unit,counts) VALUES(?,?,?,?,?)",
                         [(result["id"], x.name, x.tenths, x.unit, ",".join(map(str, x.counts))) for x in lifts])
    return {**result, "kind": kind, "bests": bests}


# ---- progress
def progress(conn, user_id: int, today: date) -> tuple[int, int, int] | None:
    """How far someone is with their plan: (its days done this week, days a week, workouts from it so far)."""
    plan = get(conn, user_id)
    if plan is None:
        return None
    start = clock.week_start(today)
    week, every = conn.execute("SELECT COUNT(DISTINCT CASE WHEN local_date BETWEEN ? AND ? THEN local_date END), COUNT(*) FROM workouts WHERE user_id=? AND plan_id=?",
                               (start.isoformat(), (start + timedelta(days=6)).isoformat(), user_id, plan.id)).fetchone()
    return week, len(plan.weekdays), every


def _amount(lift: Lift, measure: str) -> float | None:
    if measure == "lb":
        return lift.tenths and lift.tenths / 10
    return None if lift.tenths else max(lift.counts)


def trend(conn, user_id: int, name: str, unit: str) -> tuple[str, list[tuple[date, float]]]:
    """What is measured and the most of it each day, oldest first: pounds once there was a weight, and until then the longest set."""
    rows = conn.execute("SELECT l.*, w.local_date FROM lifts l JOIN workouts w ON w.id=l.workout_id WHERE w.user_id=? AND l.name=? AND l.unit=?",
                        (user_id, name, unit)).fetchall()
    measure, days = "lb" if any(row["tenths"] for row in rows) else unit, {}
    for row in rows:
        amount, day = _amount(Lift(row["name"], _counts(row), unit, row["tenths"]), measure), date.fromisoformat(row["local_date"])
        if amount:
            days[day] = max(amount, days.get(day, 0))
    return measure, sorted(days.items())


def _new_best(conn, user_id: int, lift: Lift) -> tuple[str, str] | None:
    """(exercise, amount) when it beats every time before. A first time has nothing to beat."""
    measure, before = trend(conn, user_id, lift.name, lift.unit)
    amount = _amount(lift, measure)
    if not before or not amount or amount <= max(most for _, most in before):
        return None
    return lift.name, f"{amount:g}" + {"lb": " lb", "reps": " reps"}.get(measure, UNITS[lift.unit][1])


def exercises(conn, user_id: int) -> list[tuple[str, str]]:
    """(name, unit) of what they've logged, the latest first."""
    rows = conn.execute(
        """SELECT l.name, l.unit, MAX(l.id) newest FROM lifts l JOIN workouts w ON w.id=l.workout_id WHERE w.user_id=?
           GROUP BY l.name, l.unit ORDER BY newest DESC LIMIT 25""", (user_id,))
    return [(row["name"], row["unit"]) for row in rows]


# ---- plans to start from
@dataclass(frozen=True)
class Starter:
    name: str
    needs: str
    about: str
    weekdays: tuple[int, ...]
    body: str


MON, TUE, WED, THU, FRI, SAT = range(6)
STARTERS = {
    "home": Starter("Home basics", "No equipment", "Two gentle full body days that take turns", (MON, WED, FRI), """
Full body A
Chair squat 3x8-12
Incline push-up 3x8-12
Glute bridge 3x8-12
Bird dog 3x8-12
Plank 3x20-30s

Full body B
Low step-up 3x8-12
Knee push-up 3x8-12
Superman 3x8-12
Dead bug 3x8-12
Calf raise 3x12-15
Side plank 3x15-20s"""),
    "dumbbells": Starter("Dumbbells at home", "A pair of dumbbells", "Two full body days that take turns", (MON, WED, FRI), """
Full body A
Goblet squat 3x8-12
Dumbbell floor press 3x8-12
Dumbbell row 3x8-12
Dumbbell Romanian deadlift 3x8-12
Plank 3x20-30s

Full body B
Dumbbell split squat 3x8-12
Dumbbell shoulder press 3x8-12
Weighted glute bridge 3x8-12
Dumbbell curl 3x8-12
Dead bug 3x8-12"""),
    "gym": Starter("Gym full body", "A gym", "Machines and simple weights, two days that take turns", (MON, WED, FRI), """
Full body A
Leg press 3x8-12
Chest press machine 3x8-12
Seated cable row 3x8-12
Leg curl machine 3x8-12
Plank 3x20-30s

Full body B
Goblet squat 3x8-12
Dumbbell shoulder press 3x8-12
Lat pulldown 3x8-12
Back extension 3x8-12
Dead bug 3x8-12"""),
    "walk": Starter("Walk and stretch", "Comfortable shoes", "Four easy days", (MON, TUE, THU, SAT), """
Easy walk
Walk 20 min
Calf stretch 2x30s
Hamstring stretch 2x30s
Hip flexor stretch 2x30s
Chest stretch 2x30s

Brisk walk
Warm-up walk 5 min
Brisk walk 15 min
Cool-down walk 5 min
Cat-cow 2x8-10
Child's pose 2x30s"""),
    "jog": Starter("Walk to jog", "Running shoes", "Short jogs with walks between them, three days", (TUE, THU, SAT), """
Short jogs
Warm-up walk 5 min
Short jog 6x60s
Walk after a short jog 6x90s
Cool-down walk 5 min
Calf stretch 2x30s

Easy walk
Walk 25 min
Calf stretch 2x30s
Hip flexor stretch 2x30s

Longer jogs
Warm-up walk 5 min
Longer jog 4x120s
Walk after a longer jog 4x120s
Cool-down walk 5 min
Calf stretch 2x30s"""),
}
