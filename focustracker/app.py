"""The Focus Tracker window: timer on the left, progress on the right."""

from __future__ import annotations

import sys
import time
from datetime import date, timedelta

from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCompleter, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSpinBox, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import progress, text, theme
from .store import DEFAULT_NAME, NewerDataError, Session, Store
from .widgets import Bar, BarChart, ElidedLabel, RankedBars

APP_NAME = "Focus Tracker"
BREAK_MINUTES = 5
TOP_NAMES = 5


def label(value: str = "", name: str = "") -> QLabel:
    widget = QLabel(value)
    widget.setObjectName(name)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def button(value: str, name: str = "", on_click=None) -> QPushButton:
    widget = QPushButton(value)
    widget.setObjectName(name)
    widget.setAutoDefault(False)
    if on_click:
        widget.clicked.connect(lambda _checked=False: on_click())
    return widget


def confirm(parent: QWidget, title: str, detail: str, action: str) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(APP_NAME)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(title)
    box.setInformativeText(detail)
    yes = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(box.addButton(QMessageBox.StandardButton.Cancel))
    box.exec()
    return box.clickedButton() is yes


class TimerPanel(QFrame):
    """Name a session, start it, pause it and stop it."""

    changed = Signal()  # saved time may have changed
    notify = Signal(str, str)

    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self.setObjectName("timerPanel")
        self.setFixedWidth(360)
        self._break_until: float | None = None
        self._message = ""
        # A target that passed before the app opened should not sound again.
        active = store.active()
        self._alerted = active.id if active and active.overtime else None

        self.clock = label("25:00", "clock")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(self.clock.font())
        font.setFeature(QFont.Tag("tnum"), 1)  # digits keep the same width as they tick
        self.clock.setFont(font)
        self.status = label("", "muted")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(40)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 1000)
        keep_space = self.bar.sizePolicy()
        keep_space.setRetainSizeWhenHidden(True)
        self.bar.setSizePolicy(keep_space)

        self.name = QLineEdit()
        self.name.setPlaceholderText("What are you working on?")
        self.name.setMaxLength(120)
        self._names = QStringListModel(store.names())
        completer = QCompleter(self._names, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.name.setCompleter(completer)
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText("Notes, goals or details (optional)")
        self.description.setTabChangesFocus(True)
        self.description.setFixedHeight(84)
        name_label, description_label = label("Session name"), label("Description")
        name_label.setBuddy(self.name)
        description_label.setBuddy(self.description)

        # Edits made while the timer runs are saved shortly after typing stops.
        self._save_soon = QTimer(self, singleShot=True, interval=600)
        self._save_soon.timeout.connect(self._save_details)
        self.name.textEdited.connect(lambda _text: self._save_soon.start())
        self.description.textChanged.connect(self._save_soon.start)

        self.lengths = QButtonGroup(self)
        self.length_row = QWidget()
        row = QHBoxLayout(self.length_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for i, value in enumerate(("25 min", "50 min", "Custom", "No limit")):
            choice = button(value, "length")
            choice.setCheckable(True)
            choice.setChecked(i == 0)
            self.lengths.addButton(choice, i)
            row.addWidget(choice, 1)
        self.custom = QSpinBox()
        self.custom.setRange(1, 600)
        self.custom.setValue(40)
        self.custom.setSuffix(" minutes")
        self.custom.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.custom.setAccessibleName("Custom length in minutes")
        self.custom.valueChanged.connect(lambda _value: self.refresh())
        self.lengths.idClicked.connect(self._choose_length)

        self.start_button = button("Start", "primary", self.start)
        self.stop_button = button("Stop and save", "primary", self.stop)
        self.pause_button = button("Pause", "", self.toggle_pause)
        self.keep_button = button("", "", self.stop_at_target)
        self.discard_button = button("Discard session", "quiet", self.discard)
        self.break_button = button(f"Take a {BREAK_MINUTES} min break", "", self.toggle_break)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 30, 26, 22)
        layout.setSpacing(8)
        layout.addWidget(self.clock)
        layout.addWidget(self.bar)
        layout.addWidget(self.status)
        layout.addSpacing(6)
        layout.addWidget(name_label)
        layout.addWidget(self.name)
        layout.addSpacing(4)
        layout.addWidget(description_label)
        layout.addWidget(self.description)
        layout.addSpacing(8)
        layout.addWidget(self.length_row)
        layout.addWidget(self.custom)
        layout.addSpacing(4)
        layout.addWidget(self.start_button)
        layout.addWidget(self.stop_button)
        layout.addWidget(self.keep_button)
        layout.addWidget(self.pause_button)
        layout.addWidget(self.break_button)
        layout.addStretch(1)
        layout.addWidget(self.discard_button, 0, Qt.AlignmentFlag.AlignCenter)

        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.activated.connect(self.toggle)

        if active:
            self._fill(active)
        self.refresh()

    # Actions

    def start(self) -> None:
        self._break_until = None
        self._message = ""
        self.name.completer().popup().hide()
        if not self.store.active():
            target = self._target()
            self.store.start(self.name.text(), self.description.toPlainText(), target)
            self._alerted = None
        self._after_change()

    def stop(self, keep_seconds: int | None = None) -> None:
        self._save_details()
        if not self.store.active():
            return
        saved = self.store.stop(keep_seconds)
        if saved:
            self._message = f"Saved {text.duration(saved.seconds)}."
        else:
            self._message = "Nothing saved. That was under a second."
        self.description.clear()  # the name stays, ready for another round
        self._save_soon.stop()
        self._after_change()

    def stop_at_target(self) -> None:
        active = self.store.active()
        if active:
            self.stop(active.target_seconds)

    def toggle(self) -> None:
        self.stop() if self.store.active() else self.start()

    def toggle_pause(self) -> None:
        active = self.store.active()
        if active and active.status == "running":
            self.store.pause()
        else:
            self.store.resume()
        self._after_change()

    def discard(self) -> None:
        active = self.store.active()
        if active and confirm(
            self, "Discard this session?",
            f"The {text.duration(active.seconds)} on the timer won't be saved.", "Discard",
        ):
            self.store.delete(active.id)
            self._message = "Session discarded."
            self._after_change()

    def toggle_break(self) -> None:
        self._message = ""
        self._break_until = None if self._break_until else time.time() + BREAK_MINUTES * 60
        self.refresh()

    # Display

    def refresh(self) -> None:
        """Called every second, and after every action."""
        active = self.store.active()
        if active:
            self._show_active(active)
        else:
            self._show_idle()
        on = active is not None
        on_break = self._break_until is not None
        self.length_row.setVisible(not on)
        self.custom.setVisible(not on and self.lengths.checkedId() == 2)
        self.start_button.setVisible(not on)
        self.stop_button.setVisible(on)
        self.pause_button.setVisible(on)
        self.discard_button.setVisible(on)
        self.keep_button.setVisible(bool(active and active.overtime))
        self.break_button.setVisible(not on and (on_break or self._message.startswith("Saved")))
        self.break_button.setText("End break" if on_break else f"Take a {BREAK_MINUTES} min break")

    def _show_active(self, s: Session) -> None:
        paused = s.status == "paused"
        self.pause_button.setText("Resume" if paused else "Pause")
        self.bar.setVisible(s.target_seconds is not None)
        if s.target_seconds is None:
            self.clock.setText(text.clock(s.seconds))
            self.status.setText("Paused" if paused else "Counting up until you stop")
        elif s.seconds < s.target_seconds:
            self.clock.setText(text.clock(s.target_seconds - s.seconds))
            self.bar.setValue(1000 * s.seconds // s.target_seconds)
            target = text.duration(s.target_seconds)
            self.status.setText(f"Paused, {target} session" if paused else f"left of {target}")
        else:
            target = text.duration(s.target_seconds)
            self.clock.setText("+" + text.clock(s.overtime))
            self.bar.setValue(1000)
            self.status.setText(f"{target} done. Extra time counts until you stop.")
            self.keep_button.setText(f"Save only {target}")
            if self._alerted != s.id:
                self._alerted = s.id
                self.notify.emit("Time's up", f"You finished {target} on {s.name}.")

    def _show_idle(self) -> None:
        self.bar.setVisible(False)
        if self._break_until is not None:
            left = int(self._break_until - time.time())
            if left > 0:
                self.clock.setText(text.clock(left))
                self.status.setText("Break. This isn't added to your progress.")
                return
            self._break_until = None
            self._message = "Break over. Start when you're ready."
            self.notify.emit("Break over", "Ready for another session?")
        self.clock.setText(text.clock(self._target() or 0))
        self.status.setText(self._message or "Ready when you are")

    # Helpers

    def _target(self) -> int | None:
        return (25 * 60, 50 * 60, self.custom.value() * 60, None)[self.lengths.checkedId()]

    def _choose_length(self, choice: int) -> None:
        self.refresh()
        if choice == 2:
            self.custom.setFocus()
            self.custom.selectAll()

    def _fill(self, s: Session) -> None:
        self.name.setText("" if s.name == DEFAULT_NAME else s.name)
        self.description.setPlainText(s.description)
        self._save_soon.stop()

    def _save_details(self) -> None:
        self._save_soon.stop()
        active = self.store.active()
        if active:
            self.store.edit(active.id, self.name.text(), self.description.toPlainText())
            self.changed.emit()

    def flush(self) -> None:
        if self._save_soon.isActive():
            self._save_details()

    def _after_change(self) -> None:
        self._names.setStringList(self.store.names())
        self.refresh()
        self.changed.emit()


class EditDialog(QDialog):
    """Rename, shorten or delete a saved session."""

    def __init__(self, parent: QWidget, store: Store, session: Session):
        super().__init__(parent)
        self.store, self.session = store, session
        self.setWindowTitle("Edit session")
        self.setMinimumWidth(400)
        self.name = QLineEdit(session.name)
        self.name.setMaxLength(120)
        self.description = QPlainTextEdit(session.description)
        self.description.setTabChangesFocus(True)
        self.description.setFixedHeight(100)
        self.minutes = QSpinBox()
        whole_minutes = max(1, session.seconds // 60)
        self.minutes.setRange(1, whole_minutes)
        self.minutes.setValue(whole_minutes)
        self.minutes.setSuffix(" minutes")
        self.minutes.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.minutes.setEnabled(whole_minutes > 1)
        hint = label("Left the timer running? Enter a shorter length.", "small")

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.addRow("Session name", self.name)
        form.addRow("Description", self.description)
        form.addRow("Length", self.minutes)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        save = buttons.addButton("Save changes", QDialogButtonBox.ButtonRole.AcceptRole)
        save.setDefault(True)
        delete = buttons.addButton("Delete session", QDialogButtonBox.ButtonRole.ResetRole)
        delete.setObjectName("danger")
        delete.setAutoDefault(False)
        delete.clicked.connect(self._delete)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _save(self) -> None:
        self.store.edit(self.session.id, self.name.text(), self.description.toPlainText())
        if self.minutes.value() < self.minutes.maximum():
            self.store.shorten(self.session.id, self.minutes.value() * 60)
        self.accept()

    def _delete(self) -> None:
        if confirm(
            self, "Delete this session?",
            f"{text.duration(self.session.seconds)} will be removed from your progress. "
            "This can't be undone.", "Delete",
        ):
            self.store.delete(self.session.id)
            self.accept()


class ProgressPanel(QWidget):
    """Totals, chart and session list for one day, week or month."""

    changed = Signal()

    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self.kind = progress.DAY
        self.anchor = self._today = self._now_date()

        self.kinds = QButtonGroup(self)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        for i, value in enumerate(("Day", "Week", "Month")):
            tab = button(value)
            tab.setCheckable(True)
            tab.setChecked(i == 0)
            self.kinds.addButton(tab, i)
            tabs.addWidget(tab)
        self.kinds.idClicked.connect(self._choose_kind)
        tabs.addStretch(1)
        self.today_button = button("Today", "quiet", self.go_today)
        self.back_button = button("‹", "", lambda: self.step(-1))
        self.next_button = button("›", "", lambda: self.step(1))
        for widget in (self.today_button, self.back_button, self.next_button):
            tabs.addWidget(widget)

        self.title = label("", "period")
        self.total = label("", "total")
        self.compare = label("", "muted")
        self.compare.setWordWrap(True)
        self.chart = BarChart()
        self.chart.clicked.connect(self._open_day)

        self.names = RankedBars()
        self.names_box = QWidget()
        left = QVBoxLayout(self.names_box)
        left.setContentsMargins(0, 0, 34, 0)
        left.setSpacing(10)
        left.addWidget(label("By name", "heading"))
        left.addWidget(self.names)
        left.addStretch(1)

        self.list_heading = label("Sessions", "heading")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(self.list_heading)
        right.addWidget(self.scroll, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(0)
        bottom.addWidget(self.names_box, 2)
        bottom.addLayout(right, 3)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 28, 16)
        layout.setSpacing(4)
        layout.addLayout(tabs)
        layout.addSpacing(16)
        layout.addWidget(self.title)
        layout.addWidget(self.total)
        layout.addWidget(self.compare)
        layout.addSpacing(10)
        layout.addWidget(self.chart, 2)
        layout.addSpacing(16)
        layout.addLayout(bottom, 3)
        self.refresh()

    def _now_date(self) -> date:
        return text.day_of(self.store.now())

    # Moving around

    def step(self, direction: int) -> None:
        self.anchor = min(progress.shift(self.kind, self.anchor, direction), self._now_date())
        self.refresh()

    def go_today(self) -> None:
        self.anchor = self._now_date()
        self.refresh()

    def show_kind(self, kind: str) -> None:
        self.kind = kind
        self.kinds.button((progress.DAY, progress.WEEK, progress.MONTH).index(kind)).setChecked(True)
        self.refresh()

    def _choose_kind(self, choice: int) -> None:
        self.show_kind((progress.DAY, progress.WEEK, progress.MONTH)[choice])

    def _open_day(self, index: int) -> None:
        day = progress.period(self.kind, self.anchor)[0] + timedelta(days=index)
        if day <= self._now_date():
            self.anchor = day
            self.show_kind(progress.DAY)

    # Display

    def refresh(self) -> None:
        today = self._now_date()
        if today != self._today:  # the app stayed open past midnight
            if self.anchor == self._today:
                self.anchor = today
            self._today = today
        data = progress.load(self.store, self.kind, self.anchor)
        self.title.setText(self._title(data))
        self.total.setText(text.duration(data.total))
        self.compare.setText(self._comparison(data))
        self.next_button.setEnabled(not data.is_current)
        self.today_button.setVisible(not data.is_current)
        self.back_button.setAccessibleName(f"Previous {self.kind}")
        self.next_button.setAccessibleName(f"Next {self.kind}")
        self.chart.show_bars(
            self._bars(data), self.kind != progress.DAY,
            f"{self._title(data)}: {text.duration(data.total)}",
        )

        rows = data.by_name
        if len(rows) > TOP_NAMES:
            rest = sum(seconds for _, seconds in rows[TOP_NAMES - 1:])
            rows = rows[: TOP_NAMES - 1] + [("Everything else", rest)]
        self.names.show_rows(rows)
        self.names_box.setVisible(bool(rows))
        self._show_sessions(data)

    def _title(self, data: progress.Progress) -> str:
        if self.kind == progress.DAY:
            full = text.day(data.start, "dddd d MMMM yyyy")
            return f"Today, {text.day(data.start, 'd MMMM')}" if data.is_current else full
        if self.kind == progress.MONTH:
            return text.day(data.start, "MMMM yyyy")
        last = data.end - timedelta(days=1)
        return f"{text.day(data.start, 'd MMM')} to {text.day(last, 'd MMM yyyy')}"

    def _comparison(self, data: progress.Progress) -> str:
        parts = []
        if data.active_days > 1:
            average = text.duration(data.total // data.active_days)
            parts.append(f"{average} a day on average across {data.active_days} active days.")
        if data.previous:
            before = {"day": "yesterday" if data.is_current else "the day before",
                      "week": "last week" if data.is_current else "the week before",
                      "month": "last month" if data.is_current else "the month before"}[self.kind]
            when = f"by this point {before}" if data.is_current else before
            parts.append(f"You had {text.duration(data.previous)} {when}.")
        return " ".join(parts)

    def _bars(self, data: progress.Progress) -> list[Bar]:
        today = self._now_date()
        bars = []
        for i, seconds in enumerate(data.buckets):
            if self.kind == progress.DAY:
                axis = text.hour(i) if i % 3 == 0 else ""
                name = f"{text.hour(i)} to {text.hour(i + 1)}"
                current = False
            else:
                day = data.start + timedelta(days=i)
                current = day == today
                name = text.day(day, "dddd d MMMM")
                if self.kind == progress.WEEK:
                    axis = text.day(day, "ddd d")
                else:
                    axis = str(day.day) if i % 2 == 0 else ""
            bars.append(Bar(seconds, axis, f"{name}: {text.duration(seconds)}", current))
        return bars

    def _show_sessions(self, data: progress.Progress) -> None:
        position = self.scroll.verticalScrollBar().value()
        holder = QWidget()
        holder.setObjectName("sessionList")
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(0)
        for item in data.sessions:
            column.addWidget(self._session_row(item))
        if not data.sessions:
            empty = label(
                "No sessions yet. Name one on the left and press Start."
                if data.is_current else f"No sessions on this {self.kind}."
                if self.kind == progress.DAY else f"No sessions in this {self.kind}.", "muted",
            )
            empty.setWordWrap(True)
            column.addSpacing(6)
            column.addWidget(empty)
        column.addStretch(1)
        old = self.scroll.takeWidget()
        self.scroll.setWidget(holder)
        if old:
            old.deleteLater()
        holder.adjustSize()
        self.scroll.verticalScrollBar().setValue(position)

    def _session_row(self, item: progress.SessionTotal) -> QWidget:
        row = QFrame()
        row.setObjectName("sessionRow")
        when = text.time_of_day(item.start)
        if self.kind != progress.DAY:
            when = f"{text.day(text.day_of(item.start), 'ddd d MMM')}, {when}"
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(ElidedLabel(item.name))
        if item.description:
            words.addWidget(ElidedLabel(" ".join(item.description.split()), "small"))
        words.addWidget(ElidedLabel(when, "small"))
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 9, 0, 9)
        layout.addLayout(words, 1)
        layout.addWidget(label(text.duration(item.seconds)))
        if item.active:
            layout.addWidget(label("In progress", "small"))
        else:
            edit = button("Edit", "quiet", lambda: self._edit_soon(item.id))
            edit.setAccessibleName(f"Edit {item.name}")
            layout.addWidget(edit)
        return row

    def _edit_soon(self, session_id: int) -> None:
        # Let the click finish first: a refresh replaces the button that was clicked.
        QTimer.singleShot(0, self, lambda: self._edit(session_id))

    def _edit(self, session_id: int) -> None:
        session = self.store.get(session_id)
        if session and EditDialog(self, self.store, session).exec():
            self.changed.emit()


class MainWindow(QWidget):
    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self.setWindowTitle(APP_NAME)
        self.resize(1060, 740)
        self.setMinimumSize(920, 680)
        self.timer_panel = TimerPanel(store)
        self.progress_panel = ProgressPanel(store)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.timer_panel)
        layout.addWidget(self.progress_panel, 1)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            self.tray.setToolTip(APP_NAME)
            self.tray.activated.connect(lambda _reason: self._bring_forward())
            self.tray.messageClicked.connect(self._bring_forward)
            self.tray.show()

        self.timer_panel.changed.connect(self.progress_panel.refresh)
        self.timer_panel.notify.connect(self._notify)
        self.progress_panel.changed.connect(self.progress_panel.refresh)
        self._minute = store.now() // 60
        self._ticker = QTimer(self, interval=250)
        self._ticker.timeout.connect(self._tick)
        self._ticker.start()

    def _tick(self) -> None:
        self.timer_panel.refresh()
        active = self.store.active()
        self.setWindowTitle(
            f"{self.timer_panel.clock.text()} · {active.name}" if active else APP_NAME
        )
        minute = self.store.now() // 60
        if minute != self._minute:
            self._minute = minute
            self.progress_panel.refresh()

    def _notify(self, title: str, message: str) -> None:
        QApplication.beep()
        QApplication.alert(self)
        if self.tray:
            self.tray.showMessage(title, message, app_icon())

    def _bring_forward(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:
        self.timer_panel.flush()
        active = self.store.active()
        if active and active.status == "running":
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setText("Your timer is still running.")
            box.setInformativeText(
                "Stop and save it, or let it keep counting while the app is closed?"
            )
            stop = box.addButton("Stop and save", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Keep counting", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(stop)
            box.exec()
            if box.clickedButton() is cancel:
                event.ignore()
                return
            if box.clickedButton() is stop:
                self.timer_panel.stop()
        if self.tray:
            self.tray.hide()
        event.accept()


def app_icon() -> QIcon:
    pixmap = QPixmap(128, 128)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.LIGHT.accent))
    p.drawRoundedRect(4, 4, 120, 120, 28, 28)
    p.setBrush(QColor("#ffffff"))
    for x, height in ((30, 30), (55, 48), (80, 70)):
        p.drawRoundedRect(x, 98 - height, 18, height, 4, 4)
    p.end()
    return QIcon(pixmap)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())
    theme.apply(app)
    try:
        store = Store()
    except NewerDataError:
        QMessageBox.warning(
            None, APP_NAME,
            "Your sessions were saved by a newer version of Focus Tracker.\n\n"
            "Nothing has been changed. Open the newer version to see them.",
        )
        return 1
    window = MainWindow(store)

    def restyle(_scheme) -> None:
        theme.apply(app)
        window.update()

    app.styleHints().colorSchemeChanged.connect(restyle)
    window.show()
    code = app.exec()
    store.close()
    return code
