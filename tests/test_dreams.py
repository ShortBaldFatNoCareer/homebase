from datetime import date, datetime, timedelta

import pytest
from PIL import Image

from homebase import scrapbook
from homebase.core import away, db, dreams, points

from .conftest import ANN, BEN, TZ

START = date(2027, 1, 11)


def good_day(conn, day, amount=40, user_id=ANN, category="chore"):
    points.earn(conn, user_id, amount, category, f"{category}:{user_id}:{day}", "", datetime(day.year, day.month, day.day, 12, tzinfo=TZ))


def nights(conn):
    return [tuple(row) for row in conn.execute("SELECT place, find FROM dreams ORDER BY day")]


def dream_for(conn, count, start=START):
    for i in range(count):
        good_day(conn, start + timedelta(days=i))
        dreams.settle(conn, start + timedelta(days=i))


def test_the_target_follows_who_is_home(conn):
    assert dreams.target(conn, START) == 40
    away.add(conn, BEN, START, START, START)
    assert dreams.target(conn, START) == 20
    good_day(conn, START, 20)
    dreams.settle(conn, START)
    assert len(nights(conn)) == 1
    away.add(conn, None, START, START, START)
    assert dreams.target(conn, START) is None and dreams.line(conn, START) is None


def test_nobody_home_means_no_dream(conn):
    away.add(conn, None, START, START, START)
    good_day(conn, START, 100)
    dreams.settle(conn, START)
    assert nights(conn) == []


def test_bonuses_do_not_count_toward_a_dream(conn):
    good_day(conn, START, 39)
    good_day(conn, START, 25, category="bonus")
    dreams.settle(conn, START)
    assert nights(conn) == []
    good_day(conn, START, 1, BEN)
    dreams.settle(conn, START)
    assert len(nights(conn)) == 1


def test_one_dream_a_night_and_undoing_never_takes_it_away(conn, now):
    dream_for(conn, 1)
    kept = nights(conn)
    assert len(kept) == 1
    dreams.mark_told(conn, START.isoformat())
    for _ in range(3):
        dreams.settle(conn, START)
    points.reverse(conn, f"chore:{ANN}:{START}", "undo", now)
    dreams.settle(conn, START)
    assert nights(conn) == kept and dreams.untold(conn) is None


def test_ten_new_postcards_then_every_find_then_return_visits(conn):
    dream_for(conn, 120)
    seen = nights(conn)
    assert len(seen) == 120
    for start in range(0, 40, 10):
        assert {place for place, _ in seen[start:start + 10]} == set(dreams.PLACES), start
    assert len(set(seen[:40])) == dreams.TOTAL == 40
    assert all(before[0] != after[0] for before, after in zip(seen, seen[1:]))


def test_the_same_days_always_bring_the_same_dreams(conn):
    dream_for(conn, 12)
    other = db.connect(":memory:")
    other.execute("INSERT INTO members(user_id,name,joined_at) VALUES(?,'Ann','2027-01-01')", (ANN,))
    dream_for(other, 12)
    assert nights(conn) == nights(other)
    other.close()


def test_only_the_newest_untold_dream_is_told(conn):
    assert dreams.untold(conn) is None
    dream_for(conn, 3)
    assert dreams.untold(conn)["day"] == "2027-01-13"
    dreams.mark_told(conn, "2027-01-13")
    assert dreams.untold(conn) is None


def test_the_dashboard_line(conn):
    good_day(conn, START, 15)
    assert dreams.line(conn, START) == "🌙 To a good dream tonight: 15 of 40 pts\n▰▰▰▱▱▱▱▱▱▱"
    good_day(conn, START, 25, BEN)
    assert dreams.line(conn, START) == "🌙 Wilson has earned a lovely dream for tonight"


def test_places_are_complete():
    assert len(dreams.PLACES) == 10
    assert len({find for place in dreams.PLACES.values() for find in place.finds}) == 40
    for code, place in dreams.PLACES.items():
        assert len(place.finds) == scrapbook.FINDS and place.line.startswith("Wilson") and "—" not in place.line, code


@pytest.mark.skipif(not dreams.ASSETS.is_dir(), reason="the postcards arrive in their own pull request")
def test_every_place_has_its_postcard():
    for code in dreams.PLACES:
        assert dreams.picture(code).is_file(), code


@pytest.mark.parametrize("counts", [[0] * 10, [4, 0, 1, 0, 2, 0, 3, 0, 0, 1], [4] * 10])
def test_scrapbook_picture(postcards, counts):
    page = Image.open(scrapbook.page([(dreams.picture(code), count) for code, count in zip(dreams.PLACES, counts)])).convert("RGB")
    assert page.width == 1200
    middles = [(210 + 390 * column, 142 + 300 * row) for row in range(3) for column in range(3)] + [(600, 1042)]
    for (x, y), count, colour in zip(middles, counts, postcards.values()):
        card = page.getpixel((x, y))
        assert (card == colour) == bool(count), (x, y)
        dots = [page.getpixel((x + offset, y + 138)) for offset in (-54, -18, 18, 54)]
        assert sum(r > 200 and b < 100 for r, _, b in dots) == count


def test_a_database_from_the_last_release_keeps_its_rows(tmp_path, monkeypatch):
    path = tmp_path / "home.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:4])
        old = db.connect(path)
        old.execute("INSERT INTO members(user_id,name,joined_at) VALUES(?,'Ann','2027-01-01')", (ANN,))
        good_day(old, START, 30)
        old.execute("INSERT INTO notes(sender,text,created_at) VALUES(?,'hi','x')", (ANN,))
        assert old.execute("PRAGMA user_version").fetchone()[0] == 4
        old.close()
    for _ in range(2):  # opening it again changes nothing
        new = db.connect(path)
        assert points.balance(new, ANN) == 30 and new.execute("SELECT text FROM notes").fetchone()[0] == "hi"
        assert dreams.untold(new) is None and new.execute("SELECT COUNT(*) FROM thanks").fetchone()[0] == 0
        new.close()
