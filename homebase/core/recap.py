"""The Monday-to-Sunday look back: household total first, each person only against their own past weeks."""
import math
from datetime import date, datetime, timedelta

from . import away, clock, db, points

TEAM_GOAL = 400
TEAM_BONUS = 25
PAST_WEEKS = 4


def _earned(conn, user_id: int, start: date, end: date) -> int:
    """Net earnings without the team bonus, so the Sunday payout doesn't inflate the week it rewards."""
    team = conn.execute("SELECT COALESCE(SUM(xp),0) FROM ledger WHERE user_id=? AND ref LIKE 'team:%' AND local_date BETWEEN ? AND ?",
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
            **{key: sum(p[key] for p in people) for key in ("chores", "workouts", "meals")}}


def award(conn, day: date, now: datetime) -> list[int]:
    """Pay the team bonus for the week holding `day` if earned. Returns who was newly paid."""
    with db.tx(conn):
        data = week(conn, day)
        if not data["met"]:
            return []
        return [p["user_id"] for p in data["people"]
                if points.earn(conn, p["user_id"], TEAM_BONUS, "bonus", f"team:{data['start'].isoformat()}:{p['user_id']}",
                               "Team bonus", now)]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def lines(data: dict, final: bool) -> list[str]:
    """Markdown lines. `final` is the Sunday post; otherwise the week is still running."""
    out = [f"🏡 **Together: {data['total']} points**{'' if final else ' so far'}",
           f"🧹 {_plural(data['chores'], 'chore')} · 💪 {_plural(data['workouts'], 'workout')} · "
           f"🍳 {_plural(data['meals'], 'meal')} cooked", ""]
    for p in data["people"]:
        usual = "" if p["usual"] is None else f" (your usual week: {p['usual']})"
        out.append(f"**{p['name']}**: {p['points']} points{usual}")
        out.append(f"-# {_plural(p['chores'], 'chore')} · {_plural(p['workouts'], 'workout')} · {_plural(p['meals'], 'meal')}")
    target = data["target"]
    if target is not None:
        out.append("")
        if data["met"]:
            paid = "each" if final else "each on Sunday evening"
            out.append(f"🎉 Team goal of {target} reached: +{TEAM_BONUS} points {paid}!")
        else:
            out.append(f"🤝 Team goal (bonuses not counted): {data['toward']} of {target}"
                       + ("" if final else f" for +{TEAM_BONUS} each"))
    return out
