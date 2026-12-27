"""Index of photos posted to #photos. Discord keeps the files; we keep where they are."""
import random
from datetime import date, datetime

from . import clock, db
from .errors import UserError

MAX_BYTES = 10 * 1024 * 1024  # what a bot can re-upload to an unboosted server
TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")


def check(content_type: str | None, size: int) -> None:
    if (content_type or "").split(";")[0].lower() not in TYPES:
        raise UserError("I can keep JPG, PNG, GIF or WebP pictures.")
    if size > MAX_BYTES:
        raise UserError("That picture is over 10 MB. Try a smaller version.")


def check_project(conn, project_id: int) -> None:
    if not conn.execute("SELECT 1 FROM projects WHERE id=? AND status!='archived'", (project_id,)).fetchone():
        raise UserError("I can't find that project.")


def add(conn, channel_id: int, message_id: int, caption: str, project_id: int | None, user_id: int, now: datetime,
        wilson: bool = False) -> int:
    with db.tx(conn):
        if project_id is not None:
            check_project(conn, project_id)
        return conn.execute(
            "INSERT INTO photos(channel_id,message_id,caption,project_id,added_by,local_date,wilson) VALUES(?,?,?,?,?,?,?)",
            (channel_id, message_id, caption.strip(), project_id, user_id, clock.household_day(now).isoformat(), wilson)).lastrowid


def get(conn, photo_id: int):
    return conn.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()


def ids(conn, project_id: int | None = None, wilson: bool = False) -> list[int]:
    """Photos we can still show, newest first."""
    rows = conn.execute("SELECT id FROM photos WHERE missing=0 AND (? IS NULL OR project_id=?) AND wilson>=? ORDER BY id DESC",
                        (project_id, project_id, wilson))
    return [row[0] for row in rows]


def pick_random(conn, wilson: bool = False):
    found = ids(conn, wilson=wilson)
    return get(conn, random.choice(found)) if found else None


def mark_missing(conn, photo_id: int) -> None:
    conn.execute("UPDATE photos SET missing=1 WHERE id=?", (photo_id,))


def summary(conn, today: date) -> list[str]:
    count = conn.execute("SELECT COUNT(*) FROM photos WHERE missing=0 AND local_date=?", (today.isoformat(),)).fetchone()[0]
    return [f"📸 {count} new {'photo' if count == 1 else 'photos'} today"] if count else []
