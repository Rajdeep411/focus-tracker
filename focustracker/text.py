"""Turns times and dates into words."""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import QDate, QDateTime, QLocale, QTime


def duration(seconds: int) -> str:
    minutes = seconds // 60
    if minutes < 1:
        return "0 min" if seconds < 1 else "under 1 min"
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def clock(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes:02}:{secs:02}"


def _twelve_hour() -> bool:
    return "a" in QLocale().timeFormat(QLocale.FormatType.ShortFormat).lower()


def time_of_day(stamp: int) -> str:
    moment = QDateTime.fromSecsSinceEpoch(stamp).time()
    return moment.toString("h:mm ap" if _twelve_hour() else "HH:mm")


def hour(h: int) -> str:
    return QTime(h % 24, 0).toString("h ap" if _twelve_hour() else "HH:00")


def day(value: date, pattern: str) -> str:
    """`pattern` uses Qt's date codes, such as 'ddd d MMM'."""
    return QLocale().toString(QDate(value.year, value.month, value.day), pattern)


def day_of(stamp: int) -> date:
    return datetime.fromtimestamp(stamp).date()
