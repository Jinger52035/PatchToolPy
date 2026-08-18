"""
app/uasset/app_log.py

Lightweight in-process logger + floating log window.

Usage anywhere in the codebase:
    from app.uasset.app_log import log
    log("parser", "loaded file.uasset")
"""

from __future__ import annotations

import time
from collections import deque
from typing import Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit,
    QPushButton, QLineEdit, QLabel, QCheckBox,
)
from PyQt6.QtGui import QTextCursor, QFont
from PyQt6.QtCore import Qt, pyqtSignal, QObject

from app.theme import theme


# ── Global ring buffer ────────────────────────────────────────────────
_MAX_ENTRIES = 2000
_entries: deque[tuple[float, str, str]] = deque(maxlen=_MAX_ENTRIES)
_window: Optional["LogWindow"] = None


class _LogSignalBridge(QObject):
    """Thread-safe bridge: emit signal from any thread to append on main thread."""
    entry_ready = pyqtSignal(float, str, str)


_bridge = _LogSignalBridge()


def log(tag: str, msg: str) -> None:
    """Append a log entry. Safe to call from any thread."""
    entry = (time.time(), tag, msg)
    _entries.append(entry)
    if _window is not None and not _window.isHidden():
        _bridge.entry_ready.emit(entry[0], entry[1], entry[2])


def get_window(parent=None) -> "LogWindow":
    global _window
    if _window is None:
        _window = LogWindow(parent)
        _bridge.entry_ready.connect(_window._append_entry,
                                     Qt.ConnectionType.QueuedConnection)
    return _window


class LogWindow(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("日志")
        self.resize(900, 520)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowCloseButtonHint |
            Qt.WindowType.WindowMinMaxButtonsHint
        )
        self._build_ui()
        self._reload()
        theme.theme_changed.connect(self._retheme)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("标签过滤:"))
        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("留空显示全部，多个用空格分隔…")
        self._filter_edit.textChanged.connect(self._reload)
        bar.addWidget(self._filter_edit, 1)

        self._auto_scroll = QCheckBox("自动滚动")
        self._auto_scroll.setChecked(True)
        bar.addWidget(self._auto_scroll)

        btn_clear = QPushButton("清空")
        btn_clear.setFixedWidth(60)
        btn_clear.clicked.connect(self._on_clear)
        bar.addWidget(btn_clear)

        btn_copy = QPushButton("复制全部")
        btn_copy.setFixedWidth(72)
        btn_copy.clicked.connect(self._on_copy)
        bar.addWidget(btn_copy)

        btn_summary = QPushButton("perf 摘要")
        btn_summary.setFixedWidth(80)
        btn_summary.setToolTip("打印所有埋点函数的累计/平均/最大耗时到日志")
        btn_summary.clicked.connect(self._on_perf_summary)
        bar.addWidget(btn_summary)

        btn_reset = QPushButton("重置统计")
        btn_reset.setFixedWidth(72)
        btn_reset.setToolTip("清零所有 profiler 累计数据")
        btn_reset.clicked.connect(self._on_perf_reset)
        bar.addWidget(btn_reset)

        root.addLayout(bar)

        self._text = QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setFont(QFont("Cascadia Code, JetBrains Mono, Consolas", 9))
        self._text.setMaximumBlockCount(3000)
        root.addWidget(self._text, 1)

        self._status = QLabel("")
        self._status.setProperty("uiRole", "muted")
        root.addWidget(self._status)

    def _retheme(self, _name: str = ""):
        self._text.viewport().update()
        self.update()

    def _tags(self) -> list[str]:
        return [t.strip().lower() for t in self._filter_edit.text().split() if t.strip()]

    def _fmt(self, ts: float, tag: str, msg: str) -> str:
        t = time.strftime("%H:%M:%S", time.localtime(ts))
        ms = int((ts % 1) * 1000)
        return f"[{t}.{ms:03d}] [{tag}] {msg}"

    def _matches(self, tag: str) -> bool:
        tags = self._tags()
        if not tags:
            return True
        tl = tag.lower()
        return any(f in tl for f in tags)

    def _reload(self):
        self._text.clear()
        lines = [self._fmt(ts, tag, msg)
                 for ts, tag, msg in _entries
                 if self._matches(tag)]
        self._text.setPlainText("\n".join(lines))
        self._status.setText(f"共 {len(lines)} 条")
        if self._auto_scroll.isChecked():
            self._text.moveCursor(QTextCursor.MoveOperation.End)

    def _append_entry(self, ts: float, tag: str, msg: str):
        """Called on main thread via QueuedConnection signal."""
        if not self._matches(tag):
            return
        self._text.appendPlainText(self._fmt(ts, tag, msg))
        cnt = self._text.document().blockCount()
        self._status.setText(f"共 {cnt} 条")
        if self._auto_scroll.isChecked():
            self._text.moveCursor(QTextCursor.MoveOperation.End)

    def _on_clear(self):
        _entries.clear()
        self._text.clear()
        self._status.setText("共 0 条")

    def _on_copy(self):
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(self._text.toPlainText())

    def _on_perf_summary(self):
        from app.uasset.profiler import print_summary
        print_summary()

    def _on_perf_reset(self):
        from app.uasset.profiler import reset_stats
        reset_stats()
        log("perf", "[reset] 统计数据已清零")

    def showEvent(self, event):
        super().showEvent(event)
        self._reload()
