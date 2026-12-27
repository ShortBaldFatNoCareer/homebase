"""The bedtime look at today and tomorrow. Household totals only, never who did more."""
from datetime import date, timedelta

from . import away, events, meals

DONE = (
    ("🧹", "chore", "SELECT COUNT(*) FROM chore_instances WHERE status='done' AND done_on=?"),
    ("💪", "workout", "SELECT COUNT(*) FROM workouts WHERE local_date=?"),
    ("🍳", "meal cooked", "SELECT COUNT(*) FROM meals WHERE cooked_by IS NOT NULL AND date=?"),
    ("🛠️", "project task", "SELECT COUNT(*) FROM project_tasks WHERE done_on=?"),
    ("💸", "bill paid", "SELECT COUNT(*) FROM bill_instances i JOIN bills b ON b.id=i.bill_id "
                       "WHERE i.status='paid' AND b.autopay=0 AND i.paid_on=?"),
    ("📸", "new photo", "SELECT COUNT(*) FROM photos WHERE local_date=?"),
    ("💛", "thank-you", "SELECT COUNT(*) FROM thanks WHERE local_date=?"),
)
PLURALS = {"meal cooked": "meals cooked", "bill paid": "bills paid"}


def lines(conn, today: date) -> list[str]:
    """[] when there is nothing to say: a quiet day with nothing planned, or everyone is away."""
    if away.household_away(conn, today):
        return []
    done = []
    for emoji, word, query in DONE:
        count = conn.execute(query, (today.isoformat(),)).fetchone()[0]
        if count:
            done.append(f"{emoji} {count} {word if count == 1 else PLURALS.get(word, word + 's')}")
    out = [f"Today at home: {' · '.join(done)}"] if done else []
    tomorrow = today + timedelta(days=1)
    if planned := events.on_day(conn, tomorrow):
        out.append(f"📅 Tomorrow: {events.describe_line(planned[0])}")
    if dinner := meals.find(conn, tomorrow, "dinner"):
        out.append(f"🍽️ Tomorrow's dinner: {dinner['title']}")
    return out
