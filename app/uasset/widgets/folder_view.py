"""PyQt6 Bundle folder comparison view for the rebuilt pipeline."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
import os

from PyQt6.QtWidgets import (
    QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.uasset.rebuilt import scan_bundles


class BundleCompareView(QWidget):
    close_ready = pyqtSignal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("pageType", "uassetFolder")
        self.resize(1000, 650)
        self._left = ""
        self._right = ""
        self._table = QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels(("相对路径", "文件组成"))
        self._left_edit = QLineEdit()
        self._left_edit.setPlaceholderText("左侧文件夹路径…")
        self._right_edit = QLineEdit()
        self._right_edit.setPlaceholderText("右侧文件夹路径…")
        left_button = QPushButton("浏览…")
        right_button = QPushButton("浏览…")
        scan_button = QPushButton("扫描")
        left_button.clicked.connect(self._choose_left)
        right_button.clicked.connect(self._choose_right)
        scan_button.clicked.connect(self._scan_from_inputs)
        paths = QGridLayout()
        paths.addWidget(QLabel("左侧文件夹:"), 0, 0)
        paths.addWidget(self._left_edit, 0, 1)
        paths.addWidget(left_button, 0, 2)
        paths.addWidget(QLabel("右侧文件夹:"), 1, 0)
        paths.addWidget(self._right_edit, 1, 1)
        paths.addWidget(right_button, 1, 2)
        buttons = QHBoxLayout()
        buttons.addWidget(scan_button)
        buttons.addStretch()
        self._label = QLabel("请选择左右目录")
        layout = QVBoxLayout(self)
        layout.addLayout(paths)
        layout.addLayout(buttons)
        layout.addWidget(self._label)
        layout.addWidget(self._table)

    def begin_close(self) -> bool:
        self.close_ready.emit()
        return True

    def set_directories(self, left_root: str, right_root: str) -> None:
        self._left = left_root
        self._right = right_root
        self._left_edit.setText(left_root)
        self._right_edit.setText(right_root)
        self._update_label()
        self._scan()

    def _choose_left(self):
        path = QFileDialog.getExistingDirectory(self, "选择左侧文件夹")
        if path:
            self._left_edit.setText(path)
            self._left = path
            self._update_label()

    def _choose_right(self):
        path = QFileDialog.getExistingDirectory(self, "选择右侧文件夹")
        if path:
            self._right_edit.setText(path)
            self._right = path
            self._update_label()

    def _scan_from_inputs(self):
        self._left = self._left_edit.text().strip()
        self._right = self._right_edit.text().strip()
        self._update_label()
        self._scan()

    def _update_label(self):
        self._label.setText(f"左侧：{self._left or '-'}\n右侧：{self._right or '-'}")

    def _scan(self):
        if not os.path.isdir(self._left) or not os.path.isdir(self._right):
            self._label.setText("请输入有效的左右文件夹路径")
            return
        report = scan_bundles(self._left, self._right)
        self._table.setRowCount(len(report.bundles))
        for row, bundle in enumerate(report.bundles):
            self._table.setItem(row, 0, QTableWidgetItem(bundle.relative_path))
            self._table.setItem(row, 1, QTableWidgetItem(", ".join(part.kind.value for part in bundle.files)))


__all__ = ["BundleCompareView"]
