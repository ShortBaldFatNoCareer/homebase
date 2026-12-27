"""The Monday-to-Sunday look back: household total first, each person only against their own past weeks."""
import math
from datetime import date, datetime, timedelta

from . import away, clock, db, points

TEAM_GOAL = 400
TEAM_BONUS = 25
PAST_WEEKS = 4


def _earned(conn, user_id: int, start: date, end: date) -> int:
    """Net earnings without the team bonus, so the Sunday payout doesn't inflate the week it rewards."""
    team = conn.execute("SELECT COALESCE(SUM(xp),0) FROM ledger WHERE user_id=? AND (ref LIKE 'team:%' OR ref LIKE 'undo:team:%') AND local_date BETWEEN ? AND ?",
                        (user_id, start.isoformat(), end.isoformat())).fetchone()[0]
    return points.earned(conn, start, end, user_id) - team


def _count(conn, table: str, who: str, day: str, start: date, end: date, user_id: int, extra: str = "") -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {who}=? AND {day} BETWEEN ? AND ? {extra}",
                        (user_id, start.isoformat(), end.isoformat())).fetchone()[0]


def _usual(conn, user_id: int, start: date) -> int | None:
    """Average of the previous four weeks, skipping weeks before their first points and weeks fully away."""
    first = conn.execute("SELECT MIN(local_date) FROM ledger WHERE user_id=?", (user_id,)).fetchone()[0]
    totals = []
    for back in range(1, PAST_WEEKS + 1):
        begin = start - timedelta(weeks=back)
        end = begin + timedelta(days=6)
        if first is None or end.isoformat() < first:
            continue
        if all(away.is_away(conn, user_id, begin + timedelta(days=i)) for i in range(7)):
            continue
        totals.append(_earned(conn, user_id, begin, end))
    return round(sum(totals) / len(totals)) if totals else None


def team_target(conn, start: date) -> int | None:
    """The household goal for the week, lowered by each person-day away. None when everyone was away all week."""
    people = db.members(conn)
    days = [start + timedelta(days=i) for i in range(7)]
    present = sum(not away.is_away(conn, m["user_id"], d) for m in people for d in days)
    return math.ceil(TEAM_GOAL * present / (7 * len(people))) if present else None


def week(conn, day: date) -> dict:
    """Figures for the week holding `day`."""
    start = clock.week_start(day)
    end = start + timedelta(days=6)
    people = []
    for member in db.members(conn):
        uid = member["user_id"]
        daily = {start + timedelta(days=i): _earned(conn, uid, start + timedelta(days=i), start + timedelta(days=i))
                 for i in range(7)}
        people.append({
            "user_id": uid, "name": member["name"], "points": sum(daily.values()), "daily": daily,
            "usual": _usual(conn, uid, start),
            "chores": _count(conn, "chore_instances", "done_by", "done_on", start, end, uid, "AND status='done'"),
            "workouts": _count(conn, "workouts", "user_id", "local_date", start, end, uid),
            "meals": _count(conn, "meals", "cooked_by", "date", start, end, uid),
        })
    total = sum(p["points"] for p in people)
    # the goal counts activity only: no bonus rows of any kind
    toward = points.earned(conn, start, end) - points.earned(conn, start, end, category="bonus")
    target = team_target(conn, start)
    return {"start": start, "end": end, "total": total, "toward": toward, "target": target,
            "met": target is not None and toward >= target and toward > 0, "people": people,
            "days": points.week_days(conn, [p["user_id"] for p in people], day),
            "usual": sum(p["usual"] or 0 for p in people) or None,
            "walks": conn.execute("SELECT COUNT(DISTINCT at) FROM wilson_care WHERE kind='walk' AND undone=0 AND local_date BETWEEN ? AND ?",
                                  (start.isoformat(), end.isoformat())).fetchone()[0],
            **{key: sum(p[key] for p in people) for key in ("chores", "workouts", "meals")}}


def _team_rows(conn, start: date, user_id: int) -> tuple[int, str | None]:
    """How many times this week's bonus was paid to them, and the ref still standing, if any."""
    base = f"team:{start.isoformat()}:{user_id}"
    refs = [r[0] for r in conn.execute("SELECT ref FROM ledger WHERE ref=? OR ref LIKE ?", (base, base + ":%"))]
    live = [r for r in refs if not conn.execute("SELECT 1 FROM ledger WHERE ref=?", (f"undo:{r}",)).fetchone()]
    return len(refs), live[0] if live else None


def award(conn, day: date, now: datetime) -> list[int]:
    """Pay the team bonus for the week holding `day` if earned. Returns who was newly paid."""
    with db.tx(conn):
        data = week(conn, day)
        if not data["met"]:
            return []
        paid = []
        for person in data["people"]:
            uid = person["user_id"]
            used, live = _team_rows(conn, data["start"], uid)
            ref = f"team:{data['start'].isoformat()}:{uid}" + (f":r{used}" if used else "")
            if not live and points.earn(conn, uid, TEAM_BONUS, "bonus", ref, "Team bonus", now):
                paid.append(uid)
        return paid


def settle(conn, day: date, now: datetime) -> None:
    """After an earning or an undo: a bonus already paid for that week follows whether the goal is still met."""
    start = clock.week_start(day)
    with db.tx(conn):
        if not conn.execute("SELECT 1 FROM ledger WHERE ref LIKE ?", (f"team:{start.isoformat()}:%",)).fetchone():
            return
        if week(conn, start)["met"]:
            award(conn, start, now)
            return
        for member in db.members(conn):
            live = _team_rows(conn, start, member["user_id"])[1]
            if live:
                points.reverse(conn, live, "Team goal no longer met", now)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def card(data: dict) -> tuple:
    """The week as cards.week draws it."""
    start, end = data["start"], data["end"]
    counts = [("broom", "chore", data["chores"]), ("workout", "workout", data["workouts"]), ("dinner", "dinner", data["meals"]), ("leash", "walk", data["walks"])]
    return (f"{start:%b} {start.day} to {end:%b} {end.day}", data["toward"], data["target"], data["days"], [c for c in counts if c[2]], data["usual"])


def lines(data: dict, final: bool) -> list[str]:
    """What the card doesn't say. `final` is the Sunday post; otherwise the week is still running."""
    out = []
    for p in data["people"]:
        did = [_plural(p[key], word) for key, word in (("chores", "chore"), ("workouts", "workout"), ("meals", "meal")) if p[key]]
        usual = "" if p["usual"] is None else f" (your usual week: {p['usual']})"
        if p["points"]:  # someone who had a quiet week isn't mentioned
            out.append(f"**{p['name']}**: " + " · ".join([_plural(p["points"], "point") + usual, *did]))
    target = data["target"]
    if target is not None:
        if data["met"]:
            paid = "each" if final else "each on Sunday evening"
            out.append(f"🎉 Team goal of {target} reached: +{TEAM_BONUS} points {paid}!")
        else:
            out.append(f"🤝 Team goal (bonuses not counted): {data['toward']} of {target}"
                       + ("" if final else f" for +{TEAM_BONUS} each"))
    return out
