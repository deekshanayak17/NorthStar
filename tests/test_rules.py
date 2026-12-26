from datetime import date, datetime, timedelta

import pytest

from northstar.rules import LATE, MORNING, oath_day, oath_kind, replay
from northstar.typing_check import problem

START = date(2027, 1, 1)


def run(pattern):
    """M morning, L late, . missed. The last character is today."""
    kinds = {"M": MORNING, "L": LATE}
    oaths = {START + timedelta(i): kinds[c] for i, c in enumerate(pattern) if c in kinds}
    return replay(START, START + timedelta(len(pattern) - 1), oaths)


@pytest.mark.parametrize("pattern, percent, streak", [
    (".", 10, 0),
    ("MM", 10, 2),
    ("MMM", 10.5, 3),
    ("MMMMMM", 11.25, 6),
    ("MMMMMMMMM", 12.25, 9),
    ("M" * 12, 13.25, 12),
    ("MMM..", 10.5, 0),            # one day missed, today still open
    ("MMM....", 5.5, 0),           # three missed, today still open
    ("MMM...M", 5.5, 1),
    ("MMM.......", 0.5, 0),        # six missed
    ("MMM...MMM", 11, 3),        # comeback: 5.5 + 5 won back + 0.5
    ("MMM......MMM", 11, 3),     # comeback after two drops: 0.5 + 10 + 0.5
    ("MMM...MM.MMM", 11, 3),     # a broken comeback can start over
    ("MMMMMM.MMM", 11.75, 3),       # bonus restarts at +0.5 after a broken streak
    ("MML", 10, 3),              # late keeps the streak, adds nothing
    ("MMLM", 10.5, 4),
    ("LLLLLL", 10, 6),
    ("MMM..M..M", 10.5, 1),        # misses must be in a row
    ("....", 10, 0),             # first day never counts as missed: 2 missed
    (".....", 5, 0),
    ("." * 30, 0, 0),
    ("M" * 272, 99.25, 272),
    ("M" * 273, 100, 273),
    ("M" * 365, 100, 365),
])
def test_percent_and_streak(pattern, percent, streak):
    state = run(pattern)
    assert (state.percent, state.streak) == (percent, streak)


def test_win_back_is_only_what_was_really_lost():
    state = run("." * 30)
    assert state.to_win_back == 10
    assert run("." * 30 + "MMM").percent == 10.5


@pytest.mark.parametrize("hour, minute, day, kind", [
    (3, 59, 9, LATE), (4, 0, 10, MORNING), (11, 59, 10, MORNING),
    (12, 0, 10, LATE), (23, 59, 10, LATE), (0, 30, 9, LATE),
])
def test_day_and_morning(hour, minute, day, kind):
    now = datetime(2027, 1, 10, hour, minute)
    assert (oath_day(now), oath_kind(now)) == (date(2027, 1, day), kind)


def test_typing_rules():
    wish = "I will run a marathon"
    assert problem(wish, "i will  run a marathon ", 5, 21) is None
    assert problem("I’ll do it", "I'll do it", 5, 10) is None
    assert "match" in problem(wish, "I will run", 5, 10)
    assert "fast" in problem(wish, wish, 0.1, 21)
    assert "fast" in problem(wish, wish, 5, 1)


@pytest.mark.parametrize("days", [3, 4, 5, 10, 30, 50, 90, 365, 3650])
@pytest.mark.parametrize("first", [MORNING, LATE, None])
def test_a_perfect_run_reaches_100_by_the_target_and_not_long_before(days, first):
    target = START + timedelta(days)
    oaths = {START + timedelta(i): MORNING for i in range(1, days + 1)}
    if first:
        oaths[START] = first
    assert replay(START, target, oaths, target).percent == 100
    assert replay(START, target - timedelta(3), oaths, target).percent < 100


def test_a_drop_fits_the_goal_but_is_capped():
    def drop(days):
        return -replay(START, START + timedelta(4), {}, START + timedelta(days)).percent + 10
    assert drop(30) == 10                      # cannot fall below 0
    assert 3 < drop(365) < 4
    month = {START + timedelta(i): MORNING for i in range(12)}
    target = START + timedelta(30)
    high = replay(START, START + timedelta(11), month, target).percent
    assert high - replay(START, START + timedelta(15), month, target).percent == pytest.approx(15)
