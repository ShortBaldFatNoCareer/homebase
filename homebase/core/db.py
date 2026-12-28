"""SQLite connection, schema and the one transaction helper."""
import itertools
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE members (
  user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, workout_target INTEGER NOT NULL DEFAULT 3,
  next_target INTEGER, next_target_from TEXT, joined_at TEXT NOT NULL);
CREATE TABLE ledger (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, delta INTEGER NOT NULL, xp INTEGER NOT NULL DEFAULT 0,
  category TEXT NOT NULL, ref TEXT NOT NULL UNIQUE, note TEXT NOT NULL DEFAULT '',
  local_date TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX ledger_user ON ledger(user_id, local_date);
CREATE TABLE achievements (user_id INTEGER NOT NULL, code TEXT NOT NULL, earned_on TEXT NOT NULL, PRIMARY KEY(user_id, code));
CREATE TABLE away (id INTEGER PRIMARY KEY, user_id INTEGER, start TEXT NOT NULL, end TEXT NOT NULL);
CREATE TABLE job_runs (job TEXT NOT NULL, period TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(job, period));

CREATE TABLE chores (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, points INTEGER NOT NULL CHECK(points BETWEEN 1 AND 50),
  rule TEXT NOT NULL, assign TEXT NOT NULL DEFAULT 'anyone' CHECK(assign IN ('anyone','person','rotate')),
  assignee INTEGER, active INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX chores_name ON chores(name) WHERE active=1;
CREATE TABLE chore_instances (
  id INTEGER PRIMARY KEY, chore_id INTEGER NOT NULL REFERENCES chores(id), due TEXT NOT NULL,
  assignee INTEGER, status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','done','skipped','cancelled')),
  rev INTEGER NOT NULL DEFAULT 0, done_by INTEGER, split INTEGER NOT NULL DEFAULT 0, done_at TEXT, done_on TEXT,
  next_id INTEGER REFERENCES chore_instances(id));
CREATE UNIQUE INDEX chore_one_open ON chore_instances(chore_id) WHERE status='open';

CREATE TABLE rewards (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, cost INTEGER NOT NULL CHECK(cost BETWEEN 1 AND 100000),
  note TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX rewards_name ON rewards(name) WHERE active=1;
CREATE TABLE redemptions (
  id INTEGER PRIMARY KEY, reward_id INTEGER NOT NULL REFERENCES rewards(id), name TEXT NOT NULL, cost INTEGER NOT NULL,
  buyer INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','fulfilled','declined','cancelled','expired')),
  created_on TEXT NOT NULL, created_at TEXT NOT NULL, resolved_by INTEGER, resolved_at TEXT);
CREATE TABLE goals (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, target INTEGER NOT NULL CHECK(target>0),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','reached','cancelled')), created_at TEXT NOT NULL);
CREATE UNIQUE INDEX goal_one_active ON goals(status) WHERE status='active';
CREATE TABLE goal_contributions (id INTEGER PRIMARY KEY, goal_id INTEGER NOT NULL REFERENCES goals(id), user_id INTEGER NOT NULL, amount INTEGER NOT NULL CHECK(amount>0), created_at TEXT NOT NULL);

CREATE TABLE recipes (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, ingredients TEXT NOT NULL DEFAULT '[]', link TEXT NOT NULL DEFAULT '');
CREATE TABLE meals (
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, slot TEXT NOT NULL CHECK(slot IN ('breakfast','lunch','dinner')),
  title TEXT NOT NULL, recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL, cook INTEGER,
  cooked_by INTEGER, rev INTEGER NOT NULL DEFAULT 0, UNIQUE(date, slot));
CREATE TABLE groceries (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, qty TEXT NOT NULL DEFAULT '',
  added_by INTEGER, checked INTEGER NOT NULL DEFAULT 0, cleared INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE UNIQUE INDEX groceries_live ON groceries(name) WHERE cleared=0;

CREATE TABLE workouts (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, minutes INTEGER NOT NULL CHECK(minutes BETWEEN 1 AND 600), note TEXT NOT NULL DEFAULT '', local_date TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE weights (user_id INTEGER NOT NULL, local_date TEXT NOT NULL, tenths INTEGER NOT NULL, PRIMARY KEY(user_id, local_date));

CREATE TABLE bills (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, cents INTEGER NOT NULL CHECK(cents>=0), category TEXT NOT NULL DEFAULT 'Other',
  rule TEXT NOT NULL, payer INTEGER, autopay INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX bills_name ON bills(name) WHERE active=1;
CREATE TABLE bill_instances (
  id INTEGER PRIMARY KEY, bill_id INTEGER NOT NULL REFERENCES bills(id), due TEXT NOT NULL, cents INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','paid','skipped')), paid_cents INTEGER, paid_by INTEGER, paid_on TEXT,
  rev INTEGER NOT NULL DEFAULT 0, UNIQUE(bill_id, due));
CREATE TABLE events (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, date TEXT NOT NULL, time TEXT, minutes INTEGER NOT NULL DEFAULT 60,
  location TEXT NOT NULL DEFAULT '', rule TEXT NOT NULL DEFAULT 'once', note TEXT NOT NULL DEFAULT '', created_by INTEGER,
  active INTEGER NOT NULL DEFAULT 1, discord_event_id INTEGER, mirrored_date TEXT);

CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','done','archived')), created_at TEXT NOT NULL);
CREATE UNIQUE INDEX projects_name ON projects(name) WHERE status='active';
CREATE TABLE project_tasks (
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), title TEXT NOT NULL, points INTEGER NOT NULL CHECK(points BETWEEN 1 AND 20),
  done_by INTEGER, done_on TEXT, rev INTEGER NOT NULL DEFAULT 0);
CREATE TABLE photos (
  id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, message_id INTEGER NOT NULL UNIQUE, caption TEXT NOT NULL DEFAULT '',
  project_id INTEGER REFERENCES projects(id), added_by INTEGER NOT NULL, local_date TEXT NOT NULL, missing INTEGER NOT NULL DEFAULT 0);
"""

WILSON_SCHEMA = "CREATE TABLE wilson_items (code TEXT PRIMARY KEY, bought_by INTEGER NOT NULL, bought_on TEXT NOT NULL)"

CARE_SCHEMA = """
CREATE TABLE wilson_care (
  id INTEGER PRIMARY KEY, kind TEXT CHECK(kind IN ('fed','walk','groom')), user_id INTEGER NOT NULL,
  at TEXT NOT NULL, local_date TEXT NOT NULL, rev INTEGER NOT NULL DEFAULT 0, undone INTEGER NOT NULL DEFAULT 0)
"""

COZY_SCHEMA = """
CREATE TABLE notes (id INTEGER PRIMARY KEY, sender INTEGER NOT NULL, text TEXT NOT NULL, deliver_on TEXT, delivered INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
ALTER TABLE photos ADD COLUMN wilson INTEGER NOT NULL DEFAULT 0;
ALTER TABLE events ADD COLUMN countdown INTEGER NOT NULL DEFAULT 0
"""

DREAMS_SCHEMA = """
CREATE TABLE dreams (day TEXT PRIMARY KEY, place TEXT NOT NULL, find INTEGER NOT NULL, shown INTEGER NOT NULL DEFAULT 0);
CREATE TABLE thanks (message_id INTEGER PRIMARY KEY, sender INTEGER NOT NULL, local_date TEXT NOT NULL)
"""

# the grocery list became a living message like the others, so the old one is found, replaced and pinned
GROCERIES_ROOM = "UPDATE settings SET key='groceries:message' WHERE key='groceries_message'"

# split_pct is split_user's part of a bill, and no split_user means half each. What a payment left the other person owing
# is kept on the payment, so changing the split later leaves it alone and undoing the payment takes it back
SPLIT_SCHEMA = """
ALTER TABLE bills ADD COLUMN split_user INTEGER;
ALTER TABLE bills ADD COLUMN split_pct INTEGER NOT NULL DEFAULT 50 CHECK(split_pct BETWEEN 0 AND 100);
ALTER TABLE bill_instances ADD COLUMN owed_by INTEGER;
ALTER TABLE bill_instances ADD COLUMN owed_cents INTEGER NOT NULL DEFAULT 0 CHECK(owed_cents>=0);
CREATE TABLE paybacks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, from_user INTEGER NOT NULL, cents INTEGER NOT NULL CHECK(cents>0),
  created_at TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
"""

# one post holds what both did, so each can say thanks on it
THANKS_SCHEMA = """
CREATE TABLE thanks_new (message_id INTEGER NOT NULL, sender INTEGER NOT NULL, local_date TEXT NOT NULL, PRIMARY KEY (message_id, sender));
INSERT INTO thanks_new SELECT * FROM thanks;
DROP TABLE thanks;
ALTER TABLE thanks_new RENAME TO thanks
"""

# days is the length of an all-day event, and skips are the dates a series leaves out. google_events ties an event to its twin in the shared
# Google calendar: ours and theirs are what each side said when they last agreed, and theirs is empty until Google has it.
# sent is what is on its way there, so that it is known again if the answer gets lost. instance marks one occurrence that was changed by itself in Google
GOOGLE_SCHEMA = """
ALTER TABLE events ADD COLUMN days INTEGER NOT NULL DEFAULT 1;
ALTER TABLE events ADD COLUMN skips TEXT NOT NULL DEFAULT '';
CREATE TABLE google_events (
  event_id INTEGER PRIMARY KEY REFERENCES events(id), google_id TEXT NOT NULL UNIQUE, instance INTEGER NOT NULL DEFAULT 0,
  ours TEXT NOT NULL, theirs TEXT, sent TEXT, updated TEXT NOT NULL DEFAULT '');
"""

# a plan is its text, parsed when it's read. What comes next follows from the newest workout logged from it, so it isn't stored and undo needs
# nothing extra. AUTOINCREMENT so that a new plan never takes over an old one's workouts, or a new food an old one's button
PLANS_SCHEMA = """
CREATE TABLE plans (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE, name TEXT NOT NULL, body TEXT NOT NULL, weekdays TEXT NOT NULL);
ALTER TABLE workouts ADD COLUMN plan_id INTEGER;
ALTER TABLE workouts ADD COLUMN plan_day INTEGER;
CREATE TABLE lifts (
  id INTEGER PRIMARY KEY, workout_id INTEGER NOT NULL REFERENCES workouts(id) ON DELETE CASCADE, name TEXT NOT NULL COLLATE NOCASE,
  tenths INTEGER CHECK(tenths>0), unit TEXT NOT NULL CHECK(unit IN ('reps','sec','min')), counts TEXT NOT NULL);
CREATE INDEX lifts_last ON lifts(name, unit, workout_id);
CREATE TABLE foods (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, slot TEXT NOT NULL CHECK(slot IN ('breakfast','lunch','dinner','snack')),
  what TEXT NOT NULL, groups TEXT NOT NULL DEFAULT '', calories INTEGER, protein INTEGER, local_date TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX foods_day ON foods(user_id, local_date);
CREATE TABLE water (user_id INTEGER NOT NULL, local_date TEXT NOT NULL, glasses INTEGER NOT NULL, PRIMARY KEY(user_id, local_date));
CREATE TABLE fitness_prefs (user_id INTEGER PRIMARY KEY, share_plan INTEGER NOT NULL DEFAULT 1, share_food INTEGER, numbers INTEGER NOT NULL DEFAULT 0);
"""

MACROS_SCHEMA = """
ALTER TABLE foods ADD COLUMN carbs INTEGER;
ALTER TABLE foods ADD COLUMN fat INTEGER;
CREATE TABLE food_targets (user_id INTEGER PRIMARY KEY, calories INTEGER, protein INTEGER, carbs INTEGER, fat INTEGER);
"""

# servings is empty for a recipe saved before it was asked. The macros are for one serving, typed by hand. Empty ones are worked out from the ingredients
RECIPES_SCHEMA = """
ALTER TABLE recipes ADD COLUMN servings INTEGER;
ALTER TABLE recipes ADD COLUMN calories INTEGER;
ALTER TABLE recipes ADD COLUMN protein INTEGER;
ALTER TABLE recipes ADD COLUMN carbs INTEGER;
ALTER TABLE recipes ADD COLUMN fat INTEGER;
"""

MIGRATIONS = [SCHEMA, WILSON_SCHEMA, CARE_SCHEMA, COZY_SCHEMA, DREAMS_SCHEMA, GROCERIES_ROOM, SPLIT_SCHEMA,
              THANKS_SCHEMA, GOOGLE_SCHEMA, PLANS_SCHEMA, MACROS_SCHEMA, RECIPES_SCHEMA]  # append new scripts; never edit a released one


def connect(path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        conn.executescript(f"BEGIN; {script}; PRAGMA user_version={number}; COMMIT;")
    return conn


_savepoints = itertools.count()


@contextmanager
def tx(conn: sqlite3.Connection):
    """Atomic block. Nests safely. Never await inside one."""
    if conn.in_transaction:
        name = f"sp{next(_savepoints)}"
        conn.execute(f"SAVEPOINT {name}")
        commit, rollback = f"RELEASE {name}", f"ROLLBACK TO {name}; RELEASE {name}"
    else:
        conn.execute("BEGIN IMMEDIATE")
        commit, rollback = "COMMIT", "ROLLBACK"
    try:
        yield conn
    except BaseException:
        for statement in rollback.split(";"):
            conn.execute(statement)
        raise
    conn.execute(commit)


def get_setting(conn, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(conn, key: str, value) -> None:
    conn.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def members(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM members ORDER BY joined_at, user_id").fetchall()


def member_name(conn, user_id: int | None) -> str:
    row = conn.execute("SELECT name FROM members WHERE user_id=?", (user_id,)).fetchone()
    return row[0] if row else "someone"
