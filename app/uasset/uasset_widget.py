"""
app/uasset/uasset_widget.py

UAsset inspector widget, adapted from AssetGUI's MainWindow (PySide6) to
a PyQt6 QWidget suitable for embedding as a tab in PatchToolPy.

Layout:
  ┌─ToolBar──────────────────────────────────────────────────────────┐
  ├─Splitter─────────────────────────────────────────────────────────┤
  │  QTreeWidget  │  QStackedWidget                                  │
  │               │   [0] QTableWidget  (metadata / properties)      │
  │               │   [1] QTableView    (virtual hex display)        │
  └──────────────────────────────────────────────────────────────────┘
"""

from __future__ import annotations

import json
import os
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTreeWidget,
    QTreeWidgetItem, QTableWidget, QTableView, QFileDialog, QMessageBox,
    QToolBar, QToolButton, QLabel, QStackedWidget, QPushButton, QStyle,
)
from PyQt6.QtGui import QAction, QKeySequence, QDragEnterEvent, QDropEvent, QFont
from PyQt6.QtCore import Qt, QSize, pyqtSignal

from app.uasset.uasset_parser import UAssetParser
from app.uasset.table_handler import (
    TableHandlerMode, fill_table,
    fill_raw_binary_virtual, fill_raw_binary_all_virtual,
    _ensure_hex_view_delegate,
)
from app.uasset.find_dialog import FindDialog
from app.theme import theme

SUPPORTED_EXTENSIONS = "虚幻资产 (*.uasset *.umap);;所有文件 (*)"

# Tree node roles
_ROLE_MODE   = Qt.ItemDataRole.UserRole
_ROLE_EXPIDX = Qt.ItemDataRole.UserRole + 1


class UAssetWidget(QWidget):
    """Drop-in tab widget for UAsset inspection."""

    status_message = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parser: Optional[UAssetParser] = None
        self._current_path: Optional[str] = None
        self._dirty: bool = False
        self._exp_nodes: dict = {}
        self._hex_model = None

        self._find_dialog = FindDialog(self)

        self._build_ui()
        self._build_toolbar()
        self._update_content_state()
        theme.theme_changed.connect(self._retheme)

        self.setAcceptDrops(True)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(0)

        # Toolbar
        self._toolbar = QToolBar("UAsset 工具栏")
        self._toolbar.setIconSize(QSize(20, 20))
        self._toolbar.setMovable(False)
        layout.addWidget(self._toolbar)

        # Splitter
        self._splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: navigation tree
        self._tree = QTreeWidget()
        self._tree.setHeaderLabel("资产内容")
        self._tree.setMinimumWidth(200)
        self._tree.setMaximumWidth(380)
        self._tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self._splitter.addWidget(self._tree)

        # Right: stacked (table + hex)
        self._right_stack = QStackedWidget()

        self._table = QTableWidget()
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.cellDoubleClicked.connect(self._on_table_double_clicked)

        self._hex_view = QTableView()
        _ensure_hex_view_delegate(self._hex_view)

        self._right_stack.addWidget(self._table)    # index 0
        self._right_stack.addWidget(self._hex_view) # index 1

        self._splitter.addWidget(self._right_stack)
        self._splitter.setSizes([240, 1040])

        self._empty_page = QWidget()
        empty_layout = QVBoxLayout(self._empty_page)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.addStretch(1)

        empty_content = QWidget()
        empty_content.setProperty("uiRole", "panel")
        empty_content.setMaximumWidth(620)
        content_layout = QVBoxLayout(empty_content)
        content_layout.setContentsMargins(32, 28, 32, 28)
        content_layout.setSpacing(12)

        title = QLabel("打开或对比虚幻资产")
        title.setProperty("uiRole", "title")
        title_font = QFont(title.font())
        base_size = title_font.pointSizeF()
        title_font.setPointSizeF((base_size if base_size > 0 else 10.0) + 6.0)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content_layout.addWidget(title)

        hint = QLabel(
            "打开 .uasset / .umap 文件开始查看，也可以直接对比资产或文件夹。\n"
            "支持将资产文件拖放到此区域。"
        )
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        hint.setProperty("uiRole", "muted")
        content_layout.addWidget(hint)
        content_layout.addSpacing(12)

        self._empty_open_button = QToolButton()
        self._empty_compare_button = QToolButton()
        self._empty_compare_folders_button = QToolButton()
        for button in (
            self._empty_open_button,
            self._empty_compare_button,
            self._empty_compare_folders_button,
        ):
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            button.setMinimumSize(160, 44)
            button.setIconSize(QSize(22, 22))

        button_row = QHBoxLayout()
        button_row.setSpacing(10)
        button_row.addStretch(1)
        button_row.addWidget(self._empty_open_button)
        button_row.addWidget(self._empty_compare_button)
        button_row.addWidget(self._empty_compare_folders_button)
        button_row.addStretch(1)
        content_layout.addLayout(button_row)

        empty_layout.addWidget(
            empty_content, 0, Qt.AlignmentFlag.AlignCenter
        )
        empty_layout.addStretch(1)

        self._content_stack = QStackedWidget()
        self._content_stack.addWidget(self._empty_page)
        self._content_stack.addWidget(self._splitter)
        layout.addWidget(self._content_stack, 1)

    def _build_toolbar(self):
        tb = self._toolbar
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        self._act_open = QAction("打开", self)
        self._act_open.setShortcut(QKeySequence.StandardKey.Open)
        self._act_open.triggered.connect(self._on_open)

        self._act_export_json = QAction("导出 JSON", self)
        self._act_export_json.setShortcut(QKeySequence("Ctrl+E"))
        self._act_export_json.triggered.connect(self._on_export_json)
        self._act_export_json.setEnabled(False)

        self._act_find = QAction("查找", self)
        self._act_find.setShortcut(QKeySequence.StandardKey.Find)
        self._act_find.triggered.connect(self._on_find)
        self._act_find.setEnabled(False)

        self._act_compare = QAction("对比资产", self)
        self._act_compare.setShortcut(QKeySequence("Ctrl+D"))
        self._act_compare.triggered.connect(self._on_compare)
        self._act_compare.setEnabled(False)

        self._act_compare_folders = QAction("对比文件夹", self)
        self._act_compare_folders.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self._act_compare_folders.triggered.connect(self._on_compare_folders)

        self._act_log = QAction("日志", self)
        self._act_log.triggered.connect(self._on_log)

        self._act_close = QAction("关闭", self)
        self._act_close.setShortcut(QKeySequence.StandardKey.Close)
        self._act_close.triggered.connect(self._on_close)
        self._act_close.setEnabled(False)

        self._act_open.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton)
        )
        self._act_close.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DialogCloseButton)
        )
        self._empty_open_button.setDefaultAction(self._act_open)
        self._empty_open_button.setProperty("uiRole", "primary")
        self._empty_compare_button.setDefaultAction(self._act_compare)
        self._empty_compare_folders_button.setDefaultAction(
            self._act_compare_folders
        )

        tb.addAction(self._act_open)
        tb.addAction(self._act_close)
        tb.addSeparator()
        tb.addAction(self._act_export_json)
        tb.addSeparator()
        tb.addAction(self._act_find)
        tb.addSeparator()
        tb.addAction(self._act_compare)
        tb.addAction(self._act_compare_folders)
        tb.addSeparator()
        tb.addAction(self._act_log)

    # ------------------------------------------------------------------
    # Tree construction
    # ------------------------------------------------------------------

    def _build_tree(self):
        self._tree.blockSignals(True)
        self._tree.clear()

        def _root(label: str, mode: TableHandlerMode) -> QTreeWidgetItem:
            item = QTreeWidgetItem(self._tree, [label])
            item.setData(0, _ROLE_MODE, mode)
            item.setData(0, _ROLE_EXPIDX, -1)
            return item

        _root("General Information", TableHandlerMode.GeneralInformation)
        _root("Name Map",            TableHandlerMode.NameMap)

        s = self._parser.summary
        if self._parser.soft_object_paths or not bool(s.package_flags & 0x80000000):
            if s.soft_object_paths_count > 0 or s.soft_object_paths_offset > 0:
                _root("Soft Object Paths", TableHandlerMode.SoftObjectPaths)

        _root("Imports",            TableHandlerMode.Imports)
        _root("Export Information", TableHandlerMode.ExportInformation)

        total_depends = sum(len(d) for d in self._parser.depends_map)
        if total_depends != 0:
            _root("Depends Map", TableHandlerMode.DependsMap)

        if self._parser.soft_package_references:
            _root("Soft Package References", TableHandlerMode.SoftPackageReferences)

        if self._parser.data_resources:
            _root("Data Resources", TableHandlerMode.DataResources)

        if self._parser.custom_versions:
            _root("Custom Versions", TableHandlerMode.CustomVersionContainer)

        total_size = len(self._parser._raw) + len(self._parser._uexp)
        _root(f"Raw Binary ({total_size} bytes)", TableHandlerMode.RawBinaryAll)

        exp_root = QTreeWidgetItem(self._tree, ["Export Data"])
        exp_root.setData(0, _ROLE_MODE, None)
        exp_root.setData(0, _ROLE_EXPIDX, -1)

        self._exp_nodes: dict[int, QTreeWidgetItem] = {}
        for i, exp in enumerate(self._parser.export_map):
            name = str(exp.object_name) or f"[Export {i}]"
            cat = QTreeWidgetItem(exp_root, [f"Export {i + 1} ({name})"])
            cat.setData(0, _ROLE_MODE, None)
            cat.setData(0, _ROLE_EXPIDX, i)

            class_label = self._parser.resolve_package_index(exp.class_index)
            if " " in class_label:
                class_label = class_label.split(" ", 1)[1]

            n_props = len(exp.properties)
            props_node = QTreeWidgetItem(cat, [f"{class_label} ({n_props})"])
            props_node.setData(0, _ROLE_MODE, TableHandlerMode.ExportProperties)
            props_node.setData(0, _ROLE_EXPIDX, i)

            n_extra = len(exp.extras)
            extra_node = QTreeWidgetItem(cat, [f"Extra Data ({n_extra} B)"])
            extra_node.setData(0, _ROLE_MODE, TableHandlerMode.ExportData)
            extra_node.setData(0, _ROLE_EXPIDX, i)

            raw_node = QTreeWidgetItem(cat, [f"Raw Binary ({exp.serial_size} bytes)"])
            raw_node.setData(0, _ROLE_MODE, TableHandlerMode.RawBinary)
            raw_node.setData(0, _ROLE_EXPIDX, i)

            self._exp_nodes[i] = cat

        exp_root.setExpanded(False)
        self._tree.blockSignals(False)

        first = self._tree.topLevelItem(0)
        if first:
            self._tree.setCurrentItem(first)

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def _open_file(self, path: str):
        try:
            parser = UAssetParser(path)
        except Exception as exc:
            QMessageBox.critical(self, "打开失败", f"无法解析文件:\n{path}\n\n{exc}")
            return

        self._parser = parser
        self._current_path = path
        self._dirty = False
        self._build_tree()
        self._update_content_state()
        self._update_actions()

        from app.uasset.app_log import log
        log("parser", f"loaded: {os.path.basename(path)}")
        log("parser", f"  exports={parser.summary.export_count}  imports={parser.summary.import_count}  names={parser.summary.name_count}")

        self.status_message.emit(
            f"已加载: {os.path.basename(path)}  —  "
            f"{parser.summary.export_count} 个导出, "
            f"{parser.summary.import_count} 个导入, "
            f"{parser.summary.name_count} 个名称"
        )

    # -- Hex vs table routing ------------------------------------------

    def _show_hex_view(self):
        self._right_stack.setCurrentIndex(1)

    def _show_table(self):
        self._right_stack.setCurrentIndex(0)

    def _fill_mode(self, mode: TableHandlerMode, exp_idx: int):
        if mode == TableHandlerMode.RawBinary and exp_idx >= 0:
            self._show_hex_view()
            self._hex_model = fill_raw_binary_virtual(
                self._hex_view, self._parser.export_map[exp_idx])
        elif mode == TableHandlerMode.RawBinaryAll:
            self._show_hex_view()
            self._hex_model = fill_raw_binary_all_virtual(self._hex_view, self._parser)
        else:
            self._show_table()
            fill_table(self._table, mode, self._parser, export_idx=exp_idx)
            self._hex_model = None

    # ------------------------------------------------------------------
    # Slots — tree
    # ------------------------------------------------------------------

    def _on_tree_selection_changed(self):
        items = self._tree.selectedItems()
        if not items:
            return
        item    = items[0]
        mode    = item.data(0, _ROLE_MODE)
        exp_idx = item.data(0, _ROLE_EXPIDX)

        if mode is None:
            return

        self._fill_mode(mode, exp_idx if exp_idx is not None else -1)
        self._find_dialog.reset_search()

        if mode in (TableHandlerMode.ExportProperties, TableHandlerMode.ExportData) \
                and exp_idx is not None and exp_idx >= 0:
            exp = self._parser.export_map[exp_idx]
            self.status_message.emit(
                f"导出 [{exp_idx}] {exp.object_name}  —  "
                f"偏移={exp.serial_offset:#x}  大小={exp.serial_size} 字节  "
                f"属性={len(exp.properties)}  附加={len(exp.extras)} 字节"
            )

    # ------------------------------------------------------------------
    # Slots — table
    # ------------------------------------------------------------------

    def _on_table_double_clicked(self, row: int, col: int):
        if self._parser is None:
            return
        val_item = self._table.item(row, 3)
        if val_item is None:
            return
        pkg_index = val_item.data(Qt.ItemDataRole.UserRole)
        if pkg_index is None:
            return
        if pkg_index == 0:
            return
        if pkg_index < 0:
            self._jump_to_import((-pkg_index) - 1)
        else:
            self._jump_to_export(pkg_index - 1)

    def _jump_to_import(self, import_idx: int):
        for i in range(self._tree.topLevelItemCount()):
            node = self._tree.topLevelItem(i)
            if node.data(0, _ROLE_MODE) == TableHandlerMode.Imports:
                self._tree.setCurrentItem(node)
                if 0 <= import_idx < self._table.rowCount():
                    self._table.selectRow(import_idx)
                    self._table.scrollToItem(self._table.item(import_idx, 0))
                return

    def _jump_to_export(self, export_idx: int):
        cat = self._exp_nodes.get(export_idx)
        if cat and cat.childCount() > 0:
            parent = cat.parent()
            while parent:
                parent.setExpanded(True)
                parent = parent.parent()
            cat.setExpanded(True)
            props_node = cat.child(0)
            self._tree.setCurrentItem(props_node)
            self._tree.scrollToItem(props_node)

    # ------------------------------------------------------------------
    # Toolbar actions
    # ------------------------------------------------------------------

    def _on_open(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开资产", "", SUPPORTED_EXTENSIONS)
        if path:
            self._open_file(path)

    def _on_close(self):
        self._parser = None
        self._current_path = None
        self._dirty = False
        self._hex_model = None
        self._exp_nodes.clear()
        self._hex_view.setModel(None)
        self._tree.clear()
        self._table.clearContents()
        self._table.setRowCount(0)
        self._table.setColumnCount(0)
        self._show_table()
        self._update_content_state()
        self._update_actions()
        self.status_message.emit("就绪")

    def _on_export_json(self):
        if self._parser is None:
            return
        default = (
            os.path.splitext(self._current_path)[0] + ".json"
            if self._current_path else "asset.json"
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "导出为 JSON", default, "JSON 文件 (*.json);;所有文件 (*)"
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self._parser.to_json())
                self.status_message.emit(f"已导出 JSON: {os.path.basename(path)}")
            except Exception as exc:
                QMessageBox.critical(self, "导出失败", str(exc))

    def _on_find(self):
        self._find_dialog.show()
        self._find_dialog.raise_()
        self._find_dialog.activateWindow()

    def _on_compare(self):
        from app.uasset.compare_dialog import CompareDialog
        dlg = CompareDialog(
            self,
            initial_parser=self._parser,
            initial_path=self._current_path,
        )
        dlg.show()

    def _on_compare_folders(self):
        from app.uasset.folder_compare_dialog import FolderCompareDialog
        dlg = FolderCompareDialog(self)
        dlg.show()

    def _on_log(self):
        from app.uasset.app_log import get_window
        w = get_window(self)
        w.show()
        w.raise_()
        w.activateWindow()

    # ------------------------------------------------------------------
    # FindDialog interface
    # ------------------------------------------------------------------

    def active_table(self) -> QTableWidget:
        return self._table

    # ------------------------------------------------------------------
    # Drag-and-drop
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if os.path.isfile(path):
                self._open_file(path)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _retheme(self, _name: str = ""):
        self._table.viewport().update()
        self._hex_view.viewport().update()
        if self._parser is not None and self._right_stack.currentIndex() == 1:
            items = self._tree.selectedItems()
            if items:
                mode = items[0].data(0, _ROLE_MODE)
                exp_idx = items[0].data(0, _ROLE_EXPIDX)
                if mode in (TableHandlerMode.RawBinary, TableHandlerMode.RawBinaryAll):
                    vertical = self._hex_view.verticalScrollBar().value()
                    horizontal = self._hex_view.horizontalScrollBar().value()
                    current = self._hex_view.currentIndex()
                    current_pos = (
                        (current.row(), current.column()) if current.isValid() else None
                    )
                    self._fill_mode(mode, exp_idx if exp_idx is not None else -1)
                    if current_pos is not None:
                        self._hex_view.setCurrentIndex(
                            self._hex_view.model().index(*current_pos)
                        )
                    self._hex_view.verticalScrollBar().setValue(vertical)
                    self._hex_view.horizontalScrollBar().setValue(horizontal)

    def _update_content_state(self):
        has_file = self._parser is not None
        self._content_stack.setCurrentIndex(1 if has_file else 0)
        if not has_file:
            self._empty_open_button.setFocus()

    def _update_actions(self):
        has_file = self._parser is not None
        self._act_export_json.setEnabled(has_file)
        self._act_find.setEnabled(has_file)
        self._act_compare.setEnabled(has_file)
        self._act_close.setEnabled(has_file)
