"""Full AssetGUI-style UAsset viewer embedded in the UAsset workspace."""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.uasset.parser.backend import UAssetParser
from app.uasset.table_handler import (
    TableHandlerMode,
    fill_raw_binary_all_virtual,
    fill_raw_binary_virtual,
    fill_table,
    install_table_copy_menu,
)
from app.uasset.workers import AssetLoadWorker


_ROLE_MODE = Qt.ItemDataRole.UserRole + 1
_ROLE_EXPORT = Qt.ItemDataRole.UserRole + 2
_HEX_MODES = {TableHandlerMode.RawBinary, TableHandlerMode.RawBinaryAll}


class RebuiltAssetViewer(QWidget):
    """AssetGUI's tree/table/hex viewer adapted to the PatchToolPy workspace."""

    status_message = pyqtSignal(str)
    compare_requested = pyqtSignal(str, str)
    open_compare_requested = pyqtSignal(str)   # open ComparePage pre-filling left side
    folder_compare_requested = pyqtSignal(str, str)
    close_ready = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._parser = None
        self._current_path: str | None = None
        self._workers: set[AssetLoadWorker] = set()
        self._generation = 0
        self._hex_model = None

        self._open = QPushButton("打开资产")
        self._compare = QPushButton("对比资产")
        self._compare_folders = QPushButton("对比文件夹")
        self._export_json = QPushButton("导出 JSON")
        self._path_label = QLabel("未打开资产")
        self._open.clicked.connect(self._choose_file)
        self._compare.clicked.connect(self._choose_compare)
        self._compare_folders.clicked.connect(self._choose_folder_compare)
        self._export_json.clicked.connect(self._export_document_json)

        toolbar = QHBoxLayout()
        for button in (self._open, self._compare, self._compare_folders, self._export_json):
            toolbar.addWidget(button)
        toolbar.addWidget(self._path_label, 1)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabel("资产内容")
        self._tree.setMinimumWidth(210)
        self._tree.setMaximumWidth(400)
        self._tree.itemSelectionChanged.connect(self._on_tree_selection_changed)

        self._table = QTableWidget()
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.cellDoubleClicked.connect(self._on_table_double_clicked)
        install_table_copy_menu(self._table)

        self._hex_view = QTableView()
        self._right_stack = QStackedWidget()
        self._right_stack.addWidget(self._table)
        self._right_stack.addWidget(self._hex_view)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._tree)
        splitter.addWidget(self._right_stack)
        splitter.setSizes([250, 950])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(toolbar)
        layout.addWidget(splitter, 1)
        self._export_json.setEnabled(False)

    @property
    def parser(self):
        return self._parser

    def open_asset(self, path: str) -> None:
        self._generation += 1
        generation = self._generation
        for worker in tuple(self._workers):
            worker.cancel()
        self._path_label.setText(f"正在加载：{path}")
        worker = AssetLoadWorker(generation, "viewer", path, UAssetParser, self)
        worker.loaded.connect(self._on_loaded)
        worker.load_failed.connect(self._on_load_failed)
        worker.finished.connect(lambda w=worker: self._finish_worker(w))
        self._workers.add(worker)
        worker.start()

    def begin_close(self) -> bool:
        for worker in tuple(self._workers):
            worker.cancel()
        if self._workers:
            return False
        return True

    def _finish_worker(self, worker: AssetLoadWorker) -> None:
        self._workers.discard(worker)
        worker.deleteLater()
        if not self._workers:
            self.status_message.emit("资产加载任务已完成")

    def _on_loaded(self, generation: int, _slot: str, path: str, parser) -> None:
        if generation != self._generation:
            return
        self._parser = parser
        self._current_path = path
        self._path_label.setText(path)
        self._compare.setEnabled(True)
        self._export_json.setEnabled(True)
        self._build_tree()
        self.status_message.emit(
            f"已加载 {os.path.basename(path)}："
            f"{parser.summary.export_count} 个导出，"
            f"{parser.summary.import_count} 个导入，"
            f"{parser.summary.name_count} 个名称"
        )

    def _on_load_failed(self, generation: int, _slot: str, path: str, message: str) -> None:
        if generation != self._generation:
            return
        self._path_label.setText(f"加载失败：{path}")
        QMessageBox.critical(self, "打开失败", f"无法解析文件：\n{path}\n\n{message}")
        self.status_message.emit(f"加载失败：{path}")

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 UAsset", "", "UAsset (*.uasset *.umap)"
        )
        if path:
            self.open_asset(path)

    def _choose_compare(self) -> None:
        self.open_compare_requested.emit(self._current_path or "")

    def _choose_folder_compare(self) -> None:
        # Create the dedicated folder-comparison tab first. Directory selection
        # belongs to that page, not to the asset viewer's button handler.
        self.folder_compare_requested.emit("", "")

    def _root(self, label: str, mode: TableHandlerMode) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self._tree, [label])
        item.setData(0, _ROLE_MODE, mode)
        item.setData(0, _ROLE_EXPORT, -1)
        return item

    def _build_tree(self) -> None:
        parser = self._parser
        self._tree.blockSignals(True)
        self._tree.clear()
        self._exp_nodes: dict[int, QTreeWidgetItem] = {}
        self._root("General Information", TableHandlerMode.GeneralInformation)
        self._root("Name Map", TableHandlerMode.NameMap)
        if parser.soft_object_paths:
            self._root("Soft Object Paths", TableHandlerMode.SoftObjectPaths)
        self._root("Imports", TableHandlerMode.Imports)
        self._root("Export Information", TableHandlerMode.ExportInformation)
        if any(parser.depends_map):
            self._root("Depends Map", TableHandlerMode.DependsMap)
        if parser.soft_package_references:
            self._root("Soft Package References", TableHandlerMode.SoftPackageReferences)
        if parser.data_resources:
            self._root("Data Resources", TableHandlerMode.DataResources)
        if parser.custom_versions:
            self._root("Custom Versions", TableHandlerMode.CustomVersionContainer)

        total = len(parser._raw) + len(parser._uexp)
        self._root(f"Raw Binary ({total} bytes)", TableHandlerMode.RawBinaryAll)
        exports = QTreeWidgetItem(self._tree, ["Export Data"])
        exports.setData(0, _ROLE_MODE, None)
        for index, exp in enumerate(parser.export_map):
            name = str(exp.object_name) or f"Export {index}"
            group = QTreeWidgetItem(exports, [f"Export {index + 1} ({name})"])
            group.setData(0, _ROLE_MODE, None)
            group.setData(0, _ROLE_EXPORT, index)
            class_name = parser.resolve_package_index(exp.class_index)
            if " " in class_name:
                class_name = class_name.split(" ", 1)[1]
            props = QTreeWidgetItem(group, [f"{class_name} ({len(exp.properties)})"])
            self._set_node(props, TableHandlerMode.ExportProperties, index)
            extra = QTreeWidgetItem(group, [f"Extra Data ({len(exp.extras)} B)"])
            self._set_node(extra, TableHandlerMode.ExportData, index)
            raw = QTreeWidgetItem(group, [f"Raw Binary ({exp.serial_size} bytes)"])
            self._set_node(raw, TableHandlerMode.RawBinary, index)
            self._exp_nodes[index] = group
        self._tree.blockSignals(False)
        first = self._tree.topLevelItem(0)
        if first:
            self._tree.setCurrentItem(first)

    @staticmethod
    def _set_node(item: QTreeWidgetItem, mode: TableHandlerMode, export_index: int) -> None:
        item.setData(0, _ROLE_MODE, mode)
        item.setData(0, _ROLE_EXPORT, export_index)

    def _on_tree_selection_changed(self) -> None:
        items = self._tree.selectedItems()
        if not items or self._parser is None:
            return
        item = items[0]
        mode = item.data(0, _ROLE_MODE)
        export_index = item.data(0, _ROLE_EXPORT)
        if mode is None:
            return
        if mode == TableHandlerMode.RawBinary and export_index >= 0:
            self._right_stack.setCurrentIndex(1)
            self._hex_model = fill_raw_binary_virtual(
                self._hex_view, self._parser.export_map[export_index]
            )
        elif mode == TableHandlerMode.RawBinaryAll:
            self._right_stack.setCurrentIndex(1)
            self._hex_model = fill_raw_binary_all_virtual(self._hex_view, self._parser)
        else:
            self._right_stack.setCurrentIndex(0)
            fill_table(self._table, mode, self._parser, export_index)
            self._hex_model = None
        self.status_message.emit(item.text(0))

    def _on_table_double_clicked(self, row: int, _column: int) -> None:
        value = self._table.item(row, 3)
        if value is None:
            return
        package_index = value.data(Qt.ItemDataRole.UserRole)
        if package_index is None:
            return
        if package_index < 0:
            for index in range(self._tree.topLevelItemCount()):
                node = self._tree.topLevelItem(index)
                if node.data(0, _ROLE_MODE) == TableHandlerMode.Imports:
                    self._tree.setCurrentItem(node)
                    self._table.selectRow(-package_index - 1)
                    return
        elif package_index > 0:
            group = self._exp_nodes.get(package_index - 1)
            if group:
                group.setExpanded(True)
                self._tree.setCurrentItem(group.child(0))

    def _export_document_json(self) -> None:
        if self._parser is None or not self._current_path:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出 JSON", "", "JSON (*.json)")
        if not path:
            return
        import json
        from dataclasses import asdict
        from app.uasset.domain.adapter import from_legacy_parser
        document = from_legacy_parser(self._parser)
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(asdict(document), stream, ensure_ascii=False, indent=2, default=str)
        self.status_message.emit(f"已导出 JSON：{path}")

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith((".uasset", ".umap")):
                self.open_asset(path)
                event.acceptProposedAction()
                return


__all__ = ["RebuiltAssetViewer"]
