"""Вкладка «Повна збірка»: повна або часткова збірка мода за подіями оркестратора
(`@@P3R`) і встановлення зібраного мода в гру з резервною копією ~mods.

Паркування — лише через `MainWindow.run_parking`; шлях встановлюваної збірки береться
виключно з події `done` поточного запуску.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QGroupBox, QHBoxLayout, QLabel, QListWidget,
                               QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                               QVBoxLayout, QWidget)

from core import jobs, parking, settings

from . import build_logic as bl
from .runner import Runner


class BuildTab(QWidget):
    buildFinished = Signal(bool)    # успіх

    def __init__(self, window, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.window_ = window
        self.root = Path(window.root)
        self.state = bl.BuildState()
        self.mod_dir: Optional[Path] = None
        self.parked = False
        self._cancelled = False

        self.runner = Runner(self)
        window.attach_runner(self.runner)
        self.runner.event.connect(self._on_event)
        self.runner.finished.connect(self._on_finished)

        # режим
        self.full_radio = QRadioButton('Повна')
        self.partial_radio = QRadioButton('Часткова (лише ready-текстури)')
        self.full_radio.setChecked(True)
        self.convert_png = QCheckBox('Оновити DDS із PNG')
        self.convert_png.setToolTip('Недоступно в частковій збірці')
        self.full_radio.toggled.connect(self._on_mode)
        mode_box = QGroupBox('Режим')
        ml = QHBoxLayout(mode_box)
        for w in (self.full_radio, self.partial_radio, self.convert_png):
            ml.addWidget(w)
        ml.addStretch(1)

        # етапи
        self.stage_list = QListWidget()
        stage_box = QGroupBox('Етапи')
        QVBoxLayout(stage_box).addWidget(self.stage_list)

        # текстури
        self.textures_label = QLabel(bl.textures_text(None))
        self.textures_label.setWordWrap(True)
        self.stale_view = QPlainTextEdit()
        self.stale_view.setReadOnly(True)
        self.stale_view.setMaximumHeight(110)
        self.stale_view.hide()
        tex_box = QGroupBox(bl.TEXTURE_BLOCK_TITLE)
        tl_ = QVBoxLayout(tex_box)
        tl_.addWidget(self.textures_label)
        tl_.addWidget(self.stale_view)

        self.result_label = QLabel('')
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # кнопки
        self.build_button = QPushButton('Зібрати мод')
        self.build_button.clicked.connect(self.start_build)
        self.cancel_button = QPushButton('Скасувати')
        self.cancel_button.clicked.connect(self.cancel_build)
        self.install_button = QPushButton('Встановити в гру…')
        self.install_button.clicked.connect(self.install)
        self.dist_button = QPushButton('Відкрити dist')
        self.dist_button.clicked.connect(self.open_dist)
        buttons = QHBoxLayout()
        for b in (self.build_button, self.cancel_button, self.install_button, self.dist_button):
            buttons.addWidget(b)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(mode_box)
        layout.addWidget(stage_box, 1)
        layout.addWidget(tex_box)
        layout.addWidget(self.result_label)
        layout.addLayout(buttons)

        window.parkingBusyChanged.connect(self._on_parking_busy)
        if hasattr(window, 'closePendingChanged'):
            window.closePendingChanged.connect(lambda _v: self.update_buttons())
        if hasattr(window, 'runnersChanged'):
            window.runnersChanged.connect(self.update_buttons)
        if hasattr(window, 'textureActionBusyChanged'):
            window.textureActionBusyChanged.connect(lambda _v: self.update_buttons())
        self._read_parked()
        self._on_mode()

    # --- точки взаємодії (перевизначаються в тестах) -----------------------------------
    def _confirm(self, title: str, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _warn(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def _open_path(self, path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # --- стан і кнопки --------------------------------------------------------------------
    @property
    def partial(self) -> bool:
        return self.partial_radio.isChecked()

    def running(self) -> bool:
        return self.runner.is_running()

    def _close_pending(self) -> bool:
        return bool(getattr(self.window_, 'close_pending', False))

    def _other_busy(self) -> bool:
        w = self.window_
        any_running = getattr(w, 'any_runner_running', None)
        return bool(getattr(w, 'parking_busy', False)
                    or getattr(w, 'texture_action_busy', False)
                    or (any_running is not None and any_running() and not self.running()))

    def _read_parked(self) -> None:
        try:
            self.parked = parking.state(self.root) is not None
        except (RuntimeError, OSError):
            self.parked = True

    def _on_parking_busy(self, busy: bool) -> None:
        if not busy:
            self._read_parked()
        self.update_buttons()

    def _on_mode(self, *_a) -> None:
        flags = bl.mode_flags(self.partial, self.convert_png.isChecked())
        self.convert_png.setChecked(flags['convert_png'])
        self.convert_png.setEnabled(flags['convert_png_enabled'] and not self.running())
        self.update_buttons()

    def update_buttons(self) -> None:
        running = self.running()
        other = self._other_busy()
        cp = self._close_pending()
        flags = bl.mode_flags(self.partial, self.convert_png.isChecked())
        self.build_button.setEnabled(
            bl.build_enabled(running=running, other_busy=other, close_pending=cp))
        self.cancel_button.setEnabled(running and not cp)
        self.full_radio.setEnabled(not running)
        self.partial_radio.setEnabled(not running)
        self.convert_png.setEnabled(flags['convert_png_enabled'] and not running)
        busy = running or other
        self.install_button.setEnabled(bl.install_enabled(
            mod_dir=self.mod_dir, parked=self.parked, busy=busy, close_pending=cp))
        self.install_button.setToolTip(
            bl.install_tooltip(mod_dir=self.mod_dir, parked=self.parked, busy=busy))

    # --- збірка -----------------------------------------------------------------------------
    def start_build(self) -> None:
        if not self.build_button.isEnabled():
            return
        self.state = bl.BuildState()
        self.mod_dir = None
        self._cancelled = False
        self.stage_list.clear()
        self.stale_view.hide()
        self.stale_view.clear()
        self.textures_label.setText(bl.textures_text(None))
        self.result_label.setText('')
        flags = bl.mode_flags(self.partial, self.convert_png.isChecked())
        argv = jobs.full_build_command(self.root, partial=self.partial,
                                       convert_png=flags['convert_png'])
        self.window_.append_log('Збірка: ' + ' '.join(argv[1:]))
        self.window_.set_status_text('Збираю мод…')
        self.window_.set_progress(0, 0)
        self.runner.start(argv, self.root)
        self.update_buttons()

    def cancel_build(self) -> None:
        if self.running():
            self._cancelled = True
            self.window_.set_status_text('Скасовую збірку…')
            self.runner.cancel()

    def _on_event(self, ev: dict) -> None:
        bl.apply_event(self.state, ev)
        kind = ev.get('event')
        if kind == 'textures':
            info = self.state.textures
            self.textures_label.setText(bl.textures_text(info))
            stale = bl.stale_text(info)
            self.stale_view.setPlainText(stale)
            self.stale_view.setVisible(bool(stale))
        if kind in ('stage', 'stage-done', 'error'):
            self._render_stages()
        if kind == 'stage':
            self.window_.set_status_text(f'Етап {ev.get("index", "?")}/{ev.get("total", "?")}: '
                                         f'{ev.get("title", ev.get("key", ""))}')
            total = int(ev.get('total') or 0)
            if total > 0:
                self.window_.set_progress(max(int(ev.get('index') or 1) - 1, 0), total)

    def _render_stages(self) -> None:
        self.stage_list.clear()
        for s in self.state.stages:
            self.stage_list.addItem(bl.stage_text(s))

    def _on_finished(self, code: int) -> None:
        bl.finish(self.state, code, cancelled=self._cancelled)
        self._render_stages()
        ok = bl.succeeded(self.state)
        self.mod_dir = self.state.mod_dir if ok else None
        if ok:
            done, total = bl.progress_of(self.state)
            self.window_.set_progress(total, max(total, 1))
            self.result_label.setText(f'Збірка готова: {self.mod_dir}\n'
                                      'Це лише збірка; у грі її ще не перевірено.')
            self.window_.set_status_text('Збірку завершено (у грі ще не перевірено).')
            self.window_.append_log(f'Збірка готова: {self.mod_dir}')
        elif self._cancelled:
            self.window_.set_progress(0)
            self.result_label.setText('Збірку скасовано.')
            self.window_.set_status_text('Збірку скасовано.')
        else:
            self.window_.set_progress(0)
            msg = self.state.error_message or f'Збірка не вдалася (код {code}).'
            if self.state.error_log:
                msg += f'\nЖурнал: {self.state.error_log}'
            self.result_label.setText(f'Помилка: {msg}')
            self.window_.set_status_text('Збірка не вдалася, див. журнал.')
            self.window_.show_log(True)
        self.update_buttons()
        self.buildFinished.emit(ok)

    # --- встановлення -----------------------------------------------------------------------
    def install(self) -> None:
        mod_dir = self.mod_dir
        if mod_dir is None or not self.install_button.isEnabled():
            return
        mods = settings.read(self.root).get('MODS_DIR', '')
        if not mods:
            self._warn('Встановити в гру', 'Не задано теку ~mods (вкладка «Налаштування»).')
            return
        if not self._confirm('Встановити в гру', bl.install_text(mods, mod_dir)):
            return
        root = self.root

        def done(value, error) -> None:
            if error is not None:
                self.window_.append_log(f'Помилка встановлення мода: {error}')
                self.window_.set_status_text('Мод не встановлено.')
                self._warn('Встановити в гру', str(error))
            else:
                self.window_.append_log(f'Мод встановлено в {mods}. Резервна копія: {value}')
                self.window_.set_status_text('Мод встановлено в гру. Перевірте його в грі.')
                self.result_label.setText(f'Встановлено в {mods}.\nРезервна копія: {value}')
            self._read_parked()
            self.update_buttons()

        if not self.window_.run_parking(
                lambda: parking.install_full(root, Path(mods), mod_dir), done):
            self.window_.set_status_text('Зачекайте: триває операція з ~mods.')

    def open_dist(self) -> None:
        self._open_path(self.root / 'dist')
