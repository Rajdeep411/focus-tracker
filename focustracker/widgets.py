"""The chart, the ranked bars and other small pieces of the window."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolTip, QWidget

from . import text, theme


class ElidedLabel(QLabel):
    """One line of plain text that ends in an ellipsis when it doesn't fit."""

    def __init__(self, value: str = "", name: str = ""):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._full = value
        self.setText(value)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        self.setText(
            self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, self.width())
        )


@dataclass
class Bar:
    seconds: int
    axis_label: str  # empty to leave the axis blank here
    tooltip: str
    current: bool = False


class BarChart(QWidget):
    """Time per hour or per day. Hover for the value, click to open."""

    clicked = Signal(int)

    TOP, BOTTOM, LEFT = 24, 26, 48

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        self.setMouseTracking(True)
        self._bars: list[Bar] = []
        self._clickable = False
        self._hover = -1

    def show_bars(self, bars: list[Bar], clickable: bool, summary: str) -> None:
        self._bars, self._clickable = bars, clickable
        if self._hover >= len(bars):
            self._hover = -1
        self.setAccessibleName(summary)
        self.update()

    def _slot(self) -> float:
        return (self.width() - self.LEFT) / max(1, len(self._bars))

    def _scale(self) -> tuple[int, int]:
        """Top of the axis and the gap between grid lines, in seconds."""
        peak = max((b.seconds for b in self._bars), default=0)
        for step in (15 * 60, 30 * 60, 3600, 2 * 3600, 3 * 3600, 4 * 3600, 6 * 3600):
            if peak <= step * 4:
                break
        return max(2, -(-peak // step)) * step, step

    def paintEvent(self, _event):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPixelSize(12)
        p.setFont(font)
        metrics = QFontMetricsF(font)
        base = self.height() - self.BOTTOM
        plot = base - self.TOP
        top, step = self._scale()

        for value in range(0, top + 1, step):
            y = round(base - plot * value / top)
            p.fillRect(QRectF(self.LEFT, y, self.width() - self.LEFT, 1), QColor(t.line))
            label = f"{value / 3600:g} h" if step >= 1800 else f"{value // 60} min"
            p.setPen(QColor(t.muted))
            p.drawText(
                QRectF(0, y - 10, self.LEFT - 8, 20),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                label,
            )

        slot = self._slot()
        width = min(24.0, max(3.0, slot * 0.68))
        peak = max((b.seconds for b in self._bars), default=0)
        peak_at = next((i for i, b in enumerate(self._bars) if b.seconds == peak and peak), -1)
        for i, bar in enumerate(self._bars):
            center = self.LEFT + slot * (i + 0.5)
            if bar.seconds:
                height = max(2.0, plot * bar.seconds / top)
                color = t.accent_hover if i == self._hover else t.accent
                box = QRectF(center - width / 2, base - height, width, height)
                p.fillPath(_rounded_top(box), QColor(color))
            if bar.axis_label:
                font.setBold(bar.current)
                p.setFont(font)
                p.setPen(QColor(t.ink if bar.current else t.muted))
                self._centered(p, bar.axis_label, center, base + 6)
                font.setBold(False)
                p.setFont(font)
        if peak_at >= 0:  # only the tallest bar is labelled; hovering gives the rest
            y = base - max(2.0, plot * peak / top)
            p.setPen(QColor(t.ink))
            center = self.LEFT + slot * (peak_at + 0.5)
            self._centered(p, text.duration(peak), center, y - metrics.height() - 3)
        p.end()

    def _centered(self, p: QPainter, label: str, center: float, y: float) -> None:
        width = QFontMetricsF(p.font()).horizontalAdvance(label) + 2
        x = min(max(0.0, center - width / 2), self.width() - width)
        p.drawText(QRectF(x, y, width, 18), Qt.AlignmentFlag.AlignCenter, label)

    def _at(self, pos: QPointF) -> int:
        i = int((pos.x() - self.LEFT) // self._slot())
        return i if pos.x() >= self.LEFT and 0 <= i < len(self._bars) else -1

    def mouseMoveEvent(self, event):
        i = self._at(event.position())
        if i != self._hover:
            self._hover = i
            hand = self._clickable and i >= 0
            self.setCursor(Qt.CursorShape.PointingHandCursor if hand else Qt.CursorShape.ArrowCursor)
            self.update()
        if i >= 0:
            QToolTip.showText(event.globalPosition().toPoint(), self._bars[i].tooltip, self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, event: QEvent):
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        i = self._at(event.position())
        if self._clickable and i >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(i)


class RankedBars(QWidget):
    """Names with their time, longest first."""

    ROW = 42

    def __init__(self):
        super().__init__()
        self._rows: list[tuple[str, int]] = []

    def show_rows(self, rows: list[tuple[str, int]]) -> None:
        self._rows = rows
        self.setFixedHeight(self.ROW * len(rows))
        self.setAccessibleName(", ".join(f"{n}: {text.duration(s)}" for n, s in rows))
        self.update()

    def paintEvent(self, _event):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        metrics = QFontMetricsF(self.font())
        longest = max([1, *(s for _, s in self._rows)])  # a new session has 0 seconds
        for i, (name, seconds) in enumerate(self._rows):
            y = i * self.ROW
            value = text.duration(seconds)
            value_width = metrics.horizontalAdvance(value) + 2
            name_width = self.width() - value_width - 12
            p.setPen(QColor(t.ink))
            p.drawText(
                QRectF(0, y, name_width, 22),
                Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
                metrics.elidedText(name, Qt.TextElideMode.ElideRight, name_width),
            )
            p.setPen(QColor(t.muted))
            p.drawText(
                QRectF(self.width() - value_width, y, value_width, 22),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                value,
            )
            box = QRectF(0, y + 25, max(3.0, self.width() * seconds / longest), 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(box, 2, 2)
        p.end()


def _rounded_top(box: QRectF) -> QPainterPath:
    r = min(4.0, box.width() / 2, box.height())
    path = QPainterPath(box.bottomLeft())
    path.lineTo(box.left(), box.top() + r)
    path.quadTo(box.topLeft(), QPointF(box.left() + r, box.top()))
    path.lineTo(box.right() - r, box.top())
    path.quadTo(box.topRight(), QPointF(box.right(), box.top() + r))
    path.lineTo(box.bottomRight())
    path.closeSubpath()
    return path
