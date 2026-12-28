"""Adds up saved time for a day, a week or a month."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .store import Store

DAY, WEEK, MONTH = "day", "week", "month"


@dataclass
class SessionTotal:
    id: int
    name: str
    description: str
    active: bool
    start: int
    seconds: int = 0


@dataclass
class Progress:
    kind: str
    start: date
    end: date  # first day after the period
    total: int
    buckets: list[int]  # seconds per hour for a day, per day otherwise
    by_name: list[tuple[str, int]]
    sessions: list[SessionTotal] = field(default_factory=list)  # newest first
    previous: int = 0  # the period before, up to the same point if this one is current
    is_current: bool = False

    @property
    def active_days(self) -> int:
        return sum(1 for seconds in self.buckets if seconds) if self.kind != DAY else 0


def period(kind: str, anchor: date) -> tuple[date, date]:
    """First day of the period holding `anchor`, and the first day after it."""
    if kind == DAY:
        return anchor, anchor + timedelta(days=1)
    if kind == WEEK:  # weeks run Monday to Sunday
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=7)
    start = anchor.replace(day=1)
    return start, start + timedelta(days=calendar.monthrange(start.year, start.month)[1])


def shift(kind: str, anchor: date, step: int) -> date:
    """A day in the next (step=1) or previous (step=-1) period."""
    start, end = period(kind, anchor)
    return end if step > 0 else start - timedelta(days=1)


def load(store: Store, kind: str, anchor: date) -> Progress:
    start, end = period(kind, anchor)
    segments = store.segments_between(_stamp(start), _stamp(end))
    edges = _edges(kind, start, end)

    buckets = [0] * (len(edges) - 1)
    names: dict[str, int] = {}
    sessions: dict[int, SessionTotal] = {}
    for seg in segments:
        length = seg.end - seg.start
        for i in range(len(buckets)):
            buckets[i] += max(0, min(seg.end, edges[i + 1]) - max(seg.start, edges[i]))
        names[seg.name] = names.get(seg.name, 0) + length
        item = sessions.setdefault(
            seg.session_id,
            SessionTotal(seg.session_id, seg.name, seg.description, seg.status != "done", seg.start),
        )
        item.seconds += length

    now = datetime.fromtimestamp(store.now())
    is_current = start <= now.date() < end
    prev_start, prev_end = period(kind, start - timedelta(days=1))
    prev_until = _stamp(prev_end)
    if is_current:
        elapsed = now - datetime.combine(start, datetime.min.time())
        same_point = datetime.combine(prev_start, datetime.min.time()) + elapsed
        prev_until = min(prev_until, int(same_point.timestamp()))
    previous = sum(s.end - s.start for s in store.segments_between(_stamp(prev_start), prev_until))

    return Progress(
        kind=kind,
        start=start,
        end=end,
        total=sum(buckets),
        buckets=buckets,
        by_name=sorted(names.items(), key=lambda item: (-item[1], item[0].lower())),
        sessions=sorted(sessions.values(), key=lambda s: s.start, reverse=True),
        previous=previous,
        is_current=is_current,
    )


def _stamp(day: date) -> int:
    """Local midnight as a timestamp, correct across clock changes."""
    return int(datetime(day.year, day.month, day.day).timestamp())


def _edges(kind: str, start: date, end: date) -> list[int]:
    if kind == DAY:
        hours = [datetime(start.year, start.month, start.day, h) for h in range(24)]
        return [int(h.timestamp()) for h in hours] + [_stamp(end)]
    return [_stamp(start + timedelta(days=i)) for i in range((end - start).days + 1)]
