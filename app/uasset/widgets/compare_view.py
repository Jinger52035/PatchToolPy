"""PyQt6 compare view for the rebuilt AssetDiffReport."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from app.uasset.rebuilt import compare_paths


class AssetCompareView(QWidget):
    close_ready = pyqtSignal()
    def __init__(self, left_path: str, right_path: str, parent=None):
        super().__init__(parent)
        self.setProperty("pageType", "uassetCompare")
        self.resize(1100, 700)
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(("状态", "Section", "Field", "路径", "左侧", "右侧"))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"左侧：{left_path}\n右侧：{right_path}"))
        layout.addWidget(self._table)
        self._load(left_path, right_path)

    def begin_close(self) -> bool:
        self.close_ready.emit()
        return True

    def _load(self, left_path: str, right_path: str) -> None:
        try:
            report = compare_paths(left_path, right_path)
        except Exception as exc:
            self._table.setRowCount(1)
            self._table.setItem(0, 0, QTableWidgetItem(f"错误：{exc}"))
            return
        differences = report.differences
        self._table.setRowCount(len(differences))
        for row, entry in enumerate(differences):
            values = (
                entry.kind.value, entry.section, entry.field, entry.path,
                str(entry.left), str(entry.right),
            )
            for column, value in enumerate(values):
                self._table.setItem(row, column, QTableWidgetItem(value))


__all__ = ["AssetCompareView"]
