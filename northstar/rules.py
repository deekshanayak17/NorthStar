"""The streak and success % rules.

Everything is worked out by replaying the days since a wish started, so there
is no nightly job that could be missed and nothing stored that can drift.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

MORNING = "morning"
LATE = "late"

DAY_STARTS_HOUR = 4   # a new oath day begins at 4 AM
MORNING_ENDS_HOUR = 12

START_PERCENT = 10
STREAK_LENGTH = 3
# Sizes of the first, second and every later back-to-back rise, relative to each
# other. They are scaled so that a perfect run reaches 100% on the target date.
GAINS = (0.5, 0.75, 1)
MISS_LIMIT = 3
LOSS = 5              # a drop undoes about five rises...
MAX_LOSS = 15         # ...but never takes more than this many %
MIN_DAYS_TO_TARGET = 3  # leaves time for one full streak, even after a late start


def scale(started: date, target: date | None, oaths: dict[date, str]) -> float:
    if target is None:
        return 1  # about nine months to 100%
    mornings = (target - started).days + (oaths.get(started) == MORNING)
    rises = max(1, mornings // STREAK_LENGTH)
    total = sum(GAINS[:rises]) + max(0, rises - len(GAINS)) * GAINS[-1]
    return (100 - START_PERCENT) / total


@dataclass
class State:
    percent: float = START_PERCENT
    streak: int = 0          # days in a row with an oath (late ones keep it alive)
    best_streak: int = 0
    mornings: int = 0        # morning oaths in the current streak
    missed: int = 0          # days missed in a row, not counting today
    to_win_back: float = 0   # % lost that a comeback would restore
    total: int = 0
    done_today: str | None = None
    scale: float = 1

    @property
    def streak_step(self):
        """Mornings done toward the next rise, 0 to 2."""
        return self.mornings % STREAK_LENGTH

    @property
    def next_gain(self):
        return GAINS[min(self.mornings // STREAK_LENGTH, len(GAINS) - 1)] * self.scale

    @property
    def next_loss(self):
        return min(LOSS * self.scale, MAX_LOSS, self.percent)


def oath_day(local: datetime) -> date:
    return (local.replace(tzinfo=None) - timedelta(hours=DAY_STARTS_HOUR)).date()


def oath_kind(local: datetime) -> str:
    return MORNING if DAY_STARTS_HOUR <= local.hour < MORNING_ENDS_HOUR else LATE


def replay(started: date, today: date, oaths: dict[date, str],
           target: date | None = None) -> State:
    s = State(scale=scale(started, target, oaths))
    day = started
    while day <= today:
        kind = oaths.get(day)
        if kind:
            s.missed = 0
            s.streak += 1
            s.total += 1
            s.best_streak = max(s.best_streak, s.streak)
            if kind == MORNING:
                gain = s.next_gain
                s.mornings += 1
                if s.mornings % STREAK_LENGTH == 0:
                    s.percent = min(100, s.percent + gain + s.to_win_back)
                    s.to_win_back = 0
        elif day not in (started, today):
            # The day a wish starts is never a miss, and today is not over yet.
            s.streak = s.mornings = 0
            s.missed += 1
            if s.missed % MISS_LIMIT == 0:
                lost = s.next_loss
                s.percent -= lost
                s.to_win_back += lost
        day += timedelta(days=1)
    s.percent, s.to_win_back = round(s.percent, 6), round(s.to_win_back, 6)
    s.done_today = oaths.get(today)
    return s
