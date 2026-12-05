"""Перевірка доступності Qt для тестів GUI.

`qt_available()` імпортує PySide6 і створює `QApplication` з `QT_QPA_PLATFORM=offscreen`
(якщо змінну не задано). Результат кешується. Якщо задано змінну оточення `CI`, а Qt
недоступний, кидає RuntimeError замість тихого пропуску тестів.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

GUI_DIR = Path(__file__).resolve().parents[1] / 'dev' / 'gui'

_available = None
_reason = ''
_app = None  # тримаємо посилання, щоб QApplication не зібрав GC


def qt_available() -> bool:
    global _available, _reason, _app
    if _available is None:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from PySide6.QtWidgets import QApplication
            _app = QApplication.instance() or QApplication([])
            _available = True
        except Exception as e:  # ImportError, відсутні системні бібліотеки тощо
            _available = False
            _reason = f'{type(e).__name__}: {e}'
        if str(GUI_DIR) not in sys.path:
            sys.path.insert(0, str(GUI_DIR))
    if not _available and os.environ.get('CI'):
        raise RuntimeError(f'Qt недоступний у CI, тести GUI не можна пропускати: {_reason}')
    return _available


def skip_reason() -> str:
    return f'PySide6/Qt недоступний ({_reason})' if _reason else 'PySide6/Qt недоступний'


def wait_until(predicate, timeout: float = 10.0) -> bool:
    """Обробляє події Qt, доки predicate() не стане істинним або не мине timeout."""
    from PySide6.QtCore import QCoreApplication
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return bool(predicate())
