"""What each person shares about their workouts and food. Food stays private until they say otherwise."""
from dataclasses import dataclass, replace

from . import db


@dataclass(frozen=True)
class Prefs:
    share_plan: bool = True
    share_food: bool | None = None  # None means they haven't been asked yet, and is treated as private
    numbers: bool = False  # calories, protein, carbs and fat


def get(conn, user_id: int) -> Prefs:
    row = conn.execute("SELECT share_plan, share_food, numbers FROM fitness_prefs WHERE user_id=?", (user_id,)).fetchone()
    return Prefs(*(None if value is None else bool(value) for value in row)) if row else Prefs()


def change(conn, user_id: int, **changes: bool) -> None:
    with db.tx(conn):
        new = replace(get(conn, user_id), **changes)
        if not new.share_plan:  # an undo names the workout in the chat
            conn.execute("UPDATE workouts SET kind='Workout' WHERE user_id=? AND plan_id IS NOT NULL", (user_id,))
        conn.execute("INSERT OR REPLACE INTO fitness_prefs VALUES(?,?,?,?)", (user_id, new.share_plan, new.share_food, new.numbers))
