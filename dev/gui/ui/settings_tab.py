"""Вкладка «Налаштування»: шляхи GAME_PAKS / RETOC / FONT_PAK / MODS_DIR у config.local.env."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget)

from core import settings
from build.localenv import defaults_for, parse_env_file  # dev/tools у sys.path через core

from .helpers import (env_overridden, initial_form_values, mods_default, settings_updates,
                      validation_label)

TITLE = 'Налаштування'
LABELS = {
    'GAME_PAKS': 'Тека Paks гри (GAME_PAKS)',
    'RETOC': 'Програма retoc (RETOC)',
    'FONT_PAK': 'Пак шрифту (FONT_PAK)',
    'MODS_DIR': 'Тека модів ~mods (MODS_DIR)',
}
_DIR_KEYS = ('GAME_PAKS', 'MODS_DIR')


def safe_validate(values: Dict[str, str]) -> Dict[str, tuple]:
    try:
        return settings.validate(values)
    except OSError as e:
        return {k: (False, f'помилка доступу: {e.strerror or e}') for k in settings.KEYS}


class SettingsTab(QWidget):
    saved = Signal()

    def __init__(self, root, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.root = Path(root)
        self.import_message = ''
        try:
            if settings.import_legacy(self.root):
                self.import_message = ('Імпортовано налаштування старого GUI '
                                       '(workspace/gui-settings.json) у config.local.env.')
        except (OSError, ValueError) as e:
            self.import_message = f'Не вдалося імпортувати старі налаштування: {e}'
        self._load()
        values = self._initial
        overridden = env_overridden(os.environ)
        self._last_auto_mods = mods_default(values['GAME_PAKS'])

        self.fields: Dict[str, QLineEdit] = {}
        self.status_labels: Dict[str, QLabel] = {}
        form = QFormLayout()
        for key in settings.KEYS:
            edit = QLineEdit(values.get(key, ''))
            edit.setClearButtonEnabled(True)
            browse = QToolButton()
            browse.setText('…')
            browse.setToolTip('Вибрати теку' if key in _DIR_KEYS else 'Вибрати файл')
            browse.clicked.connect(lambda *_a, k=key: self._browse(k))
            status = QLabel()
            status.setMinimumWidth(status.fontMetrics().horizontalAdvance(
                validation_label(False, 'немає pakchunk*.utoc')) + 12)
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(browse)
            if key == 'MODS_DIR':
                self.create_button = QPushButton('Створити')
                self.create_button.setToolTip('Створити відсутню теку ~mods')
                self.create_button.clicked.connect(self._create_mods_dir)
                row.addWidget(self.create_button)
            row.addWidget(status)
            form.addRow(LABELS[key], row)
            self.fields[key] = edit
            self.status_labels[key] = status
            edit.textChanged.connect(self._revalidate)
            if key in overridden:
                # Поле показує значення з файлу/типове; запис ключа вимкнено.
                edit.setEnabled(False)
                browse.setEnabled(False)
                edit.setToolTip(f'Перевизначено змінною оточення {key}; '
                                'збережене значення не використовується.')
        self.fields['GAME_PAKS'].textChanged.connect(self._follow_game_paks)

        self.save_button = QPushButton('Зберегти')
        self.save_button.clicked.connect(self.save)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.save_button)

        hint = QLabel('Значення зберігаються в config.local.env у корені репозиторію.')
        hint.setWordWrap(True)
        self.override_label = QLabel()
        self.override_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(self.override_label)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self._revalidate()

    def _load(self) -> None:
        """Значення з config.local.env і типові (без змінних оточення)."""
        cfg = self.root / 'config.local.env'
        self._file_vals = (parse_env_file(cfg.read_bytes().decode('utf-8-sig'))
                           if cfg.is_file() else {})
        self._defaults = defaults_for(self.root)
        self._initial = initial_form_values(self._file_vals, self._defaults)

    def _follow_game_paks(self, text: str) -> None:
        """Якщо MODS_DIR показує обчислене <GAME_PAKS>/~mods, воно стежить за GAME_PAKS."""
        new = mods_default(text.strip())
        mods = self.fields['MODS_DIR']
        if mods.isEnabled() and mods.text().strip() == self._last_auto_mods:
            mods.setText(new)
        self._last_auto_mods = new

    def current_values(self) -> Dict[str, str]:
        return {k: self.fields[k].text().strip() for k in settings.KEYS}

    def _revalidate(self, *_args) -> None:
        values = self.current_values()
        for key, (ok, reason) in safe_validate(values).items():
            self.status_labels[key].setText(validation_label(ok, reason))
        mods = values['MODS_DIR']
        self.create_button.setEnabled(bool(mods) and not Path(mods).exists())
        overridden = env_overridden(os.environ)
        self.override_label.setText(
            'Увага: змінні оточення перевизначають збережені значення: ' + ', '.join(overridden)
            if overridden else '')

    def _browse(self, key: str) -> None:
        current = self.fields[key].text().strip()
        start = current if current and Path(current).exists() else str(self.root)
        if key in _DIR_KEYS:
            chosen = QFileDialog.getExistingDirectory(self, LABELS[key], start)
        else:
            chosen, _filter = QFileDialog.getOpenFileName(self, LABELS[key], start)
        if chosen:
            self.fields[key].setText(chosen)

    def _create_mods_dir(self) -> None:
        path = Path(self.fields['MODS_DIR'].text().strip())
        try:
            path.mkdir(exist_ok=True)  # без parents: тека гри має вже існувати
        except OSError as e:
            QMessageBox.warning(self, TITLE, f'Не вдалося створити теку {path}: {e}')
        self._revalidate()

    def save(self) -> bool:
        values = self.current_values()
        updates = settings_updates(values, self._initial, self._file_vals, self._defaults,
                                   os.environ)
        try:
            if updates:
                settings.write(self.root, updates)
            self._load()
        except ValueError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return False
        except OSError as e:
            QMessageBox.critical(self, TITLE, f'Не вдалося записати config.local.env: {e}')
            return False
        self._initial = values  # збережене/незмінене не пишемо повторно
        self._revalidate()
        self.saved.emit()
        return True
