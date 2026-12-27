"""Daily copies of the database, made with sqlite's online backup so a running bot is safe to copy."""
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

KEEP = 14


def backup(db_path, day: date, keep: int = KEEP) -> Path | None:
    """Write backups/homebase-DAY.db beside the database and prune old ones.

    Opens its own connections, so it can run in a thread. A copy that already exists for the day is left
    alone: a restart after something went wrong must not overwrite the good one. None if nothing to copy.
    """
    source = Path(db_path)
    if str(db_path) == ":memory:" or not source.exists():
        return None
    folder = source.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"homebase-{day.isoformat()}.db"
    if not target.exists():
        temp = target.with_suffix(".tmp")
        temp.unlink(missing_ok=True)
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(temp)) as dst:
            src.backup(dst)
        temp.replace(target)
    for old in sorted(folder.glob("homebase-????-??-??.db"))[:-keep]:
        old.unlink()
    return target
