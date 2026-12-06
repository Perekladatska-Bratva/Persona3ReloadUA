"""Головне вікно: банер паркування, вкладки, нижня панель (прогрес + журнал), рядок стану.

Точки розширення для наступних задач:
  * `set_texture_tab(widget)` (Task 10) і `set_build_tab(widget)` (Task 11) замінюють заглушки;
  * `attach_runner(runner)` — рядки процесу йдуть у журнал, вікно знає про активні процеси;
  * `close_pending` / `closePendingChanged(bool)` — вікно чекає завершення процесу, щоб закритися;
  * `run_parking(fn, callback)` — єдиний шлях запуску операцій `core.parking` (по одній за раз;
    сигнал `parkingBusyChanged(bool)` — щоб вкладки вимикали свої кнопки);
  * `set_texture_count(n)`, `refresh_uncommitted()`, `refresh_parking()`, `set_progress()`,
    `set_status_text()`, `append_log()`, `show_log()`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from core import jobs, parking, settings

from .helpers import banner_text, log_toggle_text, paths_status_text, uncommitted_details, \
    uncommitted_text
from .runner import Runner, ensure_bridge, run_in_background
from .settings_tab import SettingsTab, safe_validate

TEXTURE_TAB_TITLE = 'Тест текстур'
BUILD_TAB_TITLE = 'Повна збірка'
SETTINGS_TAB_TITLE = 'Налаштування'
TEXTURE_TAB_INDEX = 0
BUILD_TAB_INDEX = 1
PARKING_TITLE = 'Паркування ~mods'
LOG_MAX_BLOCKS = 20000


def _placeholder(text: str) -> QWidget:
    w = QWidget()
    label = QLabel(text)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    QVBoxLayout(w).addWidget(label)
    return w


class MainWindow(QMainWindow):
    parkingBusyChanged = Signal(bool)
    closePendingChanged = Signal(bool)
    runnersChanged = Signal()   # будь-який процес стартував або завершився
    textureActionBusyChanged = Signal(bool)   # фонова дія вкладки текстур (публікація/позначка/запис)

    def __init__(self, root, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        ensure_bridge()
        self.root = Path(root)
        self._close_pending = False
        self.parking_busy = False
        self.texture_action_busy = False
        self.texture_count: Optional[int] = None
        self.uncommitted: Optional[List[str]] = None
        self._uncommitted_running = False
        self._uncommitted_again = False
        self._runners: List[Runner] = []
        self.setWindowTitle('Persona 3 Reload UA — інструменти локалізації')
        self.resize(1100, 760)

        # Банер паркування
        self.banner = QFrame()
        self.banner.setFrameShape(QFrame.Shape.StyledPanel)
        self.banner_label = QLabel()
        self.banner_label.setWordWrap(True)
        font = self.banner_label.font()
        font.setBold(True)
        self.banner_label.setFont(font)
        self.banner_button = QPushButton('Прибрати тест і повернути')
        self.banner_button.clicked.connect(self.remove_test)
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.addWidget(self.banner_label, 1)
        banner_layout.addWidget(self.banner_button)
        self.banner.hide()

        # Вкладки (перші дві — заглушки до Task 10/11)
        self.tabs = QTabWidget()
        self.texture_tab: QWidget = _placeholder('Вкладка «Тест текстур» ще в розробці.')
        self.build_tab: QWidget = _placeholder('Вкладка «Повна збірка» ще в розробці.')
        self.settings_tab = SettingsTab(self.root)
        self.tabs.addTab(self.texture_tab, TEXTURE_TAB_TITLE)
        self.tabs.addTab(self.build_tab, BUILD_TAB_TITLE)
        self.tabs.addTab(self.settings_tab, SETTINGS_TAB_TITLE)
        self.settings_tab.saved.connect(self._on_settings_saved)

        # Нижня панель: прогрес, стан, згортальний журнал
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_label = QLabel('Готово.')
        self.log_toggle = QToolButton()
        self.log_toggle.setText(log_toggle_text(False))
        self.log_toggle.clicked.connect(lambda *_a: self.show_log(self.log.isHidden()))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(LOG_MAX_BLOCKS)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log.hide()
        bottom_row = QHBoxLayout()
        bottom_row.addWidget(self.progress, 1)
        bottom_row.addWidget(self.status_label, 1)
        bottom_row.addWidget(self.log_toggle)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.banner)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(bottom_row)
        layout.addWidget(self.log)
        self.setCentralWidget(central)

        # Рядок стану
        self.status_paths = QLabel()
        self.status_uncommitted = QPushButton()
        self.status_uncommitted.setFlat(True)
        self.status_uncommitted.setToolTip('Показати список змінених файлів у texture/')
        self.status_uncommitted.clicked.connect(self.show_uncommitted)
        self.statusBar().addWidget(self.status_paths)
        self.statusBar().addWidget(self.status_uncommitted)

        if self.settings_tab.import_message:
            self.append_log(self.settings_tab.import_message)
        self.refresh_parking()
        self.refresh_status()
        self.refresh_uncommitted()

    # --- вкладки -------------------------------------------------------------------------
    def _replace_tab(self, index: int, widget: QWidget, title: str) -> QWidget:
        current = self.tabs.currentIndex()
        old = self.tabs.widget(index)
        self.tabs.removeTab(index)
        self.tabs.insertTab(index, widget, title)
        self.tabs.setCurrentIndex(current)
        if old is not None and old is not widget:
            old.deleteLater()
        return widget

    def set_texture_tab(self, widget: QWidget) -> None:
        self.texture_tab = self._replace_tab(TEXTURE_TAB_INDEX, widget, TEXTURE_TAB_TITLE)

    def set_build_tab(self, widget: QWidget) -> None:
        self.build_tab = self._replace_tab(BUILD_TAB_INDEX, widget, BUILD_TAB_TITLE)

    # --- журнал і прогрес --------------------------------------------------------------
    def append_log(self, text: str) -> None:
        self.log.appendPlainText(text)

    def show_log(self, visible: bool) -> None:
        self.log.setVisible(visible)
        self.log_toggle.setText(log_toggle_text(visible))

    def set_progress(self, value: int, maximum: int = 100) -> None:
        """maximum=0 — невизначений прогрес (анімація «зайнято»)."""
        self.progress.setRange(0, maximum)
        self.progress.setValue(value)

    def set_status_text(self, text: str) -> None:
        self.status_label.setText(text)

    def attach_runner(self, runner: Runner) -> None:
        if runner not in self._runners:
            self._runners.append(runner)
            runner.line.connect(self.append_log)
            runner.finished.connect(self._on_runner_finished)
            runner.runningChanged.connect(lambda _v: self.runnersChanged.emit())

    def any_runner_running(self) -> bool:
        return any(r.is_running() for r in self._runners)

    def _on_runner_finished(self, _code: int) -> None:
        if self._close_pending and not any(r.is_running() for r in self._runners):
            self._set_close_pending(False)
            self.close()

    @property
    def close_pending(self) -> bool:
        """Користувач закриває вікно й чекає завершення процесу: нові дії не запускати."""
        return self._close_pending

    def _set_close_pending(self, value: bool) -> None:
        if self._close_pending != value:
            self._close_pending = value
            self.closePendingChanged.emit(value)

    # --- рядок стану ---------------------------------------------------------------------
    def set_texture_count(self, count: Optional[int]) -> None:
        self.texture_count = count
        self.refresh_status()

    def refresh_status(self) -> None:
        validation = safe_validate(settings.read(self.root))
        self.status_paths.setText(paths_status_text(self.texture_count, validation))
        self.status_uncommitted.setText(
            uncommitted_text(None if self.uncommitted is None else len(self.uncommitted)))

    def refresh_uncommitted(self) -> None:
        """`git status` для texture/ у фоні (може тривати десятки секунд)."""
        if self._uncommitted_running:
            self._uncommitted_again = True
            return
        self._uncommitted_running = True
        root = self.root
        run_in_background(lambda: jobs.uncommitted_textures(root), self._on_uncommitted)

    def _on_uncommitted(self, value, error) -> None:
        self._uncommitted_running = False
        if error is not None:
            self.append_log(f'Не вдалося отримати git-статус texture/: {error}')
            value = None
        self.uncommitted = value
        self.refresh_status()
        if self._uncommitted_again:
            self._uncommitted_again = False
            self.refresh_uncommitted()

    def show_uncommitted(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle('Незакомічені зміни текстур')
        if self.uncommitted:
            box.setText(f'Змінені або нові файли в texture/: {len(self.uncommitted)}')
            box.setDetailedText(uncommitted_details(self.uncommitted))
        else:
            box.setText(uncommitted_details(self.uncommitted))
        box.exec()
        self.refresh_uncommitted()

    def _on_settings_saved(self) -> None:
        self.refresh_status()
        self.set_status_text('Налаштування збережено.')

    def set_texture_action_busy(self, busy: bool) -> None:
        """Вкладка текстур виконує фонову дію, що пише у texture/ чи readiness.json."""
        busy = bool(busy)
        if self.texture_action_busy != busy:
            self.texture_action_busy = busy
            self.textureActionBusyChanged.emit(busy)

    # --- паркування ---------------------------------------------------------------------
    def refresh_parking(self) -> Optional[dict]:
        try:
            st = parking.state(self.root)
        except RuntimeError as e:
            self.banner_label.setText(str(e))
            self.banner_button.setEnabled(False)
            self.banner.show()
            return None
        if st is None:
            self.banner.hide()
        else:
            self.banner_label.setText(banner_text(st))
            self.banner_button.setEnabled(not self.parking_busy)
            self.banner.show()
        return st

    def _set_parking_busy(self, busy: bool) -> None:
        self.parking_busy = busy
        self.banner_button.setEnabled(not busy)
        self.parkingBusyChanged.emit(busy)

    def run_parking(self, fn: Callable[[], object],
                    callback: Optional[Callable[[object, Optional[BaseException]], None]] = None
                    ) -> bool:
        """Запускає операцію паркування у фоні; одночасно — лише одна (False, якщо зайнято)."""
        if self.parking_busy:
            return False
        self._set_parking_busy(True)

        def done(value, error) -> None:
            self._set_parking_busy(False)
            self.refresh_parking()
            if callback is not None:
                callback(value, error)

        run_in_background(fn, done)
        return True

    def remove_test(self) -> None:
        root = self.root
        self.set_status_text('Повертаю запарковані файли в ~mods…')

        def done(_value, error) -> None:
            if error is not None:
                self.set_status_text('Не вдалося повернути ~mods.')
                self.append_log(f'Помилка повернення ~mods: {error}')
                QMessageBox.critical(self, PARKING_TITLE, str(error))
            else:
                self.set_status_text('Тест прибрано, ~mods повернуто.')
                self.append_log('Тестовий пак прибрано, вміст ~mods повернуто.')

        self.run_parking(lambda: parking.remove_test(root), done)

    # --- закриття ---------------------------------------------------------------------------
    def closeEvent(self, event) -> None:
        if self.parking_busy:
            QMessageBox.information(self, PARKING_TITLE,
                                    'Зачекайте: триває операція з ~mods. Вікно можна буде '
                                    'закрити після її завершення.')
            event.ignore()
            return
        running = [r for r in self._runners if r.is_running()]
        if self.texture_action_busy and not running:
            # Фонову задачу (позначка, запис у репозиторій) не перервати безпечно:
            # закриваємось лише після її завершення. Публікація DDS іде процесом (Runner) —
            # її скасовує гілка нижче.
            QMessageBox.information(self, 'Вихід',
                                    'Зачекайте: триває дія з текстурами (позначка або '
                                    'збереження). Вікно можна буде закрити після її завершення.')
            event.ignore()
            return
        if running:
            # Закриваємось лише після finished: інакше QProcess знищиться разом із вікном,
            # таймер kill не спрацює, а онуки (retoc/dotnet/wine) лишаться жити.
            if not self._close_pending:
                answer = QMessageBox.question(self, 'Вихід',
                                              'Процес ще виконується. Перервати його й вийти?')
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                self._set_close_pending(True)
                self.set_status_text('Зупиняю процес… Вікно закриється після його завершення.')
                for r in running:
                    r.cancel()
            event.ignore()
            return
        event.accept()
