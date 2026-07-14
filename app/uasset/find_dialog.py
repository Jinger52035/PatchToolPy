"""
app/uasset/find_dialog.py

Simple find dialog that searches the currently active QTableWidget.
Ported from PySide6 to PyQt6.
"""

import re
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QCheckBox, QTableWidget, QMessageBox,
)
from PyQt6.QtCore import Qt

from app.theme import theme


class FindDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("查找")
        self.setMinimumWidth(380)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint
        )

        self._last_row = -1
        self._last_col = -1

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("搜索文本…")
        self._search_edit.returnPressed.connect(self._find_next)

        self._regex_cb = QCheckBox("正则表达式")
        self._case_cb  = QCheckBox("区分大小写")

        self._find_next_btn = QPushButton("查找下一个")
        self._find_next_btn.setProperty("uiRole", "primary")
        self._find_prev_btn = QPushButton("查找上一个")
        self._close_btn     = QPushButton("关闭")

        self._find_next_btn.clicked.connect(self._find_next)
        self._find_prev_btn.clicked.connect(self._find_prev)
        self._close_btn.clicked.connect(self.hide)

        layout = QVBoxLayout(self)

        row0 = QHBoxLayout()
        row0.addWidget(QLabel("查找:"))
        row0.addWidget(self._search_edit, 1)
        layout.addLayout(row0)

        row1 = QHBoxLayout()
        row1.addWidget(self._regex_cb)
        row1.addWidget(self._case_cb)
        row1.addStretch()
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addStretch()
        row2.addWidget(self._find_prev_btn)
        row2.addWidget(self._find_next_btn)
        row2.addWidget(self._close_btn)
        layout.addLayout(row2)

        theme.theme_changed.connect(self._retheme)

    def _retheme(self, _name: str = ""):
        self.update()

    def reset_search(self):
        self._last_row = -1
        self._last_col = -1

    def _get_table(self) -> QTableWidget | None:
        parent = self.parent()
        if parent is None:
            return None
        if hasattr(parent, "active_table"):
            return parent.active_table()
        return None

    def _build_pattern(self, text: str) -> re.Pattern | None:
        flags = 0 if self._case_cb.isChecked() else re.IGNORECASE
        if self._regex_cb.isChecked():
            try:
                return re.compile(text, flags)
            except re.error as exc:
                QMessageBox.warning(self, "正则表达式错误", str(exc))
                return None
        else:
            return re.compile(re.escape(text), flags)

    def _find(self, forward: bool):
        table = self._get_table()
        if table is None:
            return

        text = self._search_edit.text()
        if not text:
            return

        pattern = self._build_pattern(text)
        if pattern is None:
            return

        rows = table.rowCount()
        cols = table.columnCount()
        if rows == 0 or cols == 0:
            return

        start_row = self._last_row
        start_col = self._last_col

        if forward:
            start_col += 1
            if start_col >= cols:
                start_col = 0
                start_row += 1
            if start_row >= rows:
                start_row = 0
        else:
            start_col -= 1
            if start_col < 0:
                start_col = cols - 1
                start_row -= 1
            if start_row < 0:
                start_row = rows - 1

        total = rows * cols
        for step in range(total):
            if forward:
                flat = (start_row * cols + start_col + step) % total
            else:
                flat = (start_row * cols + start_col - step) % total

            r, c = divmod(flat, cols)
            item = table.item(r, c)
            if item is None:
                continue
            if pattern.search(item.text()):
                table.setCurrentCell(r, c)
                table.scrollToItem(item)
                self._last_row = r
                self._last_col = c
                return

        QMessageBox.information(self, "查找", f'"{text}" 未找到。')
        self._last_row = -1
        self._last_col = -1

    def _find_next(self):
        self._find(forward=True)

    def _find_prev(self):
        self._find(forward=False)
