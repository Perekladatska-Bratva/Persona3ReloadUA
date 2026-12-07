"""Вигляд: стиль Fusion, сіра палітра, світла/темна тема за системою, системний шрифт."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from .helpers import disabled_palette_colors, palette_colors

_connected: set = set()


def is_dark(app: QApplication) -> bool:
    """Темна тема системи: QStyleHints.colorScheme() (Qt ≥ 6.5), інакше — за палітрою."""
    hints = app.styleHints()
    if hasattr(hints, 'colorScheme') and hasattr(Qt, 'ColorScheme'):
        scheme = hints.colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    return app.palette().color(QPalette.ColorRole.Window).lightness() < 128


def build_palette(dark: bool) -> QPalette:
    pal = QPalette()
    for name, value in palette_colors(dark).items():
        role = getattr(QPalette.ColorRole, name, None)  # Accent є лише з Qt 6.6
        if role is None:
            continue
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                      QPalette.ColorGroup.Disabled):
            pal.setColor(group, role, QColor(value))
    for name, value in disabled_palette_colors(dark).items():
        role = getattr(QPalette.ColorRole, name, None)
        if role is not None:
            pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(value))
    return pal


def apply(app: QApplication) -> None:
    """Fusion + сіра палітра; оновлюється, коли система перемикає світлу/темну тему."""
    app.setStyle('Fusion')
    app.setPalette(build_palette(is_dark(app)))
    hints = app.styleHints()
    if id(app) not in _connected and hasattr(hints, 'colorSchemeChanged'):
        _connected.add(id(app))
        hints.colorSchemeChanged.connect(lambda _scheme: app.setPalette(build_palette(is_dark(app))))
