"""Colours and styles for light and dark mode."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    page: str
    panel: str
    field: str
    ink: str
    muted: str
    line: str
    accent: str
    accent_hover: str
    on_accent: str
    track: str
    danger: str


LIGHT = Theme(
    page="#ffffff", panel="#eef2ef", field="#ffffff", ink="#17211c", muted="#58655e",
    line="#d5ddd8", accent="#1d7a59", accent_hover="#176549", on_accent="#ffffff",
    track="#d3e2da", danger="#b3362b",
)
DARK = Theme(
    page="#151a18", panel="#1d2421", field="#151a18", ink="#e8eeea", muted="#9aa8a1",
    line="#343e39", accent="#3fae84", accent_hover="#56c199", on_accent="#0c1611",
    track="#2b3b34", danger="#f0857a",
)


def current() -> Theme:
    dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return DARK if dark else LIGHT


def apply(app: QApplication) -> None:
    t = current()
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: t.page,
        QPalette.ColorRole.Base: t.field,
        QPalette.ColorRole.Button: t.panel,
        QPalette.ColorRole.WindowText: t.ink,
        QPalette.ColorRole.Text: t.ink,
        QPalette.ColorRole.ButtonText: t.ink,
        QPalette.ColorRole.PlaceholderText: t.muted,
        QPalette.ColorRole.Highlight: t.accent,
        QPalette.ColorRole.HighlightedText: t.on_accent,
        QPalette.ColorRole.ToolTipBase: t.ink,
        QPalette.ColorRole.ToolTipText: t.page,
    }.items():
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(f"""
        * {{ font-size: 14px; }}
        #timerPanel {{ background: {t.panel}; }}
        #clock {{ font-size: 68px; font-weight: 600; }}
        #total {{ font-size: 36px; font-weight: 600; }}
        #period {{ font-size: 18px; font-weight: 600; }}
        #heading {{ font-weight: 600; }}
        #muted {{ color: {t.muted}; }}
        #small {{ color: {t.muted}; font-size: 13px; }}
        QLineEdit, QPlainTextEdit, QSpinBox {{
            background: {t.field}; color: {t.ink}; border: 1px solid {t.line};
            border-radius: 6px; padding: 7px 9px; }}
        QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border: 1px solid {t.accent}; }}
        QPushButton {{
            background: {t.field}; color: {t.ink}; border: 1px solid {t.line};
            border-radius: 6px; padding: 7px 12px; }}
        QPushButton:hover {{ border-color: {t.muted}; }}
        QPushButton:focus {{ border-color: {t.accent}; }}
        QPushButton:disabled {{ color: {t.muted}; }}
        QPushButton:checked {{ background: {t.track}; border-color: {t.accent}; }}
        QPushButton#primary {{
            background: {t.accent}; color: {t.on_accent}; border: 2px solid {t.accent};
            font-weight: 600; padding: 10px 14px; }}
        QPushButton#primary:hover {{ background: {t.accent_hover}; }}
        QPushButton#primary:focus {{ border-color: {t.ink}; }}
        QPushButton#length {{ padding: 7px 2px; }}
        QDialogButtonBox {{ dialogbuttonbox-buttons-have-icons: 0; }}
        QPushButton#quiet {{
            background: transparent; border: 1px solid transparent; color: {t.muted};
            padding: 5px 8px; }}
        QPushButton#quiet:hover {{ color: {t.ink}; }}
        QPushButton#quiet:focus {{ border-color: {t.accent}; }}
        QPushButton#danger {{ color: {t.danger}; }}
        QProgressBar {{ background: {t.track}; border: none; border-radius: 3px; }}
        QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
        #sessionRow {{ border-bottom: 1px solid {t.line}; }}
        QScrollArea, #sessionList {{ background: {t.page}; border: none; }}
        QToolTip {{ background: {t.ink}; color: {t.page}; border: none; padding: 5px 7px; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; }}
        QScrollBar::handle:vertical {{
            background: {t.line}; border-radius: 4px; min-height: 28px; margin: 1px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    """)
