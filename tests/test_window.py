import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton

from focustracker import app as ui
from focustracker import theme
from focustracker.store import Store
from test_tracker import Clock, log


@pytest.fixture(scope="session")
def qt():
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


@pytest.fixture
def clock():
    return Clock("2026-12-23 09:00")


@pytest.fixture
def window(qt, tmp_path, clock):
    store = Store(tmp_path / "w.db", clock)
    w = ui.MainWindow(store)
    w._ticker.stop()  # tests tick by hand
    w.show()
    yield w
    if store.active():
        store.stop()
    w.close()
    store.close()


def click(widget):
    assert widget.isVisible() and widget.isEnabled()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def test_full_session(window, clock):
    t, p = window.timer_panel, window.progress_panel
    alerts = []
    t.notify.connect(lambda *args: alerts.append(args))
    QTest.keyClicks(t.name, "Client report")
    QTest.keyClicks(t.description, "Findings")
    click(t.start_button)
    clock.forward(10)
    window._tick()
    assert t.clock.text() == "15:00" and p.total.text() == "10 min"
    click(t.pause_button)
    clock.forward(30)
    window._tick()
    assert t.clock.text() == "15:00" and t.pause_button.text() == "Resume"
    click(t.pause_button)
    assert not t.keep_button.isVisible()
    clock.forward(20)
    window._tick()
    window._tick()
    assert t.clock.text() == "+05:00" and len(alerts) == 1
    click(t.keep_button)
    assert p.total.text() == "25 min"
    assert t.start_button.isVisible() and t.break_button.isVisible()
    saved = window.store.segments_between(0, 2**40)[0]
    assert (saved.name, saved.description) == ("Client report", "Findings")


def test_first_ever_session_paints_at_zero_seconds(window, capfd, monkeypatch):
    errors = []
    monkeypatch.setattr("sys.excepthook", lambda *args: errors.append(args))
    click(window.timer_panel.start_button)
    window.grab()
    out = capfd.readouterr().err
    assert not errors and "Error" not in out


def test_details_typed_while_running_are_saved(window, clock):
    t = window.timer_panel
    click(t.lengths.button(3))
    click(t.start_button)
    QTest.keyClicks(t.name, "Late name")
    clock.forward(90)
    window._tick()
    assert t.clock.text() == "1:30:00"
    click(t.stop_button)
    assert window.store.names() == ["Late name"]


def test_custom_length_and_break(window):
    t = window.timer_panel
    click(t.lengths.button(2))
    t.custom.setValue(15)
    assert t.clock.text() == "15:00"
    t._message = "Saved 1 min."
    t.refresh()
    click(t.break_button)
    assert t.clock.text() in ("05:00", "04:59")
    click(t.break_button)
    assert t.clock.text() == "15:00"


def test_views_and_opening_a_day(window, clock):
    log(window.store, clock, "2026-12-21 10:00", 30)
    clock.set("2026-12-23 12:00")
    p = window.progress_panel
    click(p.kinds.button(1))
    assert p.total.text() == "30 min"
    x = p.chart.LEFT + p.chart._slot() * 0.5
    QTest.mouseClick(p.chart, Qt.MouseButton.LeftButton, pos=QPointF(x, 80).toPoint())
    assert p.kind == "day" and p.anchor.day == 21 and p.total.text() == "30 min"
    click(p.today_button)
    assert p.anchor.day == 23 and not p.next_button.isEnabled()


def test_edit_button_shortens_session(window, clock, qt, monkeypatch):
    saved = log(window.store, clock, "2026-12-23 09:00", 60)
    window.progress_panel.refresh()

    def fake_exec(dialog):
        dialog.minutes.setValue(20)
        dialog._save()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.EditDialog, "exec", fake_exec)
    click(next(b for b in window.findChildren(QPushButton) if b.text() == "Edit"))
    QTest.qWait(20)
    assert window.store.get(saved.id).seconds == 1200
    assert window.progress_panel.total.text() == "20 min"


def test_discard_and_delete_ask_first(window, clock, monkeypatch):
    saved = log(window.store, clock, "2026-12-23 09:00", 60)
    click(window.timer_panel.start_button)
    clock.forward(5)
    monkeypatch.setattr(ui, "confirm", lambda *_: False)
    click(window.timer_panel.discard_button)
    dialog = ui.EditDialog(window, window.store, saved)
    dialog._delete()
    assert window.store.active() and window.store.get(saved.id)
    monkeypatch.setattr(ui, "confirm", lambda *_: True)
    click(window.timer_panel.discard_button)
    dialog._delete()
    assert not window.store.active() and not window.store.get(saved.id)


@pytest.mark.parametrize("answer, closes, active", [
    ("Stop and save", True, False), ("Keep counting", True, True), ("Cancel", False, True),
])
def test_closing_while_running(window, clock, monkeypatch, answer, closes, active):
    click(window.timer_panel.start_button)
    clock.forward(5)

    def fake_exec(box):
        choice = next(b for b in box.buttons() if b.text().replace("&", "") == answer)
        monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: choice)

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    assert window.close() is closes
    assert bool(window.store.active()) is active
