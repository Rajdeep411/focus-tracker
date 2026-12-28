import os
import time
from datetime import date, datetime

import pytest

from focustracker import progress
from focustracker.store import DEFAULT_NAME, Store


class Clock:
    def __init__(self, when):
        self.set(when)

    def set(self, when):
        self.now = datetime.fromisoformat(when).timestamp()

    def forward(self, minutes):
        self.now += minutes * 60

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock("2026-12-23 09:00")  # a Wednesday


@pytest.fixture
def store(tmp_path, clock):
    s = Store(tmp_path / "t.db", clock)
    yield s
    s.close()


@pytest.fixture
def new_york():
    old = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    yield
    os.environ.pop("TZ") if old is None else os.environ.update(TZ=old)
    time.tzset()


def log(store, clock, when, minutes, name="Work"):
    clock.set(when)
    store.start(name)
    clock.forward(minutes)
    return store.stop()


def test_pauses_are_not_counted(store, clock):
    store.start("Write", "chapter 1", 25 * 60)
    clock.forward(10)
    store.pause()
    clock.forward(60)
    assert store.active().seconds == 600
    store.resume()
    clock.forward(5)
    saved = store.stop()
    assert (saved.name, saved.description, saved.seconds) == ("Write", "chapter 1", 900)
    assert store.active() is None


def test_stop_while_paused(store, clock):
    store.start("Write")
    clock.forward(10)
    store.pause()
    clock.forward(10)
    assert store.stop().seconds == 600


def test_running_timer_survives_restart(store, clock):
    store.start("Write")
    clock.forward(7)
    again = Store(store.path, clock)
    assert again.active().seconds == 420
    again.close()


def test_only_one_session_at_a_time(store):
    store.start("One")
    with pytest.raises(ValueError):
        store.start("Two")


def test_keep_only_target_across_a_pause(store, clock):
    store.start("Write", target_seconds=25 * 60)
    clock.forward(20)
    store.pause()
    clock.forward(5)
    store.resume()
    clock.forward(90)
    assert store.active().overtime == 85 * 60
    assert store.stop(keep_seconds=25 * 60).seconds == 25 * 60


def test_empty_session_is_not_saved(store):
    store.start("Oops")
    assert store.stop() is None
    assert store.names() == []


def test_clock_moved_back(store, clock):
    store.start("Write")
    clock.forward(-30)
    assert store.active().seconds == 0
    assert store.stop() is None


def test_edit_shorten_delete(store, clock):
    s = log(store, clock, "2026-12-23 09:00", 60)
    store.edit(s.id, "  ", "notes")
    store.shorten(s.id, 1800)
    got = store.get(s.id)
    assert (got.name, got.description, got.seconds) == (DEFAULT_NAME, "notes", 1800)
    store.delete(s.id)
    assert store.get(s.id) is None
    assert progress.load(store, progress.DAY, date(2026, 12, 23)).total == 0


def test_midnight_splits_between_days(store, clock):
    log(store, clock, "2026-12-22 23:30", 90)
    mon, tue = (progress.load(store, "day", date(2026, 12, d)) for d in (22, 23))
    assert mon.total == 1800 and mon.buckets[23] == 1800
    assert tue.total == 3600 and tue.buckets[0] == 3600


def test_week_and_month(store, clock):
    log(store, clock, "2026-11-30 10:00", 10)  # Monday, previous month
    log(store, clock, "2026-12-01 10:00", 20)
    log(store, clock, "2026-12-21 10:00", 30, "Read")
    log(store, clock, "2026-12-27 10:00", 40)  # Sunday
    week = progress.load(store, "week", date(2026, 12, 23))
    assert (week.start, week.end) == (date(2026, 12, 21), date(2026, 12, 28))
    assert week.buckets == [1800, 0, 0, 0, 0, 0, 2400]
    assert week.by_name == [("Work", 2400), ("Read", 1800)]
    month = progress.load(store, "month", date(2026, 12, 5))
    assert len(month.buckets) == 31 and month.total == 90 * 60 and month.active_days == 3
    assert [s.name for s in month.sessions] == ["Work", "Read", "Work"]


def test_current_period_compares_to_same_point(store, clock):
    log(store, clock, "2026-12-15 10:00", 30)  # Tuesday last week
    log(store, clock, "2026-12-18 10:00", 60)  # Friday last week
    clock.set("2026-12-23 12:00")
    assert progress.load(store, "week", date(2026, 12, 23)).previous == 30 * 60
    clock.set("2027-01-10 12:00")
    assert progress.load(store, "week", date(2026, 12, 23)).previous == 90 * 60


def test_shift():
    assert progress.shift("month", date(2026, 1, 31), 1) == date(2026, 2, 1)
    assert progress.shift("month", date(2026, 3, 31), -1) == date(2026, 2, 28)
    assert progress.shift("week", date(2026, 12, 23), 1) == date(2026, 12, 28)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs tzset")
@pytest.mark.parametrize("day, hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_clock_change_days(new_york, tmp_path, day, hours):
    clock = Clock(f"{day} 00:00")
    store = Store(tmp_path / "dst.db", clock)
    store.start("All day")
    clock.forward(48 * 60)
    store.stop()
    result = progress.load(store, "day", day)
    assert result.total == hours * 3600
    store.close()
