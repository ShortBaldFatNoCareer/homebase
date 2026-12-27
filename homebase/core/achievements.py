"""A small fixed list of milestones, each announced once. None about weight, bills or beating each other."""
from datetime import date

from . import db, points

ACHIEVEMENTS = {
    "first_chore": ("🧹 First chore", "Finished a first chore."),
    "streak7": ("🔥 One week streak", "Active 7 days in a row."),
    "streak30": ("🌋 30 day streak", "Active 30 days in a row."),
    "level5": ("⭐ Level 5", "Reached level 5."),
    "level10": ("🌟 Level 10", "Reached level 10."),
    "chores100": ("🏡 100 chores", "Finished 100 chores."),
    "workouts10": ("👟 10 workouts", "Logged 10 workouts."),
    "workouts50": ("🏋️ 50 workouts", "Logged 50 workouts."),
    "first_reward": ("🎁 First reward", "Redeemed a first reward."),
    "goal": ("🎯 Goal reached", "Helped reach a shared goal."),
    "thanks10": ("💛 Ten thank-yous", "Said thanks ten times."),
}


def _count(conn, sql: str, user_id: int) -> int:
    return conn.execute(sql, (user_id,)).fetchone()[0]


def _counts(conn, user_id: int, today: date) -> dict[str, tuple[int, int]]:
    """code -> (how far they are, how far it is)."""
    chores = _count(conn, """SELECT COUNT(*) FROM ledger l WHERE l.user_id=? AND l.category='chore' AND l.ref NOT LIKE 'undo:%'
                             AND NOT EXISTS (SELECT 1 FROM ledger u WHERE u.ref='undo:'||l.ref)""", user_id)
    workouts = _count(conn, "SELECT COUNT(*) FROM workouts WHERE user_id=? AND minutes>=10", user_id)
    streak = points.streak(conn, user_id, today)
    level = points.level(points.xp(conn, user_id))
    return {
        "first_chore": (chores, 1), "chores100": (chores, 100),
        "streak7": (streak, 7), "streak30": (streak, 30),
        "level5": (level, 5), "level10": (level, 10),
        "workouts10": (workouts, 10), "workouts50": (workouts, 50),
        "first_reward": (_count(conn, "SELECT COUNT(*) FROM redemptions WHERE buyer=? AND status='fulfilled'", user_id), 1),
        "goal": (_count(conn, """SELECT COUNT(*) FROM goal_contributions c JOIN goals g ON g.id=c.goal_id
                                WHERE c.user_id=? AND g.status='reached'""", user_id), 1),
        "thanks10": (_count(conn, "SELECT COUNT(*) FROM thanks WHERE sender=?", user_id), 10),
    }


def check(conn, user_id: int, today: date) -> list[str]:
    """Codes of what is newly earned. Recorded, so each comes back once and is never taken away."""
    with db.tx(conn):
        met = {code for code, (have, need) in _counts(conn, user_id, today).items() if have >= need}
        return [code for code in ACHIEVEMENTS if code in met and conn.execute(
            "INSERT OR IGNORE INTO achievements VALUES(?,?,?)", (user_id, code, today.isoformat())).rowcount]


def earned(conn, user_id: int) -> list[str]:
    """Codes, in the order of the list."""
    have = {r[0] for r in conn.execute("SELECT code FROM achievements WHERE user_id=?", (user_id,))}
    return [code for code in ACHIEVEMENTS if code in have]


def upcoming(conn, user_id: int, today: date) -> tuple[str, str, int, int] | None:
    """The badge they are closest to: code, title, how far, out of. Never a streak, because that count can fall back."""
    have = earned(conn, user_id)
    near = [(code, *count) for code, count in _counts(conn, user_id, today).items() if code not in have and count[0] < count[1] and not code.startswith("streak")]
    if not near:
        return None
    code, done, need = max(near, key=lambda row: row[1] / row[2])
    return code, ACHIEVEMENTS[code][0].split(" ", 1)[1], done, need
