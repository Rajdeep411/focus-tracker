"""Updating the app must never lose saved sessions."""

import sqlite3
from contextlib import closing

import pytest

from focustracker import store as module
from focustracker.store import DAILY_BACKUPS, NewerDataError, Store
from test_tracker import Clock, log


@pytest.fixture
def clock():
    return Clock("2026-12-23 09:00")


@pytest.fixture
def path(tmp_path, clock):
    path = tmp_path / "sessions.db"
    store = Store(path, clock)
    log(store, clock, "2026-12-23 09:00", 25, "Client report")
    log(store, clock, "2026-12-23 10:00", 50, "Reading")
    store.start("Still running")
    store.close()
    return path


def contents(path):
    with closing(sqlite3.connect(path)) as db:
        return [db.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()
                for t in ("sessions", "segments")]


def backups(path, kind):
    return sorted((path.parent / "backups").glob(f"{kind}-*.db"))


# Rebuilds the sessions table, the kind of change most likely to lose data.
REBUILD = (
    "CREATE TABLE rebuilt (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
    " description TEXT NOT NULL DEFAULT '', target_seconds INTEGER, status TEXT NOT NULL,"
    " tag TEXT NOT NULL DEFAULT '')",
    "INSERT INTO rebuilt SELECT id, name, description, target_seconds, status, '' FROM sessions",
    "DROP TABLE sessions",
    "ALTER TABLE rebuilt RENAME TO sessions",
)


def test_upgrade_keeps_everything_and_backs_up_first(path, clock, monkeypatch):
    before = contents(path)
    monkeypatch.setattr(module, "MIGRATIONS", module.MIGRATIONS + [REBUILD])
    store = Store(path, clock)
    assert store.active().name == "Still running"
    store.close()
    sessions, segments = contents(path)
    assert [row[:5] for row in sessions] == before[0] and segments == before[1]
    (backup,) = backups(path, "before-upgrade")
    assert contents(backup) == before


def test_failed_upgrade_changes_nothing(path, clock, monkeypatch):
    before = contents(path)
    released = module.MIGRATIONS
    monkeypatch.setattr(module, "MIGRATIONS", released + [REBUILD + ("NOT SQL",)])
    with pytest.raises(sqlite3.Error):
        Store(path, clock)
    assert contents(path) == before
    monkeypatch.setattr(module, "MIGRATIONS", released)
    Store(path, clock).close()  # the old version still opens it


def test_no_upgrade_without_a_backup(path, clock, monkeypatch):
    before = contents(path)
    (path.parent / "backups").write_text("a file where the folder should go")
    monkeypatch.setattr(module, "MIGRATIONS", module.MIGRATIONS + [REBUILD])
    with pytest.raises(OSError):
        Store(path, clock)
    assert contents(path) == before


def test_older_app_refuses_newer_data(path, clock):
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 99")
    before = path.read_bytes()
    with pytest.raises(NewerDataError):
        Store(path, clock)
    assert path.read_bytes() == before


def test_daily_backups(path, clock):
    for _ in range(DAILY_BACKUPS + 3):
        clock.forward(24 * 60)
        Store(path, clock).close()
        Store(path, clock).close()
    kept = backups(path, "daily")
    assert len(kept) == DAILY_BACKUPS
    assert contents(kept[-1]) == contents(path)


def test_timer_opens_when_backup_fails(path, clock):
    (path.parent / "backups").write_text("a file where the folder should go")
    store = Store(path, clock)
    assert store.active()
    store.close()
