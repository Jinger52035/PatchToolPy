"""UAsset workspace with lazy, closable feature tabs."""

from __future__ import annotations

import os

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPixmap, QPainter, QBrush
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtGui import QPolygon, QPainterPath, QPen
from PyQt6.QtWidgets import QTabWidget, QTabBar, QVBoxLayout, QWidget

from app.uasset.widgets.new_viewer import RebuiltAssetViewer

# ── Tab colours per page type ─────────────────────────────────────────
_TAB_COLORS = {
    "资产查看":     "#4A90D9",
    "对比文件夹":   "#E07B54",
    "对比资产":     "#9B7BD6",
    "差异统计分析": "#5BADB0",
}

_WORKSPACE_TAB_QSS = """
QTabWidget::pane {
    border-top: 2px solid #B0B0B0;
    background: palette(base);
}
QTabBar {
    border-bottom: 2px solid #B0B0B0;
}
QTabBar::tab {
    min-width: 90px;
    min-height: 30px;
    padding: 4px 14px;
    margin-right: 2px;
    border: 1px solid transparent;
    border-bottom: none;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    font-size: 9pt;
    font-weight: 400;
    color: #555555;
    background: #D4D4D4;
}
QTabBar::tab:selected {
    background: #FFFFFF;
    color: #1A1A1A;
    font-weight: 600;
    border: 1px solid #B0B0B0;
    border-bottom: 2px solid #FFFFFF;
    margin-bottom: -2px;
}
QTabBar::tab:hover:!selected {
    background: #C4C4C4;
    color: #222222;
}
"""


def _make_tab_icon(color: str, size: int = 16) -> QIcon:
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(QColor(color)))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(px)


def _make_workspace_icon(kind: str, color: str, size: int = 16) -> QIcon:
    c = QColor(color)
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(c))
    s = size

    if kind == 'asset':
        cx = s // 2
        top_y, mid_y, bot_y = 1, s * 2 // 5, s - 2
        top = QPolygon([QPoint(cx, top_y), QPoint(s - 2, mid_y),
                        QPoint(cx, mid_y + (mid_y - top_y)), QPoint(2, mid_y)])
        p.drawPolygon(top)
        p.setBrush(QBrush(c.darker(130)))
        left = QPolygon([QPoint(2, mid_y), QPoint(cx, mid_y + (mid_y - top_y)),
                         QPoint(cx, bot_y), QPoint(2, mid_y + (bot_y - mid_y))])
        p.drawPolygon(left)
        p.setBrush(QBrush(c.darker(110)))
        right = QPolygon([QPoint(cx, mid_y + (mid_y - top_y)), QPoint(s - 2, mid_y),
                          QPoint(s - 2, mid_y + (bot_y - mid_y)), QPoint(cx, bot_y)])
        p.drawPolygon(right)

    elif kind == 'compare_folder':
        def _folder(x, y, w, h):
            tab_w = w // 3
            tab_h = max(2, h // 5)
            fp = QPainterPath()
            fp.moveTo(x, y + tab_h)
            fp.lineTo(x, y + h)
            fp.lineTo(x + w, y + h)
            fp.lineTo(x + w, y + tab_h)
            fp.lineTo(x + tab_w + 2, y + tab_h)
            fp.lineTo(x + tab_w, y)
            fp.lineTo(x, y)
            fp.closeSubpath()
            return fp
        p.setBrush(QBrush(c.lighter(140)))
        p.drawPath(_folder(s // 4, 1, s * 3 // 4 - 1, s * 5 // 8))
        p.setBrush(QBrush(c))
        p.drawPath(_folder(1, s * 3 // 8, s * 3 // 4 - 1, s * 5 // 8))

    elif kind == 'compare_asset':
        dw = s * 3 // 10
        fold = dw // 3
        def _doc(x):
            fp = QPainterPath()
            fp.moveTo(x, 2)
            fp.lineTo(x + dw - fold, 2)
            fp.lineTo(x + dw, 2 + fold)
            fp.lineTo(x + dw, s - 2)
            fp.lineTo(x, s - 2)
            fp.closeSubpath()
            return fp
        p.drawPath(_doc(1))
        p.drawPath(_doc(s - 1 - dw))
        gap = dw + 2
        ay = s // 2
        aw = max(2, s // 8)
        pen2 = QPen(c, max(1, s // 8))
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        p.setBrush(Qt.GlobalColor.transparent)
        p.drawLine(gap, ay, s - gap, ay)
        p.drawLine(gap, ay, gap + aw, ay - aw)
        p.drawLine(gap, ay, gap + aw, ay + aw)
        p.drawLine(s - gap, ay, s - gap - aw, ay - aw)
        p.drawLine(s - gap, ay, s - gap - aw, ay + aw)

    elif kind == 'stats':
        bars = [(1, s * 4 // 6), (s // 3 + 1, s * 2 // 6), (s * 2 // 3 + 1, s - 3)]
        bw = max(2, s // 4 - 1)
        for bx, bh in bars:
            p.drawRoundedRect(bx, s - 1 - bh, bw, bh, 1, 1)
    else:
        p.drawEllipse(1, 1, s - 2, s - 2)

    p.end()
    return QIcon(px)


_TAB_ICONS = {
    "资产查看":     ('asset',          _TAB_COLORS["资产查看"]),
    "对比文件夹":   ('compare_folder', _TAB_COLORS["对比文件夹"]),
    "对比资产":     ('compare_asset',  _TAB_COLORS["对比资产"]),
    "差异统计分析": ('stats',          _TAB_COLORS["差异统计分析"]),
}


class UAssetWidget(QWidget):
    status_message = pyqtSignal(str)
    close_ready = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tabs = QTabWidget(self)
        self._tabs.setDocumentMode(True)
        self._tabs.setMovable(False)
        self._tabs.setTabsClosable(True)
        self._tabs.tabBar().setTabsClosable(True)
        self._tabs.setTabBarAutoHide(False)
        self._tabs.setStyleSheet(_WORKSPACE_TAB_QSS)
        self._tabs.tabCloseRequested.connect(self._on_tab_close_requested)

        self._viewer = RebuiltAssetViewer(self)
        self._viewer.status_message.connect(self.status_message)
        self._viewer.compare_requested.connect(self._open_compare_paths)
        self._viewer.open_compare_requested.connect(self._open_compare_from_viewer)
        self._viewer.folder_compare_requested.connect(self.open_folder_compare)

        asset_icon_kind, asset_icon_color = _TAB_ICONS["资产查看"]
        asset_icon = _make_workspace_icon(asset_icon_kind, asset_icon_color)
        self._tabs.addTab(self._viewer, asset_icon, "资产查看")
        self._tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)

        self._tool_pages: set[QWidget] = set()
        self._closing_pages: set[QWidget] = set()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._tabs)

    @property
    def viewer(self):
        return self._viewer

    def open_asset(self, path: str) -> None:
        self._tabs.setCurrentIndex(0)
        self._viewer.open_asset(path)

    # ── Page management (mirrors AssetGUI MainWindow._add_tool_page) ──

    def _add_tool_page(self, page: QWidget, title: str) -> None:
        self._tool_pages.add(page)
        page.close_ready.connect(lambda p=page: self._finalize_tool_page_close(p))
        kind_color = _TAB_ICONS.get(title)
        if kind_color:
            kind, color = kind_color
            icon = _make_workspace_icon(kind, color)
        else:
            icon = _make_tab_icon("#888888")
        display_title = "统计分析" if title == "差异统计分析" else title
        index = self._tabs.addTab(page, icon, display_title)
        self._tabs.setCurrentIndex(index)

    def _on_tab_close_requested(self, index: int) -> None:
        page = self._tabs.widget(index)
        if page is None or page is self._viewer:
            return
        self._request_tool_page_close(page)

    def _request_tool_page_close(self, page: QWidget) -> None:
        if page in self._closing_pages:
            return
        self._closing_pages.add(page)
        begin_close = getattr(page, 'begin_close', None)
        if begin_close is None or begin_close():
            self._finalize_tool_page_close(page)
        else:
            index = self._tabs.indexOf(page)
            if index >= 0:
                self._tabs.setTabText(index, "正在关闭…")

    def _finalize_tool_page_close(self, page: QWidget) -> None:
        if page not in self._tool_pages:
            return
        index = self._tabs.indexOf(page)
        if index >= 0:
            self._tabs.removeTab(index)
        self._closing_pages.discard(page)
        self._tool_pages.discard(page)
        page.deleteLater()
        if not self._tool_pages and not self._viewer._workers:
            self.close_ready.emit()

    # ── Open compare / folder compare / stats ─────────────────────────

    def open_compare(self, left_path: str, right_path: str) -> None:
        self._open_compare_paths(left_path, right_path)

    def _open_compare_paths(self, path_a: str, path_b: str) -> None:
        page = self._open_compare_page()
        page.load_paths(path_a, path_b)

    def _open_compare_from_viewer(self, left_path: str) -> None:
        """Open a fresh ComparePage, pre-filling the left side if a path is given."""
        from app.uasset.compare_dialog import ComparePage
        page = ComparePage(
            self._tabs,
            initial_path=left_path if left_path else None,
        )
        self._add_tool_page(page, "对比资产")

    def _open_compare_paths_at(self, path_a: str, path_b: str, section: str) -> None:
        page = self._open_compare_page()
        page.load_paths(path_a, path_b, navigate_to=section)

    def _open_compare_page(self, initial_parser=None, initial_path=None):
        from app.uasset.compare_dialog import ComparePage
        page = ComparePage(
            self._tabs,
            initial_parser=initial_parser,
            initial_path=initial_path,
        )
        self._add_tool_page(page, "对比资产")
        return page

    def open_folder_compare(self, left_root: str = "", right_root: str = "") -> None:
        from app.uasset.folder_compare_dialog import FolderComparePage
        page = FolderComparePage(self._tabs)
        page.compare_requested.connect(self._open_compare_paths)
        page.open_requested.connect(self._open_asset_path)
        page.stats_requested.connect(self._open_stats_page)
        self._add_tool_page(page, "对比文件夹")

    def _open_asset_path(self, path: str) -> None:
        self._tabs.setCurrentIndex(0)
        self._viewer.open_asset(path)

    def _open_stats_page(self, entries: list) -> None:
        from app.uasset.diff_stats_dialog import DiffStatsPage
        page = DiffStatsPage(entries, self._tabs)
        page.compare_requested.connect(self._open_compare_paths)
        page.compare_requested_at.connect(self._open_compare_paths_at)
        self._add_tool_page(page, "差异统计分析")

    def begin_close(self) -> bool:
        """Called by MainWindow on close. Return True when safe to close."""
        # Request close on all tool pages
        for page in tuple(self._tool_pages):
            self._request_tool_page_close(page)
        # Cancel viewer workers
        for worker in tuple(self._viewer._workers):
            worker.cancel()
        if self._tool_pages or self._viewer._workers:
            return False
        self.close_ready.emit()
        return True


__all__ = ["UAssetWidget"]


