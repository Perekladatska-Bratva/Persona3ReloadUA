"""Прев'ю текстури: PNG / DDS / «оригінал гри», вписати / 100%, деталі рядка.

Декодування (Pillow → RGBA8) виконується у фоновому потоці; `QImage` створюється в GUI-потоці.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QScrollArea, QSizePolicy, QSplitter, QToolButton, QVBoxLayout,
                               QWidget)

from . import texture_logic as tl
from .runner import run_in_background

FIT_TEXT = 'Вписати'
FULL_TEXT = '100%'


class Preview(QWidget):
    """`imageReady()` — після кожного завершеного декодування (успіх чи помилка)."""

    imageReady = Signal()

    def __init__(self, root, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.root = Path(root)
        self._row = None
        self._files: Dict[str, Optional[Path]] = {}
        self._kind = 'PNG'
        self._token = 0
        self._key = None      # (rel, kind, файл, mtime, розмір) показаного/декодованого зображення
        self.decode_count = 0
        self.pending = False
        self.image: Optional[QImage] = None
        self.message = ''

        self.kind_buttons: Dict[str, QToolButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        top = QHBoxLayout()
        for kind in tl.PREVIEW_KINDS:
            b = QToolButton()
            b.setText(kind)
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, k=kind: self.set_kind(k))
            self._group.addButton(b)
            self.kind_buttons[kind] = b
            top.addWidget(b)
        top.addStretch(1)
        self.fit_button = QToolButton()
        self.fit_button.setCheckable(True)
        self.fit_button.setChecked(True)
        self.fit_button.setText(FIT_TEXT)
        self.fit_button.setToolTip('Вписати у вікно / показати 100%')
        self.fit_button.toggled.connect(self.set_fit)
        top.addWidget(self.fit_button)

        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image_label)
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(180)
        self.scroll.setFrameShape(QFrame.Shape.StyledPanel)

        self.title = QLabel('Виберіть текстуру в таблиці.')
        self.title.setWordWrap(True)
        self.details = QFormLayout()
        self.details.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        info = QWidget()
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(0, 4, 0, 0)
        info_layout.addWidget(self.title)
        info_layout.addLayout(self.details)
        info_layout.addStretch(1)
        self.info_scroll = QScrollArea()
        self.info_scroll.setWidget(info)
        self.info_scroll.setWidgetResizable(True)
        self.info_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.info_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.scroll)
        split.addWidget(self.info_scroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(split, 1)
        self._update_buttons()

    # --- публічне -------------------------------------------------------------------------
    @property
    def kind(self) -> str:
        return self._kind

    def set_row(self, row, selected: int = 1) -> None:
        same = self._row is not None and row is not None and self._row.rel == row.rel
        self._row = row
        if row is None:
            self._files = {}
            self.title.setText('Виберіть текстуру в таблиці.' if not selected
                               else f'Вибрано текстур: {selected}')
            self.title.setVisible(True)
            self._fill_details([])
            self._update_buttons()
            self._key = None
            self._token += 1
            self._show(None, '')
            return
        self._files = tl.preview_files(self.root, row)
        self.title.setText(f'Вибрано текстур: {selected}' if selected > 1 else '')
        self.title.setVisible(selected > 1)
        self._fill_details(tl.details(row, self.root))
        if not same or self._files.get(self._kind) is None and self._kind != 'оригінал гри':
            self._kind = tl.default_preview_kind(row)
        self._update_buttons()
        self._decode()

    def set_kind(self, kind: str) -> None:
        if kind not in tl.PREVIEW_KINDS:
            return
        self._kind = kind
        self._update_buttons()
        self._decode()

    def set_fit(self, fit: bool) -> None:
        if self.fit_button.isChecked() != fit:
            self.fit_button.setChecked(fit)  # знову викличе set_fit через toggled
            return
        self.fit_button.setText(FIT_TEXT if fit else FULL_TEXT)
        self.scroll.setWidgetResizable(fit)
        self._render()

    # --- внутрішнє ------------------------------------------------------------------------
    def _update_buttons(self) -> None:
        for kind, b in self.kind_buttons.items():
            available = self._row is not None and (
                kind == 'оригінал гри' or self._files.get(kind) is not None)
            b.setEnabled(available)
            b.setChecked(self._row is not None and kind == self._kind)

    def _fill_details(self, items) -> None:
        while self.details.rowCount():
            self.details.removeRow(0)
        for label, value in items:
            v = QLabel(value)
            v.setWordWrap(True)
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if label == 'Статус' and self._row is not None and self._row.previous:
                f = v.font()
                f.setBold(True)
                v.setFont(f)
            self.details.addRow(label + ':', v)

    @staticmethod
    def _signature(path: Optional[Path]):
        if path is None:
            return None
        try:
            st = Path(path).stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _decode(self) -> None:
        path = self._files.get(self._kind)
        key = (self._row.rel if self._row is not None else None, self._kind,
               str(path) if path is not None else None, self._signature(path))
        if key == self._key:
            return  # те саме зображення вже показане або декодується
        self._key = key
        self._token += 1
        token = self._token
        if path is None:
            self._show(None, f'{self._kind}: файлу немає.')
            return
        self.decode_count += 1
        self.pending = True
        self.image_label.setText('Завантаження…')
        self.image_label.setPixmap(QPixmap())

        def done(value, error) -> None:
            if token != self._token:
                return  # застарілий результат (вибір змінився)
            self.pending = False
            if error is not None:
                if isinstance(error, FileNotFoundError):
                    msg = ('Оригіналу гри для цієї текстури немає.' if self._kind == 'оригінал гри'
                           else f'{self._kind}: файлу немає.')
                else:
                    msg = f'Не вдалося декодувати {Path(path).name}: {error}'
                self._show(None, msg)
            else:
                data, w, h = value
                img = QImage(data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
                self._show(img, '')
            self.imageReady.emit()

        run_in_background(lambda: tl.decode_image(path), done)

    def _show(self, image: Optional[QImage], message: str) -> None:
        self.pending = False
        self.image = image
        self.message = message
        if image is None:
            self.image_label.setPixmap(QPixmap())
            self.image_label.setText(message)
            if not self.scroll.widgetResizable():
                self.image_label.adjustSize()
        self._render()

    def _render(self) -> None:
        if self.image is None:
            return
        pix = QPixmap.fromImage(self.image)
        if self.fit_button.isChecked():
            area = self.scroll.viewport().size()
            if pix.width() > area.width() or pix.height() > area.height():
                pix = pix.scaled(area, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        self.image_label.setText('')
        self.image_label.setPixmap(pix)
        if not self.scroll.widgetResizable():
            self.image_label.resize(pix.size())
        tip = f'{self.image.width()}×{self.image.height()}'
        self.image_label.setToolTip(tip)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.fit_button.isChecked():
            self._render()
