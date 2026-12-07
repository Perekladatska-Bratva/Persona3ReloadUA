"""Табличка текстур: `TextureModel` (рядки каталогу) і `TextureFilter` (`catalog.apply`)."""
from __future__ import annotations

from typing import List, Optional, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QFont

from core import catalog

from . import texture_logic as tl

STATUS_COLUMN = 4
REL_ROLE = Qt.ItemDataRole.UserRole + 1
SORT_ROLE = Qt.ItemDataRole.UserRole + 2


class TextureModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: List[catalog.TextureRow] = []
        self._index: dict = {}

    # --- дані -----------------------------------------------------------------------------
    def set_rows(self, rows: Sequence[catalog.TextureRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self._index = {r.rel: i for i, r in enumerate(self._rows)}
        self.endResetModel()

    def rows(self) -> List[catalog.TextureRow]:
        return list(self._rows)

    def row_at(self, i: int) -> Optional[catalog.TextureRow]:
        return self._rows[i] if 0 <= i < len(self._rows) else None

    def row_of(self, rel: str) -> int:
        return self._index.get(rel, -1)

    # --- QAbstractTableModel --------------------------------------------------------------
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(tl.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tl.COLUMNS[section] if 0 <= section < len(tl.COLUMNS) else None
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return tl.cell_text(r, col)
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == STATUS_COLUMN and r.previous:
                return tl.reset_reason(r)
            if col == 0:
                return r.rel
            if col == 5 and r.note:
                return r.note
            return None
        if role == Qt.ItemDataRole.FontRole and col == STATUS_COLUMN and r.previous:
            font = QFont()
            font.setBold(True)
            return font
        if role == REL_ROLE:
            return r.rel
        if role == SORT_ROLE:
            return tl.sort_key(r, col)
        return None


class TextureFilter(QSortFilterProxyModel):
    """Фільтр — `catalog.apply` над усіма рядками (множина дозволених rel перераховується
    при зміні умов або даних); сортування — `texture_logic.sort_key`."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._spec = catalog.FilterSpec()
        self._allowed: set = set()

    def setSourceModel(self, model) -> None:  # noqa: N802
        old = self.sourceModel()
        if old is not None:
            try:
                old.modelReset.disconnect(self._recompute)
            except (RuntimeError, TypeError):
                pass
        model.modelReset.connect(self._recompute)
        super().setSourceModel(model)
        self._recompute()

    def spec(self) -> catalog.FilterSpec:
        return self._spec

    def set_spec(self, spec: catalog.FilterSpec) -> None:
        self._spec = spec
        self._recompute()

    def _recompute(self) -> None:
        model = self.sourceModel()
        rows = model.rows() if model is not None else []
        self._allowed = {r.rel for r in catalog.apply(rows, self._spec)}
        self.invalidate()

    def filterAcceptsRow(self, source_row, source_parent) -> bool:  # noqa: N802
        r = self.sourceModel().row_at(source_row)
        return r is not None and r.rel in self._allowed

    def lessThan(self, left, right) -> bool:  # noqa: N802
        model = self.sourceModel()
        a, b = model.row_at(left.row()), model.row_at(right.row())
        if a is None or b is None:
            return False
        return tl.sort_key(a, left.column()) < tl.sort_key(b, left.column())
