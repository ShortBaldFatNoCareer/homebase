"""House projects: tasks worth points, capped per person per week."""
from datetime import date, datetime, timedelta

from . import clock, db, points
from .errors import UserError

WEEKLY_CAP = 60


def get(conn, project_id: int):
    row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that project.")
    return row


def listing(conn, *statuses: str) -> list:
    marks = ",".join("?" * len(statuses))
    return conn.execute(f"SELECT * FROM projects WHERE status IN ({marks}) ORDER BY id", statuses).fetchall()


def create(conn, name: str, note: str, now: datetime) -> int:
    name = name.strip()
    if not name:
        raise UserError("A project needs a name.")
    with db.tx(conn):
        if conn.execute("SELECT 1 FROM projects WHERE name=? AND status='active'", (name,)).fetchone():
            raise UserError("There's already an active project with that name.")
        return conn.execute("INSERT INTO projects(name,note,created_at) VALUES(?,?,?)",
                            (name, note.strip(), clock.utc_text(now))).lastrowid


def add_task(conn, project_id: int, title: str, points_value: int = 10) -> int:
    title = title.strip()
    if not title:
        raise UserError("A task needs a title.")
    if not 1 <= points_value <= 20:
        raise UserError("Tasks are worth 1 to 20 points.")
    with db.tx(conn):
        if get(conn, project_id)["status"] != "active":
            raise UserError("That project is already wrapped up.")
        return conn.execute("INSERT INTO project_tasks(project_id,title,points) VALUES(?,?,?)",
                            (project_id, title, points_value)).lastrowid


def get_task(conn, task_id: int):
    row = conn.execute("""SELECT t.*, p.name AS project, p.status FROM project_tasks t JOIN projects p ON p.id=t.project_id
                          WHERE t.id=?""", (task_id,)).fetchone()
    if row is None:
        raise UserError("I can't find that task.")
    return row


def tasks(conn, project_id: int) -> list:
    return conn.execute("SELECT * FROM project_tasks WHERE project_id=? ORDER BY id", (project_id,)).fetchall()


def open_tasks(conn) -> list:
    return conn.execute("""SELECT t.*, p.name AS project FROM project_tasks t JOIN projects p ON p.id=t.project_id
                           WHERE p.status='active' AND t.done_by IS NULL ORDER BY p.id, t.id""").fetchall()


def complete_task(conn, task_id: int, rev: int, user_id: int, now: datetime) -> dict:
    """Returns project_id, project, title, points (the task's worth) and paid (after the weekly cap)."""
    today = clock.household_day(now)
    with db.tx(conn):
        task = get_task(conn, task_id)
        cur = conn.execute(
            """UPDATE project_tasks SET done_by=?, done_on=? WHERE id=? AND rev=? AND done_by IS NULL
               AND project_id IN (SELECT id FROM projects WHERE status='active')""",
            (user_id, today.isoformat(), task_id, rev))
        if not cur.rowcount:
            raise UserError("That task is already done or has changed.")
        start = clock.week_start(today)
        used = points.earned(conn, start, start + timedelta(days=6), user_id, "project")
        paid = max(0, min(task["points"], WEEKLY_CAP - used))
        points.earn(conn, user_id, paid, "project", f"project:{task_id}:{rev}", f"{task['project']}: {task['title']}", now)
    return {"project_id": task["project_id"], "project": task["project"], "title": task["title"],
            "points": task["points"], "paid": paid}


def reopen_task(conn, task_id: int, now: datetime) -> None:
    with db.tx(conn):
        task = get_task(conn, task_id)
        cur = conn.execute("UPDATE project_tasks SET done_by=NULL, done_on=NULL, rev=rev+1 WHERE id=? AND rev=? AND done_by IS NOT NULL",
                           (task_id, task["rev"]))
        if not cur.rowcount:
            raise UserError("That task isn't marked done.")
        points.reverse(conn, f"project:{task_id}:{task['rev']}", f"Reopened {task['title']}", now)
        # a finished project comes back, unless its name has been taken since
        conn.execute("UPDATE OR IGNORE projects SET status='active' WHERE id=? AND status='done'", (task["project_id"],))


def finish(conn, project_id: int, archive: bool = False) -> str:
    """Mark done, or archive to shelve it. Returns the name."""
    status, allowed = ("archived", "('active','done')") if archive else ("done", "('active')")
    with db.tx(conn):
        name = get(conn, project_id)["name"]
        if not conn.execute(f"UPDATE projects SET status=? WHERE id=? AND status IN {allowed}", (status, project_id)).rowcount:
            raise UserError("That project is already wrapped up.")
    return name


def progress(conn, project_id: int) -> tuple[int, int]:
    """(tasks done, tasks total)."""
    row = conn.execute("SELECT COUNT(done_by), COUNT(*) FROM project_tasks WHERE project_id=?", (project_id,)).fetchone()
    return row[0], row[1]


def summary(conn, today: date) -> list[str]:
    out = []
    for project in listing(conn, "active"):
        done, total = progress(conn, project["id"])
        if done < total:
            out.append(f"🔨 {project['name']}: {done}/{total} tasks")
    return out
