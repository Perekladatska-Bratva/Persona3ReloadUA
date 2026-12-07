"""Діалог зіставлення файлів від художників з рядками каталогу.

Кожен файл — рядок таблиці: назва, результат зіставлення, вибір рядка каталогу (для
неоднозначних і незнайдених — вручну), примітки (дублікати, розмір). Дублікати
(кілька файлів → той самий рядок) блокують «Підставити».
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QCompleter, QDialog, QDialogButtonBox, QHeaderView,
                               QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core import catalog, intake

from . import texture_logic as tl

SKIP_TEXT = '— не приймати —'
COLUMNS = ('Файл', 'Зіставлення', 'Рядок каталогу', 'Примітки')


class IntakeDialog(QDialog):
    def __init__(self, entries: List[tl.IntakeEntry], rows: Sequence[catalog.TextureRow],
                 parent: Optional[QWidget] = None,
                 size_check: Optional[Callable] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Приймання файлів')
        self.entries = entries
        self._rows: Dict[str, catalog.TextureRow] = {r.rel: r for r in rows}
        self._all = [r.rel for r in rows]
        self._size_check = size_check or intake.size_warning
        self._size_cache: Dict[tuple, Optional[str]] = {}

        intro = QLabel('Перевірте зіставлення. Прийняті файли стануть підстановками лише для '
                       'тесту; у репозиторій їх записує «Зберегти в репозиторій».')
        intro.setWordWrap(True)
        self.table = QTableWidget(len(entries), len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.combos: List[QComboBox] = []
        for i, e in enumerate(entries):
            item = QTableWidgetItem(e.path.name)
            item.setToolTip(str(e.path))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(i, 0, item)
            kind = QTableWidgetItem(e.kind_text)
            kind.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if e.kind != 'matched':
                f = kind.font()
                f.setBold(True)
                kind.setFont(f)
            self.table.setItem(i, 1, kind)
            combo = QComboBox()
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            combo.addItem(SKIP_TEXT)
            combo.addItems(tl.choice_options(e, self._all))
            completer = QCompleter(combo.model(), combo)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            combo.setCompleter(completer)
            combo.setCurrentIndex(0 if e.choice is tl.SKIP else combo.findText(e.choice))
            combo.currentTextChanged.connect(lambda text, idx=i: self._on_choice(idx, text))
            self.table.setCellWidget(i, 2, combo)
            self.combos.append(combo)
            note = QTableWidgetItem('')
            note.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(i, 3, note)

        self.summary = QLabel()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText('Підставити')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Скасувати')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.buttons)
        self.resize(900, 360)
        self._refresh()

    # --- вибір ----------------------------------------------------------------------------
    def set_choice(self, index: int, rel: Optional[str]) -> None:
        """Для тестів і програмного вибору: rel або None («не приймати»)."""
        combo = self.combos[index]
        combo.setCurrentIndex(0 if rel is None else combo.findText(rel))

    def _on_choice(self, index: int, text: str) -> None:
        self.entries[index].choice = text if text in self._rows else tl.SKIP
        self._refresh()

    def _size_warning(self, e: tl.IntakeEntry) -> Optional[str]:
        if e.choice is tl.SKIP or e.choice not in self._rows:
            return None
        key = (e.path, e.choice)
        if key not in self._size_cache:
            try:
                self._size_cache[key] = self._size_check(e.path, self._rows[e.choice])
            except OSError as err:
                self._size_cache[key] = f'не вдалося прочитати файл: {err}'
        return self._size_cache[key]

    def _refresh(self) -> None:
        dups = tl.duplicate_targets(self.entries)
        for i, e in enumerate(self.entries):
            note = tl.entry_note(e, dups, self._size_warning(e))
            item = self.table.item(i, 3)
            item.setText(note)
            item.setToolTip(note)
            f = item.font()
            f.setBold(e.choice is not tl.SKIP and e.choice in dups)
            item.setFont(f)
        self.summary.setText(tl.intake_summary(self.entries))
        self.ok_button.setEnabled(not dups and any(e.choice is not tl.SKIP for e in self.entries))

    def overrides(self) -> Dict[str, Path]:
        return tl.accepted_overrides(self.entries)

    def notes(self) -> Dict[Path, str]:
        dups = tl.duplicate_targets(self.entries)
        return {e.path: tl.entry_note(e, dups, self._size_warning(e)) for e in self.entries}
