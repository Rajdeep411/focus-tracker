"""Saves sessions in a SQLite file.

A session holds one or more segments. Pausing closes the current segment and
resuming opens a new one, so paused time is never counted. Because the start
time is on disk, a running timer survives closing the app.

All times are Unix timestamps in whole seconds.

The file lives in the user's home folder, not in the app's folder, so replacing
the app leaves it alone. When a new version of the app needs a different layout,
add a step to the end of MIGRATIONS. Never edit a step that has been released.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DEFAULT_NAME = "Untitled session"

# Step N takes a file from layout N to layout N + 1. Each step is a tuple of
# single SQL statements. The file records its layout in PRAGMA user_version.
MIGRATIONS: list[tuple[str, ...]] = [
    (
        """CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            target_seconds INTEGER,
            status TEXT NOT NULL CHECK (status IN ('running', 'paused', 'done'))
        )""",
        # At most one session can be running or paused.
        """CREATE UNIQUE INDEX IF NOT EXISTS one_active_session
            ON sessions ((1)) WHERE status != 'done'""",
        """CREATE TABLE IF NOT EXISTS segments (
            id INTEGER PRIMARY KEY,
            session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            started_at INTEGER NOT NULL,
            ended_at INTEGER
        )""",
        "CREATE INDEX IF NOT EXISTS segments_by_session ON segments (session_id)",
        "CREATE INDEX IF NOT EXISTS segments_by_start ON segments (started_at)",
    ),
]

DAILY_BACKUPS = 14


class NewerDataError(Exception):
    """The file was written by a newer version of the app."""


@dataclass(frozen=True)
class Session:
    id: int
    name: str
    description: str
    target_seconds: int | None
    status: str
    seconds: int

    @property
    def overtime(self) -> int:
        """Seconds past the target, or 0."""
        if self.target_seconds is None:
            return 0
        return max(0, self.seconds - self.target_seconds)


@dataclass(frozen=True)
class Segment:
    session_id: int
    name: str
    description: str
    status: str
    start: int
    end: int


def default_path() -> Path:
    override = os.environ.get("FOCUS_TRACKER_DB")
    return Path(override) if override else Path.home() / ".focus-tracker" / "sessions.db"


class Store:
    def __init__(self, path: Path | str | None = None, clock=time.time):
        path = Path(path) if path else default_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._clock = clock
        self._db = sqlite3.connect(path)
        try:
            self._upgrade()
        except BaseException:
            self._db.close()
            raise
        # Turned on after upgrading, so that a step that rebuilds the sessions
        # table can't cascade into deleting segments.
        self._db.execute("PRAGMA foreign_keys = ON")
        self._back_up_daily()

    def close(self) -> None:
        self._db.close()

    def now(self) -> int:
        return int(self._clock())

    # Upgrades and backups

    def _upgrade(self) -> None:
        """Bring the file up to the current layout, or leave it exactly as it was."""
        version = self._layout()
        if version > len(MIGRATIONS):
            raise NewerDataError(self.path)
        if version == len(MIGRATIONS):
            return
        if self._has_sessions():
            # If this copy can't be made, the error stops the upgrade.
            stamp = datetime.fromtimestamp(self.now()).strftime("%Y-%m-%d-%H%M%S")
            self._back_up(f"before-upgrade-{stamp}.db")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            # Read again under the lock, in case another window just upgraded.
            for step in MIGRATIONS[self._layout():]:
                for statement in step:
                    self._db.execute(statement)
            self._db.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise

    def _layout(self) -> int:
        return self._db.execute("PRAGMA user_version").fetchone()[0]

    def _has_sessions(self) -> bool:
        table = self._db.execute("SELECT 1 FROM sqlite_master WHERE name = 'sessions'").fetchone()
        return bool(table and self._db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone())

    def _back_up_daily(self) -> None:
        """Copy the file on the first launch of each day and keep the newest copies."""
        name = f"daily-{datetime.fromtimestamp(self.now()):%Y-%m-%d}.db"
        try:
            if self._has_sessions() and not (self.backup_folder / name).exists():
                self._back_up(name)
                for old in sorted(self.backup_folder.glob("daily-*.db"))[:-DAILY_BACKUPS]:
                    old.unlink()
        except (OSError, sqlite3.Error) as error:
            # A full disk shouldn't stop someone from using the timer.
            print(f"Could not make today's backup: {error}", file=sys.stderr)

    @property
    def backup_folder(self) -> Path:
        return self.path.parent / "backups"

    def _back_up(self, name: str) -> None:
        self.backup_folder.mkdir(exist_ok=True)
        unfinished = self.backup_folder / f"{name}.part"
        unfinished.unlink(missing_ok=True)
        with closing(sqlite3.connect(unfinished)) as copy:
            self._db.backup(copy)
        unfinished.replace(self.backup_folder / name)

    # Timer

    def active(self) -> Session | None:
        """The running or paused session, if there is one."""
        row = self._db.execute("SELECT id FROM sessions WHERE status != 'done'").fetchone()
        return self.get(row[0]) if row else None

    def get(self, session_id: int) -> Session | None:
        row = self._db.execute(
            """SELECT s.id, s.name, s.description, s.target_seconds, s.status,
                      COALESCE(SUM(MAX(0, COALESCE(g.ended_at, ?) - g.started_at)), 0)
               FROM sessions s LEFT JOIN segments g ON g.session_id = s.id
               WHERE s.id = ? GROUP BY s.id""",
            (self.now(), session_id),
        ).fetchone()
        return Session(*row) if row else None

    def start(self, name: str, description: str = "", target_seconds: int | None = None) -> Session:
        if self.active():
            raise ValueError("A session is already in progress.")
        with self._db:
            session_id = self._db.execute(
                "INSERT INTO sessions (name, description, target_seconds, status)"
                " VALUES (?, ?, ?, 'running')",
                (_clean_name(name), description.strip(), target_seconds),
            ).lastrowid
            self._open_segment(session_id)
        return self.get(session_id)

    def pause(self) -> None:
        session = self.active()
        if session and session.status == "running":
            with self._db:
                self._close_segment(session.id)
                self._set_status(session.id, "paused")

    def resume(self) -> None:
        session = self.active()
        if session and session.status == "paused":
            with self._db:
                self._open_segment(session.id)
                self._set_status(session.id, "running")

    def stop(self, keep_seconds: int | None = None) -> Session | None:
        """Finish the active session and save it.

        keep_seconds saves only the first part, for when the timer was left
        running. Returns None if there was nothing long enough to save.
        """
        session = self.active()
        if not session:
            return None
        with self._db:
            self._close_segment(session.id)
            self._set_status(session.id, "done")
            if keep_seconds is not None:
                self._shorten(session.id, keep_seconds)
            saved = self.get(session.id)
            if saved.seconds < 1:
                self._delete(session.id)
                return None
        return saved

    # Saved sessions

    def edit(self, session_id: int, name: str, description: str) -> None:
        with self._db:
            self._db.execute(
                "UPDATE sessions SET name = ?, description = ? WHERE id = ?",
                (_clean_name(name), description.strip(), session_id),
            )

    def shorten(self, session_id: int, seconds: int) -> None:
        """Cut a saved session down to its first `seconds` seconds."""
        if seconds < 1:
            raise ValueError("A session must be at least one second long.")
        with self._db:
            self._shorten(session_id, seconds)

    def delete(self, session_id: int) -> None:
        with self._db:
            self._delete(session_id)

    def names(self) -> list[str]:
        """Names used before, most recent first."""
        rows = self._db.execute("SELECT name FROM sessions GROUP BY name ORDER BY MAX(id) DESC")
        return [name for (name,) in rows if name != DEFAULT_NAME]

    def segments_between(self, start: int, end: int) -> list[Segment]:
        """Worked time inside [start, end), cut to fit, oldest first."""
        now = self.now()
        rows = self._db.execute(
            """SELECT s.id, s.name, s.description, s.status,
                      MAX(g.started_at, ?), MIN(COALESCE(g.ended_at, ?), ?)
               FROM segments g JOIN sessions s ON s.id = g.session_id
               WHERE g.started_at < ? AND COALESCE(g.ended_at, ?) > ?
               ORDER BY g.started_at""",
            (start, now, end, end, now, start),
        )
        return [Segment(*row) for row in rows]

    # Helpers. Callers hold the transaction.

    def _open_segment(self, session_id: int) -> None:
        self._db.execute(
            "INSERT INTO segments (session_id, started_at) VALUES (?, ?)",
            (session_id, self.now()),
        )

    def _close_segment(self, session_id: int) -> None:
        # MAX guards against the computer's clock being moved back.
        self._db.execute(
            "UPDATE segments SET ended_at = MAX(started_at, ?)"
            " WHERE session_id = ? AND ended_at IS NULL",
            (self.now(), session_id),
        )

    def _set_status(self, session_id: int, status: str) -> None:
        self._db.execute("UPDATE sessions SET status = ? WHERE id = ?", (status, session_id))

    def _shorten(self, session_id: int, seconds: int) -> None:
        with closing(self._db.cursor()) as cur:
            rows = cur.execute(
                "SELECT id, started_at, ended_at FROM segments"
                " WHERE session_id = ? ORDER BY started_at, id",
                (session_id,),
            ).fetchall()
            left = seconds
            for segment_id, started, ended in rows:
                if left <= 0:
                    cur.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
                    continue
                length = min(ended - started, left)
                cur.execute(
                    "UPDATE segments SET ended_at = ? WHERE id = ?", (started + length, segment_id)
                )
                left -= length

    def _delete(self, session_id: int) -> None:
        self._db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def _clean_name(name: str) -> str:
    return " ".join(name.split()) or DEFAULT_NAME
