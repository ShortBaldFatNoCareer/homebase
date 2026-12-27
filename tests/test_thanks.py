from datetime import timedelta

from homebase.core import achievements, evening, thanks

from .conftest import ANN, BEN


def test_a_post_is_thanked_once_and_the_tuck_in_counts_the_day(conn, now):
    thanks.record(conn, 1, ANN, now)
    thanks.record(conn, 1, ANN, now)
    assert evening.lines(conn, now.date()) == ["Today at home: 💛 1 thank-you"]
    thanks.record(conn, 2, BEN, now + timedelta(hours=8))  # 2 AM still belongs to the same day
    assert evening.lines(conn, now.date()) == ["Today at home: 💛 2 thank-yous"]
    assert evening.lines(conn, now.date() + timedelta(days=1)) == []


def test_ten_thanks_is_an_achievement_for_the_one_saying_it(conn, now):
    for message in range(9):
        thanks.record(conn, message, ANN, now)
    assert achievements.check(conn, ANN, now.date()) == []
    thanks.record(conn, 9, ANN, now)
    assert achievements.check(conn, ANN, now.date()) == [achievements.ACHIEVEMENTS["thanks10"]]
    assert achievements.check(conn, ANN, now.date()) == [] == achievements.check(conn, BEN, now.date())
