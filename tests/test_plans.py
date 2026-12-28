import random
import re
from datetime import timedelta

import pytest

from homebase.core import away, clock, db, evening, fitness, plans, points, prefs, recap, undo
from homebase.core.errors import UserError
from homebase.core.plans import Exercise, Lift

from .conftest import ANN, BEN
from .test_fitness import DAY, monday

BODY = "Push\nPush-up 3x8-12\nPlank 3x30s\n\nLegs\nGoblet squat 3x8-12\nWalk 20 min"


def start(conn, body=BODY, weekdays=(0, 2, 4), user_id=ANN):
    plans.save(conn, user_id, "Mine", body, weekdays)


def at(conn, now, user_id=ANN):
    return plans.today(conn, user_id, now.date())


def do(conn, now, text=None, index=None, minutes=30, user_id=ANN):
    """Open the card and log it, like a tap on Did it."""
    drawn = at(conn, now, user_id)
    index = drawn.index if index is None else index
    day = drawn.plan.days[index]
    lifts = plans.suggest(conn, user_id, day) if text is None else plans.parse_log(text, day)
    return plans.log_planned(conn, user_id, drawn, index, minutes, lifts, "", now)


def test_a_plan_reads_the_ways_people_write_it():
    days = plans.parse("\n\n Upper body: \n- Push-up  3 x 8 to 12\nStep 2 3X10\nSide plank 2×20-30 sec\nDrill 1 - 4x5\n\n\nCardio\nWalk 20min\nRow 3x10 minutes\nHang 45 s\n")
    assert [day.name for day in days] == ["Upper body", "Cardio"]
    assert days[0].exercises == (Exercise("Push-up", 3, 8, 12), Exercise("Step 2", 3, 10, 10), Exercise("Side plank", 2, 20, 30, "sec"),
                                 Exercise("Drill 1", 4, 5, 5))
    assert days[1].exercises == (Exercise("Walk", 1, 20, 20, "min"), Exercise("Row", 3, 10, 10, "min"), Exercise("Hang", 1, 45, 45, "sec"))
    assert plans.render(days) == ("Upper body\nPush-up 3x8-12\nStep 2 3x10\nSide plank 2x20-30s\nDrill 1 4x5\n\n"
                                  "Cardio\nWalk 20 min\nRow 3x10 min\nHang 1x45s")


@pytest.mark.parametrize("text,quoted", [
    ("", "1 to 7 days"),
    ("\n\n".join(f"Day {n}\nSquat 3x8" for n in range(8)), "1 to 7 days"),
    ("Push", '"Push" needs'),
    ("Push\n" + "\n".join(f"Move {n}a 3x8" for n in range(13)), '"Push" needs'),
    ("Squat 3x8\nRow 3x8", 'above "Squat 3x8"'),
    ("Push\nSquat", 'read "Squat"'),
    ("Push\nSquat 10", 'read "Squat 10"'),
    ("Push\nSquat 3x", 'read "Squat 3x"'),
    ("Push\nRun 5 to 1x30 min", 'read "Run 5 to 1x30 min"'),
    ("Push\n" + "a" * 200, "a" * 79 + "…"),
    ("Push\n100 3x8", '"100 3x8" needs a name'),
    ("Push\n" + "a" * 41 + " 3x8", "needs a name of up to 40"),
    ("a" * 41 + "\nSquat 3x8", "needs a name of up to 40"),
    ("Push\nSquat 0x8", '"Squat 0x8"'),
    ("Push\nSquat 11x8", '"Squat 11x8"'),
    ("Push\nSquat 3x0", '"Squat 3x0"'),
    ("Push\nSquat 3x101", '"Squat 3x101"'),
    ("Push\nPlank 3x601s", '"Plank 3x601s"'),
    ("Push\nWalk 301 min", '"Walk 301 min"'),
    ("Push\nSquat 3x12-8", "smaller number first"),
    ("Push\nSquat 3x8\nsquat 3x10", '"squat" is there twice'),
])
def test_bad_plan_text_is_quoted_back(text, quoted):
    with pytest.raises(UserError, match=re.escape(quoted)):
        plans.parse(text)


@pytest.mark.parametrize("line,lift", [
    ("Goblet squat: 25 lb x 10, 10, 10", Lift("Goblet squat", (10, 10, 10), "reps", 250)),
    ("Row: 22.5lbs X 8,8", Lift("Row", (8, 8), "reps", 225)),
    ("Carry: 50 LB × 30s, 40s", Lift("Carry", (30, 40), "sec", 500)),
    ("• Push-up: 10, 10, 8,", Lift("Push-up", (10, 10, 8))),
    ("Superset: row: 10", Lift("Superset: row", (10,))),
    ("Plank: 30, 30, 30 sec", Lift("Plank", (30, 30, 30), "sec")),
    ("walk: 25", Lift("walk", (25,), "min")),  # as in the plan
    ("Walk: 20 min", Lift("Walk", (20,), "min")),
])
def test_what_was_done_reads_and_writes_the_same(line, lift):
    day = plans.parse(BODY)[1]
    assert plans.parse_log(line, day) == (lift,) == plans.parse_log(plans.render_log((lift,)))


@pytest.mark.parametrize("line", [
    "Squat", "Squat 10, 10", "Squat:", "Squat: ,", "Squat: ten", "Squat: 25 x 10", "Squat: 25 lb", "Squat: 0 lb x 10", "Squat: 1500.1 lb x 5", "Squat: 22.25 lb x 5",
    "Squat: -5 lb x 5", "Squat: 10, 30s, 5 min", "Squat: 0", "Squat: 101", "Plank: 601s", "Walk: 301 min", "Squat: " + "5, " * 11, ": 10", "100: 10", "a" * 41 + ": 10",
    "Squat: 10\nSQUAT: 8", "\n".join(f"Move {n}a: 5" for n in range(21)), "Squat: " + "9" * 3000])
def test_bad_log_text_is_refused(line):
    with pytest.raises(UserError):
        plans.parse_log(line)


def test_any_text_that_reads_as_a_plan_is_written_back_the_same():
    rng = random.Random(7)
    pieces = ["Squat", "Step", "5", "to", "x", "3", "x", "10", "-", "12", "s", "min", ":", ",", "3x8", "20 min", "3x5-8", "é", "30s", "×"]
    read = 0
    for _ in range(20000):
        text = "Day\n" + " ".join(rng.choices(pieces, k=rng.randint(2, 7)))
        try:
            _, body = plans._clean("", text)
        except UserError:
            continue
        read += 1
        assert plans.parse(body) == plans.parse(text), text
    assert read > 1000
    for starter in plans.STARTERS.values():
        days = plans.parse(starter.body)
        assert plans.parse(plans.render(days)) == days and 1 <= len(starter.weekdays) <= 7
        for day in days:
            assert 2 <= len(day.exercises) <= 6 and 20 <= plans.estimate(day) <= 60, day.name


def test_workouts_from_before_plans_are_kept(tmp_path, monkeypatch, now):
    with monkeypatch.context() as older:
        older.setattr(db, "MIGRATIONS", db.MIGRATIONS[:db.MIGRATIONS.index(db.PLANS_SCHEMA)])
        conn = db.connect(tmp_path / "home.db")
        conn.execute("INSERT INTO workouts(user_id,kind,minutes,local_date,created_at) VALUES(?,'Gym',30,?,'x')", (ANN, now.date().isoformat()))
        conn.close()
    conn = db.connect(tmp_path / "home.db")
    start(conn)
    assert fitness.week_count(conn, ANN, now.date()) == 1 and at(conn, now).due and at(conn, now).index == 0
    assert fitness.undo_last(conn, ANN, now)["kind"] == "Gym"
    conn.close()


def test_a_plan_is_kept_changed_and_removed(conn, now):
    assert plans.get(conn, ANN) is None and at(conn, now) is None
    start(conn, weekdays=(4, 0, 0))
    assert plans.get(conn, ANN).weekdays == (0, 4) and plans.get(conn, BEN) is None
    plans.set_weekdays(conn, ANN, [6])
    plans.edit(conn, ANN, "  New   name ", "Push\nPush-up 5x5")
    kept = plans.get(conn, ANN)
    assert (kept.name, kept.body, kept.weekdays) == ("New name", "Push\nPush-up 5x5", (6,))
    for bad in ((), (7,)):
        with pytest.raises(UserError):
            plans.set_weekdays(conn, ANN, bad)
    with pytest.raises(UserError):
        plans.edit(conn, ANN, "x", "\n\n".join("D" * 40 + "\n" + "\n".join(f"{n:040}a 3x8"[1:] for n in range(12)) for _ in range(7)))
    assert plans.get(conn, ANN) == kept
    plans.remove(conn, ANN)
    with pytest.raises(UserError):
        plans.edit(conn, ANN, "x", BODY)
    with pytest.raises(UserError):
        plans.set_weekdays(conn, ANN, (1,))


def test_the_days_take_turns_through_undo_edits_and_a_new_plan(conn, now):
    start(conn)
    assert at(conn, now).index == 0
    do(conn, monday(now))
    assert at(conn, now).day.name == "Legs"
    do(conn, now)
    assert at(conn, now).index == 0
    fitness.undo_last(conn, ANN, now)
    assert at(conn, now).index == 1 and conn.execute("SELECT COUNT(*) FROM lifts").fetchone()[0] == 2  # Monday's are left
    fitness.log(conn, ANN, "Swim", 30, "", now)  # something else doesn't move the plan along
    assert at(conn, now).index == 1 and at(conn, now).due
    do(conn, now, index=0)  # another day
    assert at(conn, now).index == 1

    plans.edit(conn, ANN, "Mine", BODY + "\n\nThird\nWalk 20 min")
    do(conn, now + DAY, index=2)
    assert at(conn, now).index == 0
    plans.edit(conn, ANN, "Mine", "Push\nPush-up 3x8\n\nLegs\nWalk 20 min")
    assert at(conn, now).index == 0  # the last day is gone, so the first one is next
    start(conn, "Only\nWalk 20 min")
    assert at(conn, now).index == 0
    do(conn, now + DAY)
    assert at(conn, now).index == 0


def test_which_day_is_planned_and_when_the_next_one_is(conn, now):
    start(conn, weekdays=(2,))
    today = at(conn, now)  # a Wednesday
    assert today.due and today.on == now.date() and today.done is None
    do(conn, now)
    today = at(conn, now)
    assert not today.due and today.done == "Push" and today.on == now.date() + 7 * DAY
    late = now.replace(hour=2) + DAY  # Thursday 2 AM is still Wednesday
    assert plans.today(conn, ANN, clock.household_day(late)).done == "Push"
    tomorrow = plans.today(conn, ANN, clock.household_day(late.replace(hour=3)))
    assert not tomorrow.due and tomorrow.done is None and tomorrow.on == now.date() + 7 * DAY
    plans.set_weekdays(conn, ANN, (3,))
    assert at(conn, now).on == now.date() + DAY


def test_a_second_tap_on_the_same_card_logs_nothing(conn, now):
    start(conn)
    drawn = at(conn, now)
    lifts = plans.suggest(conn, ANN, drawn.day)
    plans.log_planned(conn, ANN, drawn, 0, 30, lifts, "", now)
    with pytest.raises(UserError):
        plans.log_planned(conn, ANN, drawn, 0, 30, lifts, "", now + timedelta(seconds=1))
    assert conn.execute("SELECT COUNT(*) FROM workouts").fetchone()[0] == 1 and points.balance(conn, ANN) == 10
    again = at(conn, now)
    plans.edit(conn, ANN, "Mine", "Other\nWalk 20 min")
    with pytest.raises(UserError):  # it would log a day the plan no longer has
        plans.log_planned(conn, ANN, again, 1, 30, (), "", now)
    drawn = at(conn, now)
    start(conn, "Other\nWalk 20 min")
    with pytest.raises(UserError):
        plans.log_planned(conn, ANN, drawn, 0, 30, (), "", now)
    plans.remove(conn, ANN)
    with pytest.raises(UserError):
        plans.log_planned(conn, ANN, drawn, 0, 30, (), "", now)


def test_planned_workouts_pay_what_any_workout_pays(conn, now):
    start(conn, weekdays=(0, 1, 2, 3, 4, 5, 6))
    for i, minutes in enumerate((30, 9, 30, 30, 30, 30, 30)):
        when = monday(now) + i * DAY
        planned = do(conn, when, minutes=minutes)
        plain = fitness.log(conn, BEN, "Push", minutes, "", when)
        assert [planned[k] for k in ("points", "bonus", "days", "target")] == [plain[k] for k in ("points", "bonus", "days", "target")]
    assert points.balance(conn, ANN) == points.balance(conn, BEN)
    with pytest.raises(UserError):
        do(conn, now, minutes=0)
    assert conn.execute("SELECT COUNT(*) FROM workouts WHERE user_id=?", (ANN,)).fetchone()[0] == 7


def test_the_numbers_to_start_from_and_the_hints(conn, now):
    start(conn, "A\nSquat 3x8-12\nPush-up 2x10\nPlank 2x30s\nWalk 20 min")
    day = at(conn, now).day
    squat, pushup, plank, walk = day.exercises
    assert plans.render_log(plans.suggest(conn, ANN, day)) == "Squat: 8, 8, 8\nPush-up: 10, 10\nPlank: 30s, 30s\nWalk: 20 min"
    do(conn, now - DAY, "SQUAT: 25 lb x 12, 12, 12\nPush-up: 10, 9\nPlank: 30s, 40s\nWalk: 30 min")
    do(conn, now - DAY, "Squat: 95 lb x 5", user_id=ANN)
    do(conn, now, "squat: 25 lb x 12, 12, 13\nPlank: 30s, 30s")
    plans.save(conn, BEN, "B", "A\nSquat 3x8-12", (0,))
    assert plans.suggest(conn, BEN, plans.get(conn, BEN).days[0]) == (Lift("Squat", (8, 8, 8)),)  # not Ann's
    assert plans.render_log(plans.suggest(conn, ANN, day)) == "Squat: 25 lb x 12, 12, 13\nPush-up: 10, 9\nPlank: 30s, 30s\nWalk: 30 min"
    assert "30 lb" in plans.hint(squat, plans.last(conn, ANN, squat))
    assert plans.hint(pushup, plans.last(conn, ANN, pushup)) == plans.hint(walk, plans.last(conn, ANN, walk)) == plans.hint(squat, None) == ""
    assert "seconds more" in plans.hint(plank, plans.last(conn, ANN, plank))
    assert "rep more" in plans.hint(pushup, Lift("Push-up", (10, 11)))
    assert plans.hint(pushup, Lift("Push-up", (12,))) == ""  # a set was skipped
    for sets, counts in ((2, (12, 12)), (5, (12, 12, 13, 13, 13))):
        plans.edit(conn, ANN, "A", f"A\nSquat {sets}x8-12")
        assert plans.suggest(conn, ANN, plans.get(conn, ANN).days[0]) == (Lift("Squat", counts, "reps", 250),)


def test_personal_bests_and_trends(conn, now):
    start(conn, "A\nSquat 3x8\nPlank 2x30s")
    assert do(conn, now - 9 * DAY, "Squat: 10, 12\nPlank: 30s")["bests"] == []  # nothing to beat yet
    assert do(conn, now - 8 * DAY, "Squat: 12, 12\nPlank: 45s, 20s")["bests"] == [("Plank", "45s")]
    assert plans.trend(conn, ANN, "squat", "reps") == ("reps", [(now.date() - 9 * DAY, 12), (now.date() - 8 * DAY, 12)])
    assert do(conn, now - 7 * DAY, "Squat: 25 lb x 8")["bests"] == []
    do(conn, now - 7 * DAY, "Squat: 20 lb x 12")
    assert do(conn, now, "Squat: 27.5 lb x 6")["bests"] == [("Squat", "27.5 lb")]
    assert do(conn, now, "Squat: 100")["bests"] == []
    assert plans.trend(conn, ANN, "Squat", "reps") == ("lb", [(now.date() - 7 * DAY, 25), (now.date(), 27.5)])
    assert plans.trend(conn, BEN, "Squat", "reps") == ("reps", []) and plans.exercises(conn, BEN) == []
    assert plans.exercises(conn, ANN) == [("Squat", "reps"), ("Plank", "sec")]


def test_an_estimate_of_the_minutes():
    day = plans.parse("A\nSquat 3x8-12\nPlank 3x30s\nWalk 20 min\n\nB\nSquat 1x5\n\nC\nWalk 10x300 min")
    assert [plans.estimate(d) for d in day] == [32, 3, 600]


def test_a_hidden_plan_leaves_no_name_behind(conn, now):
    start(conn, "Secret _day_\nSecret lift 3x8", weekdays=(2,))
    assert fitness.summary(conn, now.date()) == ["💪 Ann: 0 of 3 workout days this week · today: Secret _day_"]
    prefs.change(conn, ANN, share_plan=False)
    assert fitness.summary(conn, now.date()) == [] and plans.shared_today(conn, ANN, now.date()) is None
    assert do(conn, now, "Secret lift: 55 lb x 5")["kind"] == "Workout"
    everywhere = [*fitness.summary(conn, now.date()), undo.last(conn, ANN, now)["note"], *evening.lines(conn, now.date()),
                  *recap.lines(recap.week(conn, now.date()), True), *(r["note"] for r in points.history(conn, ANN))]
    assert "ecret" not in " ".join(everywhere) and "55" not in " ".join(everywhere)
    assert fitness.summary(conn, now.date()) == ["💪 Ann: 1 of 3 workout days this week"]
    prefs.change(conn, ANN, share_plan=True)
    assert plans.shared_today(conn, ANN, now.date()).done == "Workout"
    start(conn, "Shown day\nWalk 20 min")
    do(conn, now + DAY)
    prefs.change(conn, ANN, share_plan=False)
    assert undo.undo_last(conn, ANN, now + DAY) == "↩️ Undid Workout, 30 min."


@pytest.mark.parametrize("title", ["Full body 45 min:", "Push - 45 min:", "Squat 3x8 -", "• Walk 20 min,"])
def test_a_title_that_would_read_as_an_exercise_later_is_refused(conn, title):
    with pytest.raises(UserError, match="starts with its name"):
        start(conn, f"{title}\nSquat 3x8-12")
    assert plans.get(conn, ANN) is None


def test_whatever_is_saved_can_be_read_again(conn):
    rng, bits, kept = random.Random(5), ["Push", "Day 1", "45", "min", ":", " ", " ", "-", "3x8", "–", ",", "x", "s", "to", "•", "sets of", "reps", "each side", "1. ", "8"], 0
    for _ in range(8000):
        try:
            plans.save(conn, ANN, "", "".join(rng.choices(bits, k=6)) + "\nSquat 3x8", (0,))
        except UserError:
            continue
        kept += plans.get(conn, ANN) is not None
    assert kept > 100


def test_a_time_with_a_colon_is_refused_not_misread():
    day, = plans.parse("A\nPlank 2x30-60s\nJog 20 min\nBlock: 2 3x8")
    for text in ("Plank: 1:30, 1:15", "Jog: 22:30", "Plank 1:30", "Carry: 25 lb x 1:30"):
        with pytest.raises(UserError, match="can't read"):
            plans.parse_log(text, day)
    assert plans.parse_log("Block: 2: 8, 8", day) == (Lift("Block: 2", (8, 8)),)


def test_nothing_is_planned_in_shared_places_while_away(conn, now):
    start(conn, weekdays=(2,))
    away.add(conn, ANN, now.date(), now.date(), now.date())
    assert fitness.summary(conn, now.date()) == [] and plans.shared_today(conn, ANN, now.date()) is None
    assert at(conn, now).due  # their own card still opens
    do(conn, now)
    assert plans.shared_today(conn, ANN, now.date()).done == "Push"


def test_an_old_card_is_refused_even_when_an_id_is_used_again(conn, now):
    start(conn)
    do(conn, now)
    old = at(conn, now)
    fitness.undo_last(conn, ANN, now)
    do(conn, now + timedelta(minutes=1), index=1)
    with pytest.raises(UserError, match="logged already"):
        plans.log_planned(conn, ANN, old, 1, 30, (), "", now + timedelta(minutes=2))


def test_a_pasted_plan_is_read_the_way_other_people_write_them():
    days = plans.parse("Day 1: Push\n\n1. Bench press - 4 sets of 8-10 reps\n2) Overhead press: 3 sets x 10 reps\n* Lunge 3x10 each leg\n\n"
                       "3x12 Lateral raise\n3 x 30 sec Plank\n\nDay 2: Pull\n- Row 3 x 8/side\nCurl 3x12 reps")
    assert days == (
        plans.Day("Day 1: Push", (Exercise("Bench press", 4, 8, 10), Exercise("Overhead press", 3, 10, 10), Exercise("Lunge each leg", 3, 10, 10),
                                  Exercise("Lateral raise", 3, 12, 12), Exercise("Plank", 3, 30, 30, "sec"))),
        plans.Day("Day 2: Pull", (Exercise("Row each side", 3, 8, 8), Exercise("Curl", 3, 12, 12))))
    assert plans.parse(plans.render(days)) == days
    with pytest.raises(UserError, match="Leave the weight out"):
        plans.parse("Push\nBench press 3x8 @ 135 lb")


def test_a_day_can_be_named_after_its_sets():
    days = plans.parse("5x5 Strength\nBench 3x5\n\n5x5 day\nSquat 5x5\n\nLegs\n3x10 Lunge\n\n3x12 Calf raise\n4x8 Leg press")
    assert [(day.name, len(day.exercises)) for day in days] == [("5x5 Strength", 1), ("5x5 day", 1), ("Legs", 3)] and plans.parse(plans.render(days)) == days


@pytest.mark.parametrize("line", ["Bench press 3x8 - 60s", "Squat 3x10 rest 90s", "Squat 3x10, 3x8", "3x3 pause squat 2x5"])
def test_a_line_with_more_than_one_goal_is_not_guessed(line):
    with pytest.raises(UserError, match="can't read"):
        plans.parse(f"Push\n{line}")


def test_boxes_and_bars_around_a_name_are_left_out():
    assert plans.parse("Push\n- [ ] Squat 3x10\n[x] Row | 3x8\nPlank 3x20-30s\nHold 20 - 30 sec") == (
        plans.Day("Push", (Exercise("Squat", 3, 10, 10), Exercise("Row", 3, 8, 8), Exercise("Plank", 3, 20, 30, "sec"), Exercise("Hold", 1, 20, 30, "sec"))),)


def test_progress_counts_the_days_of_this_plan(conn, now):
    assert plans.progress(conn, ANN, now.date()) is None
    start(conn, weekdays=(1, 2, 4))
    assert plans.progress(conn, ANN, now.date()) == (0, 3, 0)
    do(conn, now - 7 * DAY)
    do(conn, now)
    do(conn, now + timedelta(minutes=1))  # twice in a day is one day
    fitness.log(conn, ANN, "Run", 30, "", now - DAY)  # not from the plan
    assert plans.progress(conn, ANN, now.date()) == (1, 3, 3) and plans.progress(conn, BEN, now.date()) is None
    fitness.undo_last(conn, ANN, now + timedelta(minutes=2))
    start(conn, weekdays=(1,))
    assert plans.progress(conn, ANN, now.date()) == (0, 1, 0)
