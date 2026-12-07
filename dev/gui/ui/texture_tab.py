"""Вкладка «Тест текстур»: фільтри й дерево тек, таблиця, прев'ю з деталями й діями,
приймання файлів від художників, тестова збірка та встановлення в гру.

Довгі операції (каталог, позначки, збереження, декодування прев'ю) виконуються у фоні;
публікація DDS (і крок публікації в «Позначити ready…») — окремим процесом
`texture_cache.py publish --json-events` через `Runner`: прогрес i/N, таймер, «Скасувати».
Паркування — лише через `MainWindow.run_parking`.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from PySide6.QtCore import QItemSelectionModel, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QGroupBox,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSplitter, QTableView, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from core import catalog, intake, jobs, parking, settings
import readiness

from . import texture_logic as tl
from .intake_dialog import IntakeDialog
from .preview import Preview
from .runner import Runner, run_in_background
from .settings_tab import safe_validate
from .texture_model import TextureFilter, TextureModel

LOADING_TEXT = 'Завантаження каталогу…'
TITLE = 'Тест текстур'
_BUILD_KEYS = ('GAME_PAKS', 'RETOC', 'FONT_PAK')
_FOLDER_ROLE = Qt.ItemDataRole.UserRole + 10


class TextureTab(QWidget):
    logLine = Signal(str)          # безпечно випромінювати з фонового потоку
    catalogLoaded = Signal()
    actionFinished = Signal(str, bool)   # назва дії, успіх

    def __init__(self, window, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.window_ = window
        self.root = Path(window.root)
        self.overrides: Dict[str, Path] = {}
        self.loaded = False
        self.loading = False
        self._reload_again = False
        self._busy_action: Optional[str] = None
        self._result_status: Optional[str] = None   # підсумок дії: не затирати «Каталог…»
        self._pending_select: Optional[set] = None
        self._restoring = False   # під час перезавантаження каталогу прев'ю не чіпаємо
        self.mod_dir: Optional[Path] = None
        self._dist_before: set = set()
        self._completed: List[Path] = []
        self.parked = False
        self.setAcceptDrops(True)

        self.model = TextureModel(self)
        self.proxy = TextureFilter(self)
        self.proxy.setSourceModel(self.model)

        self.runner = Runner(self)
        window.attach_runner(self.runner)
        self.runner.line.connect(self._on_build_line)
        self.runner.finished.connect(self._on_build_finished)
        # Публікація DDS: обробники вкладки підключено ДО attach_runner, щоб після
        # скасування під час закриття вікна вкладка звільнилась раніше, ніж вікно закриється.
        self.publish_runner = Runner(self)
        self.publish_runner.event.connect(self._on_publish_event)
        self.publish_runner.finished.connect(self._on_publish_finished)
        window.attach_runner(self.publish_runner)
        self._publish: Optional[tl.PublishProgress] = None
        self._publish_then: Optional[Callable[[dict], None]] = None
        self._publish_cancelled = False
        self._publish_started = 0.0
        self._publish_timer = QTimer(self)
        self._publish_timer.setInterval(1000)
        self._publish_timer.timeout.connect(self._show_publish_progress)
        self.logLine.connect(window.append_log)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_centre())
        splitter.addWidget(self._build_right())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([230, 560, 330])

        layout = QVBoxLayout(self)
        layout.addWidget(splitter, 1)
        layout.addLayout(self._build_bottom())

        window.parkingBusyChanged.connect(self._on_parking_busy)
        if hasattr(window, 'closePendingChanged'):
            window.closePendingChanged.connect(lambda _v: self.update_buttons())
        if hasattr(window, 'runnersChanged'):
            window.runnersChanged.connect(self.update_buttons)
        self._read_parked()
        self.update_buttons()
        self.refresh()

    # --- побудова ---------------------------------------------------------------------------
    def _build_left(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Пошук за шляхом…')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filters)
        v.addWidget(self.search)

        self.status_checks: Dict[str, QCheckBox] = {}
        box = QGroupBox('Статус')
        bl = QVBoxLayout(box)
        for s in tl.STATUSES:
            cb = QCheckBox(s)
            cb.setChecked(True)
            cb.toggled.connect(self.apply_filters)
            self.status_checks[s] = cb
            bl.addWidget(cb)
        self.only_reset = QCheckBox('лише скинуті')
        f = self.only_reset.font()
        f.setBold(True)
        self.only_reset.setFont(f)
        self.only_reset.toggled.connect(self.apply_filters)
        bl.addWidget(self.only_reset)
        v.addWidget(box)

        self.source_checks: Dict[str, QCheckBox] = {}
        box = QGroupBox('Джерело')
        bl = QVBoxLayout(box)
        for s in tl.SOURCES:
            cb = QCheckBox(tl.SOURCE_LABELS[s])
            cb.setChecked(True)
            cb.toggled.connect(self.apply_filters)
            self.source_checks[s] = cb
            bl.addWidget(cb)
        v.addWidget(box)

        self.dds_checks: Dict[str, QCheckBox] = {}
        box = QGroupBox('Стан DDS')
        bl = QVBoxLayout(box)
        for s in tl.DDS_STATES:
            cb = QCheckBox(tl.dds_text(s))
            cb.setToolTip(s)
            cb.setChecked(True)
            cb.toggled.connect(self.apply_filters)
            self.dds_checks[s] = cb
            bl.addWidget(cb)
        v.addWidget(box)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabel('Теки')
        self.tree.itemSelectionChanged.connect(self.apply_filters)
        v.addWidget(self.tree, 1)
        return w

    def _build_centre(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.refresh_button = QPushButton('Оновити')
        self.refresh_button.clicked.connect(self.refresh)
        self.add_button = QPushButton('Додати файли…')
        self.add_button.setToolTip('PNG/DDS від художника; також можна перетягнути файли у вікно')
        self.add_button.clicked.connect(self._on_add_files)
        self.save_button = QPushButton('Зберегти в репозиторій')
        self.save_button.setToolTip('Записати вибрані підстановки в texture/png або texture/dds '
                                    '(попередній файл — у workspace/backups/)')
        self.save_button.clicked.connect(self.save_overrides)
        for b in (self.refresh_button, self.add_button, self.save_button):
            top.addWidget(b)
        top.addStretch(1)
        self.count_label = QLabel()
        top.addWidget(self.count_label)
        v.addLayout(top)

        self.loading_label = QLabel(LOADING_TEXT)
        self.loading_label.hide()
        v.addWidget(self.loading_label)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)  # назва файлу лишається видимою
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(tl.COLUMNS)):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.selectionModel().selectionChanged.connect(self._on_selection)
        self.table.selectionModel().currentRowChanged.connect(self._on_selection)
        v.addWidget(self.table, 1)
        return w

    def _build_right(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.preview = Preview(self.root)
        v.addWidget(self.preview, 1)
        box = QGroupBox('Дії з вибраними')
        bl = QVBoxLayout(box)
        self.action_buttons: Dict[str, QPushButton] = {}
        self._default_tips: Dict[str, str] = {}
        for key, text, slot, tip in (
                ('override', 'Підставити файл…', self.choose_override,
                 'Використати інший PNG/DDS лише для тесту'),
                ('clear_override', 'Скинути підстановку', self.clear_overrides, ''),
                ('mark_tested', 'Позначити tested', self.mark_tested,
                 'Перевірено в грі; позначка прив’язана до хешів файлів'),
                ('mark_ready', 'Позначити ready…', self.mark_ready,
                 'Готово до релізу; застарілий DDS спершу буде опубліковано'),
                ('publish', 'Опублікувати DDS', self.publish_dds,
                 'Конвертувати PNG → DDS у texture/dds'),
                ('open_folder', 'Відкрити в теці', self.open_folder, '')):
            b = QPushButton(text)
            b.clicked.connect(slot)
            self._default_tips[key] = tip
            if tip:
                b.setToolTip(tip)
            self.action_buttons[key] = b
            bl.addWidget(b)
        v.addWidget(box)
        return w

    def _build_bottom(self) -> QHBoxLayout:
        h = QHBoxLayout()
        self.build_button = QPushButton(tl.build_button_text(0))
        self.build_button.clicked.connect(self.build_test)
        self.allow_resize = QCheckBox('дозволити зміну розміру')
        self.allow_resize.setToolTip('Дозволити PNG з розміром, відмінним від оригіналу')
        self.install_button = QPushButton('Встановити в гру')
        self.install_button.clicked.connect(self.install_test)
        self.remove_button = QPushButton('Прибрати тест')
        self.remove_button.clicked.connect(self.window_.remove_test)
        self.result_button = QPushButton('Відкрити результат')
        self.result_button.clicked.connect(self.open_result)
        self.result_label = QLabel('')
        self.cancel_button = QPushButton('Скасувати')
        self.cancel_button.setToolTip('Зупинити публікацію DDS; поточний DDS і статус не зміняться')
        self.cancel_button.clicked.connect(self.cancel_publish)
        h.addWidget(self.build_button)
        h.addWidget(self.allow_resize)
        h.addSpacing(12)
        h.addWidget(self.install_button)
        h.addWidget(self.remove_button)
        h.addWidget(self.result_button)
        h.addWidget(self.result_label, 1)
        h.addWidget(self.cancel_button)
        return h

    # --- точки взаємодії (перевизначаються в тестах) -----------------------------------
    def _ask_note(self) -> Optional[str]:
        text, ok = QInputDialog.getMultiLineText(self, 'Позначити ready',
                                                 'Примітка (необов’язково):')
        return text.strip() if ok else None

    def _confirm(self, title: str, text: str, details: str = '') -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        if details:
            box.setDetailedText(details)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _warn(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def _exec_dialog(self, dialog: QDialog) -> bool:
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _choose_file(self) -> Optional[Path]:
        name, _ = QFileDialog.getOpenFileName(self, 'Підставити файл', '',
                                              'Зображення (*.png *.dds)')
        return Path(name) if name else None

    def _choose_files(self) -> List[Path]:
        names, _ = QFileDialog.getOpenFileNames(self, 'Додати файли від художника', '',
                                                'Зображення (*.png *.dds)')
        return [Path(n) for n in names]

    def _open_path(self, path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _publish_command(self, rels: Sequence[str]) -> List[str]:
        return jobs.texture_publish_command(self.root, rels)

    # --- стан і кнопки --------------------------------------------------------------------
    def busy(self) -> bool:
        w = self.window_
        any_running = getattr(w, 'any_runner_running', None)
        return (self._busy_action is not None or self.runner.is_running()
                or bool(any_running and any_running())
                or bool(getattr(w, 'parking_busy', False)) or bool(getattr(w, 'close_pending', False)))

    def selected_rows(self) -> List[catalog.TextureRow]:
        sm = self.table.selectionModel()
        out = []
        for idx in sorted(sm.selectedRows(), key=lambda i: i.row()):
            r = self.model.row_at(self.proxy.mapToSource(idx).row())
            if r is not None:
                out.append(r)
        return out

    def current_row(self) -> Optional[catalog.TextureRow]:
        sel = self.selected_rows()
        idx = self.table.currentIndex()
        if idx.isValid():
            r = self.model.row_at(self.proxy.mapToSource(idx).row())
            if r is not None and any(s.rel == r.rel for s in sel):
                return r
        return sel[0] if sel else None

    def update_buttons(self) -> None:
        sel = self.selected_rows() if self.loaded else []
        state = tl.TabState(loaded=self.loaded, selected=sel, busy=self.busy(),
                            parked=self.parked, mod_dir=self.mod_dir, overrides=self.overrides)
        en = tl.enabled_actions(state)
        self.refresh_button.setEnabled(en['refresh'])
        self.add_button.setEnabled(en['add_files'])
        self.save_button.setEnabled(en['save_repo'])
        for key, b in self.action_buttons.items():
            b.setEnabled(en[key])
        self.build_button.setText(tl.build_button_text(len(sel)))
        self.build_button.setEnabled(en['build'])
        self.allow_resize.setEnabled(not self.busy())
        self.install_button.setEnabled(en['install'])
        self.remove_button.setEnabled(en['remove_test'])
        self.result_button.setEnabled(en['open_result'])
        self.cancel_button.setEnabled(self.publish_runner.is_running() and not self._publish_cancelled)
        for key, tip in tl.mark_tooltips(state).items():
            self.action_buttons[key].setToolTip(tip or self._default_tips[key])
        self.count_label.setText(tl.shown_text(self.proxy.rowCount(), self.model.rowCount(),
                                               len(sel)))
        self.setAcceptDrops(en['add_files'])

    def _read_parked(self) -> None:
        try:
            self.parked = parking.state(self.root) is not None
        except (RuntimeError, OSError):
            self.parked = True  # пошкоджений стан: спершу «Повернути» в банері

    def _on_parking_busy(self, busy: bool) -> None:
        if not busy:
            self._read_parked()
        self.update_buttons()

    # --- каталог і фільтри -------------------------------------------------------------------
    def refresh(self) -> None:
        if self.loading:
            self._reload_again = True
            return
        self.loading = True
        self.loading_label.show()
        if self._result_status is None:
            self.window_.set_status_text(LOADING_TEXT)
        root, overrides = self.root, dict(self.overrides)
        run_in_background(lambda: catalog.build_catalog(root, overrides), self._on_catalog)
        self.update_buttons()

    def _on_catalog(self, rows, error) -> None:
        self.loading = False
        if self._reload_again:
            self._reload_again = False
            self.refresh()
            return
        self.loading_label.hide()
        if error is not None:
            self._result_status = None
            self.window_.append_log(f'Не вдалося завантажити каталог текстур: {error}')
            self.window_.set_status_text('Не вдалося завантажити каталог текстур.')
            self.update_buttons()
            return
        keep = self._pending_select
        self._pending_select = None
        if keep is None:
            keep = {r.rel for r in self.selected_rows()}
        current = self.current_row()
        current_rel = current.rel if current is not None else None
        self._restoring = True
        try:
            self.model.set_rows(rows)
            self.loaded = True
            self._update_counts()
            self._fill_tree()
            self.select_rels(keep, current_rel)
        finally:
            self._restoring = False
        self.window_.set_texture_count(len(rows))
        result, self._result_status = self._result_status, None
        self.window_.set_status_text(result or f'Каталог текстур: {len(rows)}.')
        self._on_selection()
        self.catalogLoaded.emit()

    def select_rels(self, rels, current: Optional[str] = None) -> None:
        sm = self.table.selectionModel()
        sm.clearSelection()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        first = None
        for rel in rels:
            src = self.model.row_of(rel)
            if src < 0:
                continue
            idx = self.proxy.mapFromSource(self.model.index(src, 0))
            if not idx.isValid():
                continue
            sm.select(idx, flags)
            if first is None or rel == current:
                first = idx
        if first is not None:
            sm.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.table.scrollTo(first)

    def _update_counts(self) -> None:
        rows = self.model.rows()
        st = tl.status_counts(rows)
        for s, cb in self.status_checks.items():
            cb.setText(tl.with_count(s, st.get(s, 0)))
        self.only_reset.setText(tl.with_count('лише скинуті', st['reset']))
        src = tl.value_counts(rows, 'source')
        for s, cb in self.source_checks.items():
            cb.setText(tl.with_count(tl.SOURCE_LABELS[s], src.get(s, 0)))
        dds = tl.value_counts(rows, 'dds_state')
        for s, cb in self.dds_checks.items():
            cb.setText(tl.with_count(tl.dds_text(s), dds.get(s, 0)))

    def _fill_tree(self) -> None:
        selected = self._selected_folder()
        self.tree.blockSignals(True)
        self.tree.clear()
        top = QTreeWidgetItem([tl.with_count('Усі теки', self.model.rowCount())])
        top.setData(0, _FOLDER_ROLE, '')
        self.tree.addTopLevelItem(top)
        target = top

        def add(parent, nodes):
            nonlocal target
            for n in nodes:
                item = QTreeWidgetItem([tl.with_count(n.name, n.count)])
                item.setData(0, _FOLDER_ROLE, n.path)
                item.setToolTip(0, n.path)
                parent.addChild(item)
                if n.path == selected:
                    target = item
                add(item, n.children)

        add(top, tl.folder_tree(catalog.folder_counts(self.model.rows())))
        top.setExpanded(True)
        target.setSelected(True)
        p = target.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()
        self.tree.blockSignals(False)
        self.apply_filters()

    def _selected_folder(self) -> str:
        items = self.tree.selectedItems()
        return (items[0].data(0, _FOLDER_ROLE) or '') if items else ''

    def filter_spec(self) -> catalog.FilterSpec:
        return catalog.FilterSpec(
            search=self.search.text().strip(),
            statuses=frozenset(s for s, cb in self.status_checks.items() if cb.isChecked()),
            only_reset=self.only_reset.isChecked(),
            sources=frozenset(s for s, cb in self.source_checks.items() if cb.isChecked()),
            dds_states=frozenset(s for s, cb in self.dds_checks.items() if cb.isChecked()),
            folder=self._selected_folder())

    def apply_filters(self, *_args) -> None:
        self.proxy.set_spec(self.filter_spec())
        self._on_selection()

    def _on_selection(self, *_args) -> None:
        if self._restoring:
            return
        sel = self.selected_rows()
        self.preview.set_row(self.current_row(), len(sel))
        self.update_buttons()

    # --- фонові дії -------------------------------------------------------------------------
    def _run_action(self, name: str, fn: Callable[[], object],
                    on_ok: Optional[Callable[[object], Optional[str]]] = None,
                    error_text: Optional[str] = None) -> bool:
        if not self._claim(name):
            return False
        run_in_background(fn, lambda value, error: self._finish(name, value, error, on_ok,
                                                                 error_text))
        return True

    def _claim(self, name: str) -> bool:
        """Займає вкладку й вікно (texture_action_busy) на всю дію; False — зайнято."""
        if self.busy():
            return False
        self._busy_action = name
        self._set_window_busy(True)
        self.window_.set_status_text(f'{name}…')
        self.window_.set_progress(0, 0)
        self.update_buttons()
        return True

    def _finish(self, name: str, value, error,
                on_ok: Optional[Callable[[object], Optional[str]]] = None,
                error_text: Optional[str] = None, *, cancelled: bool = False) -> None:
        self._busy_action = None
        self._set_window_busy(False)
        self.window_.set_progress(0)
        if cancelled:
            status = tl.PUBLISH_CANCELLED
            self.window_.append_log(f'{name}: {status}')
        elif error is not None:
            status = f'{name}: помилка.'
            self.window_.append_log(f'{name}: помилка: {error}')
        else:
            msg = on_ok(value) if on_ok is not None else None
            status = msg or f'{name}: готово.'
            if msg:
                self.window_.append_log(msg)
        self.window_.set_status_text(status)
        self._result_status = status   # лишається після перезавантаження каталогу
        if error is not None and not cancelled:
            self._warn(name, (error_text + '\n\n' if error_text else '') + str(error))
        self.update_buttons()
        self.refresh()
        self.actionFinished.emit(name, error is None and not cancelled)

    # --- публікація DDS окремим процесом ---------------------------------------------------
    def _start_publish(self, rels: Sequence[str], then: Callable[[dict], None]) -> None:
        """Вкладка вже зайнята (_claim). then(result) — після події publish-done і коду 0."""
        self._publish = tl.PublishProgress(total=len(rels))
        self._publish_then = then
        self._publish_cancelled = False
        self._publish_started = time.monotonic()
        self._publish_timer.start()
        self._show_publish_progress()
        try:
            self.publish_runner.start(self._publish_command(rels), self.root)
        except (RuntimeError, ValueError, OSError) as e:
            self._publish_timer.stop()
            self._publish, self._publish_then = None, None
            self._finish(self._busy_action or 'Публікація DDS', None, e,
                         error_text='DDS не опубліковано; поточні файли й статус не змінено.')
            return
        self.update_buttons()

    def _show_publish_progress(self) -> None:
        if self._publish is None or self._publish_cancelled:
            return
        self.window_.set_status_text(self._publish.text(time.monotonic() - self._publish_started))
        self.window_.set_progress(*self._publish.bar())

    def _on_publish_event(self, ev: dict) -> None:
        if self._publish is not None:
            self._publish.feed(ev)
            self._show_publish_progress()

    def cancel_publish(self) -> None:
        if not self.publish_runner.is_running() or self._publish_cancelled:
            return
        self._publish_cancelled = True
        self.window_.set_status_text('Скасовую публікацію DDS…')
        self.window_.append_log('Публікацію DDS скасовано користувачем; зупиняю процес.')
        self.publish_runner.cancel()
        self.update_buttons()

    def _on_publish_finished(self, code: int) -> None:
        self._publish_timer.stop()
        progress, then = self._publish or tl.PublishProgress(), self._publish_then
        # Закриття вікна скасовує Runner напряму (MainWindow.closeEvent) — теж «скасовано».
        closing = bool(getattr(self.window_, 'close_pending', False))
        cancelled = self._publish_cancelled or (closing and code != 0)
        self._publish, self._publish_then, self._publish_cancelled = None, None, False
        name = self._busy_action or 'Публікація DDS'
        if cancelled:
            self._finish(name, None, None, cancelled=True)
        elif code == 0 and progress.result is not None and then is not None:
            then(progress.result)
        else:
            self._finish(name, None, RuntimeError(tl.publish_failure(progress, code)),
                         error_text='DDS не опубліковано; поточні файли й статус не змінено.')

    def _set_window_busy(self, busy: bool) -> None:
        setter = getattr(self.window_, 'set_texture_action_busy', None)
        if setter is not None:
            setter(busy)

    def mark_tested(self) -> None:
        rels = [r.rel for r in self.selected_rows()]
        if not rels:
            return
        root = self.root
        self._run_action(
            'Позначка tested',
            lambda: tl.tested_job(root, rels, readiness.current_user(root)),
            lambda n: f'Позначено tested: {n}.', error_text='Позначку tested не записано.')

    def mark_ready(self) -> None:
        """План (фон) → публікація DDS окремим процесом (за потреби) → позначка (фон).
        Записуються саме опубліковані/перевірені пари хешів (I1)."""
        rels = [r.rel for r in self.selected_rows()]
        if not rels:
            return
        note = self._ask_note()
        if note is None:
            return
        name, root = 'Позначка ready', self.root
        error_text = 'Публікацію DDS або позначку не виконано; статус не змінено.'
        if not self._claim(name):
            return

        def ok(res) -> str:
            pub = res.get('published')
            extra = (f' (DDS опубліковано: оновлено {pub["updated"]}, без змін {pub["unchanged"]}'
                     + tl.backups_text(pub) + ')' if pub else '')
            return f'Позначено ready: {res["marked"]}{extra}.'

        def mark(plan, by, published) -> None:
            if getattr(self.window_, 'close_pending', False):
                self._finish(name, None, None, cancelled=True)   # вікно закривається
                return
            self.window_.set_status_text(f'{name}: запис позначки…')
            self.window_.set_progress(0, 0)
            run_in_background(lambda: tl.ready_mark(root, plan, note, by, published),
                              lambda v, e: self._finish(name, v, e, ok, error_text))

        def planned(value, error) -> None:
            if error is not None:
                self._finish(name, None, error, error_text=error_text)
                return
            plan, by = value
            if not plan.need:
                mark(plan, by, None)
                return
            if getattr(self.window_, 'close_pending', False):
                self._finish(name, None, None, cancelled=True)
                return
            self.window_.append_log(f'Публікація DDS перед позначкою ready: {len(plan.need)}')
            self._start_publish(plan.need, lambda res: mark(plan, by, res))

        run_in_background(lambda: (tl.ready_plan(root, rels), readiness.current_user(root)),
                          planned)

    def publish_dds(self) -> None:
        rels = [r.rel for r in self.selected_rows() if r.png is not None]
        if not rels:
            return
        name = 'Публікація DDS'
        if not self._claim(name):
            return
        self._start_publish(rels, lambda res: self._finish(
            name, res, None,
            lambda r: (f'DDS опубліковано: оновлено {r["updated"]}, без змін {r["unchanged"]}'
                       + tl.backups_text(r) + '.')))

    def choose_override(self) -> None:
        sel = self.selected_rows()
        if len(sel) != 1:
            return
        row = sel[0]
        path = self._choose_file()
        if path is None:
            return
        if path.suffix.lower() not in intake.ACCEPTED:
            self._warn('Підставити файл', 'Підтримуються лише PNG і DDS.')
            return
        warning = intake.size_warning(path, row)
        if warning and not self._confirm('Підставити файл',
                                         f'{path.name}: {warning}.\n\nПідставити все одно?'):
            return
        self.overrides[row.rel] = path
        self.window_.append_log(f'Підстановка: {row.rel} ← {path}')
        self.refresh()

    def clear_overrides(self) -> None:
        removed = [r.rel for r in self.selected_rows() if self.overrides.pop(r.rel, None)]
        if removed:
            self.window_.append_log('Підстановку скинуто: ' + ', '.join(removed))
            self.refresh()

    def open_folder(self) -> None:
        sel = self.selected_rows()
        if len(sel) == 1 and tl.folder_of(sel[0]) is not None:
            self._open_path(tl.folder_of(sel[0]))

    # --- приймання файлів -------------------------------------------------------------------
    def _on_add_files(self) -> None:
        paths = self._choose_files()
        if paths:
            self.add_files(paths)

    def add_files(self, paths: Sequence[Path]) -> Dict[str, Path]:
        """Зіставлення → діалог → підстановки. Повертає прийняті підстановки."""
        if not self.loaded or self.busy():
            return {}
        files = tl.droppable(paths)
        skipped = [Path(p).name for p in paths if Path(p) not in files]
        if skipped:
            self.window_.append_log('Пропущено (не PNG/DDS): ' + ', '.join(skipped))
        if not files:
            self._warn('Приймання файлів', 'Немає файлів PNG або DDS.')
            return {}
        rows = self.model.rows()
        entries = tl.intake_entries(intake.match(files, rows))
        dialog = IntakeDialog(entries, rows, self)
        try:
            if not self._exec_dialog(dialog):
                return {}
            accepted = dialog.overrides()
            notes = dialog.notes()
        finally:
            dialog.deleteLater()
        for rel, path in accepted.items():
            note = notes.get(path)
            self.window_.append_log(f'Підстановка: {rel} ← {path}' + (f' ({note})' if note else ''))
        if accepted:
            self.overrides.update(accepted)
            self._pending_select = set(accepted)
            self.refresh()
        return accepted

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        md = event.mimeData()
        if md.hasUrls() and tl.droppable(Path(u.toLocalFile()) for u in md.urls() if u.isLocalFile()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        event.acceptProposedAction()
        self.add_files(paths)

    def save_overrides(self) -> None:
        items = [(r.rel, self.overrides[r.rel]) for r in self.selected_rows()
                 if r.rel in self.overrides]
        if not items:
            return
        rows = {r.rel: r for r in self.selected_rows()}
        dds_over_png = [rel for rel, src in items
                        if src.suffix.lower() == '.dds' and rows[rel].png is not None]
        if dds_over_png and not self._confirm('Зберегти в репозиторій', tl.DDS_OVER_PNG_WARNING,
                                              '\n'.join(dds_over_png)):
            return
        listing = '\n'.join(f'{rel} ← {src}' for rel, src in items)
        if not self._confirm('Зберегти в репозиторій',
                             f'Записати підстановки в репозиторій ({len(items)})?\n'
                             'Наявні файли буде скопійовано в workspace/backups/<час>/. '
                             'Статус текстур скинеться за хешем.', listing):
            return
        root = self.root

        def work():
            done = []
            for rel, src in items:
                done.append((rel, src, intake.save_to_repo(root, rel, src)))
            return done

        def ok(done) -> str:
            for rel, src, target in done:
                if self.overrides.get(rel) == src:
                    del self.overrides[rel]
                self.window_.append_log(f'Збережено: {src} → {target}')
            if hasattr(self.window_, 'refresh_uncommitted'):
                self.window_.refresh_uncommitted()
            return f'Збережено в репозиторій: {len(done)}.'

        self._run_action('Збереження в репозиторій', work, ok)

    # --- тестова збірка та встановлення -----------------------------------------------------
    def build_test(self) -> None:
        sel = self.selected_rows()
        if not sel or self.busy():
            return
        values = settings.read(self.root)
        validation = safe_validate(values)
        bad = [f'{k}: {validation.get(k, (False, "?"))[1]}' for k in _BUILD_KEYS
               if not validation.get(k, (False, ''))[0]]
        if bad:
            self._warn('Зібрати тест', 'Перевірте шляхи у вкладці «Налаштування»:\n' + '\n'.join(bad))
            return
        textures = tl.textures_for_test(sel, self.overrides)
        try:
            argv, job = jobs.texture_test_command(self.root, values, textures,
                                                  self.allow_resize.isChecked())
        except (OSError, KeyError) as e:
            self._warn('Зібрати тест', f'Не вдалося підготувати збірку: {e}')
            return
        self.window_.append_log(f'Тестова збірка: {len(textures)} текстур(и), завдання {job}')
        self.window_.set_status_text(f'Збираю тест ({len(textures)})…')
        self.window_.set_progress(0, 3)
        # Результат — лише з цього запуску (див. _on_build_finished).
        self.mod_dir = None
        self.result_label.setText('')
        self._completed = []
        self._dist_before = tl.dist_dirs(self.root)
        self.runner.start(argv, self.root)
        self.update_buttons()

    def _on_build_line(self, line: str) -> None:
        done = tl.completed_mod_dir(line)
        if done is not None:
            self._completed.append(done)
        st = tl.stage_progress(line)
        if st is not None:
            self.window_.set_progress(st[0], st[1])

    def _on_build_finished(self, code: int) -> None:
        self.mod_dir = None
        if code == 0:
            self.mod_dir = tl.pick_mod_dir(self.root, self._completed, self._dist_before)
        if code == 0 and self.mod_dir is not None:
            self.window_.set_progress(3, 3)
            where = str(self.mod_dir.parent)
            self.result_label.setText(f'Результат: {where}')
            self.window_.set_status_text('Тестову збірку завершено (у грі ще не перевірено).')
            self.window_.append_log(f'Тестова збірка готова: {where}')
        elif code == 0:
            self.window_.set_progress(0)
            self.window_.set_status_text('Збірка завершилась, але її результат не знайдено; '
                                         'встановлення вимкнено.')
            self.window_.append_log('Не вдалося однозначно визначити теку результату цієї '
                                    'збірки (рядок «Completed…» або одна нова тека dist/).')
            self.window_.show_log(True)
        else:
            self.window_.set_progress(0)
            self.window_.set_status_text(f'Тестова збірка не вдалася (код {code}), див. журнал.')
            self.window_.show_log(True)
        self.update_buttons()
        self.actionFinished.emit('Тестова збірка', code == 0)

    def install_test(self) -> None:
        mod_dir = self.mod_dir
        if mod_dir is None or self.busy():
            return
        mods = settings.read(self.root).get('MODS_DIR', '')
        if not mods:
            self._warn('Встановити в гру', 'Не задано теку ~mods (вкладка «Налаштування»).')
            return
        try:
            listing = parking.mods_listing(mods)
        except OSError as e:
            self._warn('Встановити в гру', f'Не вдалося прочитати {mods}: {e}')
            return
        text = (f'Встановити тестовий пак у {mods}?\n'
                f'Збірка: {mod_dir.parent}\n\n'
                + (f'Поточний вміст ~mods ({len(listing)} файл(ів)) буде тимчасово запарковано '
                   'в workspace/parked-mod/ і повернеться кнопкою «Прибрати тест».'
                   if listing else 'Тека ~mods порожня.'))
        if not self._confirm('Встановити в гру', text, '\n'.join(listing)):
            return
        root = self.root

        def done(_value, error) -> None:
            if error is not None:
                self.window_.append_log(f'Помилка встановлення тесту: {error}')
                self.window_.set_status_text('Тест не встановлено.')
                self._warn('Встановити в гру', str(error))
            else:
                self.window_.append_log(f'Тест встановлено в {mods} з {mod_dir}.')
                self.window_.set_status_text('Тест встановлено в гру. Перевірте текстури в грі.')
            self._read_parked()
            self.update_buttons()
            self.actionFinished.emit('Встановлення тесту', error is None)

        if not self.window_.run_parking(
                lambda: parking.install_test(root, Path(mods), mod_dir), done):
            self.window_.set_status_text('Зачекайте: триває операція з ~mods.')

    def open_result(self) -> None:
        if self.mod_dir is not None:
            self._open_path(self.mod_dir.parent)
