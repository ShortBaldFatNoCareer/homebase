from datetime import date, timedelta

from homebase.core import agenda, away, bills, events

from .conftest import ANN

TODAY = date(2027, 1, 13)


def test_a_repeat_is_listed_once_and_drawn_every_time(conn):
    events.add(conn, "Walk", TODAY, TODAY, at="7am", rule="daily")
    events.add(conn, "Yoga", TODAY, TODAY, at="6pm", rule="weekly:mon,thu")
    bills.add(conn, "Rent", 120000, "monthly:15", TODAY)
    away.add(conn, None, TODAY - timedelta(days=1), TODAY + timedelta(days=1), TODAY)
    away.add(conn, ANN, TODAY + timedelta(days=9), TODAY + timedelta(days=9), TODAY)
    last = TODAY + timedelta(days=40)
    assert agenda.ahead(conn, TODAY, TODAY, last) == [
        (TODAY, "🧳 Everyone away until Thu Jan 14"),
        (TODAY, "7:00 AM Walk · every day"),
        (date(2027, 1, 14), "6:00 PM Yoga · every Mon, Thu"),
        (date(2027, 1, 15), "🧾 Rent"),
        (date(2027, 1, 22), "🧳 Ann away")]
    days = agenda.by_day(conn, TODAY, last)
    assert days[date(2027, 1, 14)] == [("event", "Yoga"), ("event", "Walk"), ("away", "Everyone away")]  # every day comes last
    assert days[date(2027, 2, 15)] == [("event", "Yoga"), ("bill", "Rent"), ("event", "Walk")]
    assert agenda.by_day(conn, TODAY - timedelta(days=30), TODAY - timedelta(days=2)) == {}


def test_only_the_room_counts_down_to_what_is_far_off(conn):
    events.add(conn, "Concert", date(2027, 6, 1), TODAY, countdown=True)
    last = date(2027, 1, 31)
    assert agenda.ahead(conn, TODAY, TODAY, last) == []
    assert agenda.ahead(conn, TODAY, TODAY, last, countdowns=True) == [(date(2027, 6, 1), "⏳ Concert · 139 days to go")]


def test_the_page_never_looks_nearly_over():
    day = date(2027, 1, 1)
    while day.year < 2029:
        title, first, weeks = agenda.room_page(day)
        end = first + timedelta(days=7 * weeks - 1)
        assert first.weekday() == 6 and first <= day and 4 <= weeks <= 6
        assert (end - day).days >= 7, day
        day += timedelta(days=1)
    assert agenda.room_page(date(2027, 1, 24)) == ("January 2027", date(2026, 12, 27), 6)
    assert agenda.room_page(date(2027, 12, 27)) == ("Dec / Jan 2028", date(2027, 12, 26), 5)
    assert agenda.room_page(date(2027, 1, 31))[0] == "Jan / Feb 2027"  # its five weeks end in March
    assert agenda.month_page(date(2026, 2, 1)) == ("February 2026", date(2026, 2, 1), 4)
