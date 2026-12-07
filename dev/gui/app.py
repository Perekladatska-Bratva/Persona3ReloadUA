#!/usr/bin/env python3
"""Точка входу GUI Persona3ReloadUA (PySide6)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUI_DIR = Path(__file__).resolve().parent
if str(GUI_DIR) not in sys.path:
    sys.path.insert(0, str(GUI_DIR))


def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as e:
        print(f'Не вдалося завантажити PySide6 ({e}).\n'
              'Встановіть залежності: python3 -m pip install -r dev/gui/requirements.txt',
              file=sys.stderr)
        return 1
    from ui import style
    from ui.main_window import MainWindow
    from ui.build_tab import BuildTab
    from ui.texture_tab import TextureTab

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName('Persona3ReloadUA')
    style.apply(app)
    window = MainWindow(ROOT)
    window.set_texture_tab(TextureTab(window))
    window.set_build_tab(BuildTab(window))
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
