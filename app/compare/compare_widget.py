import os

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import i18n, tr
from ..theme import theme
from ..widgets.folder_selector import FolderSelector
from .compare_engine import CompareResult, FileStatus, compare_folders
from .diff_viewer import DiffViewer
from .patch_engine import apply_patch, generate_patch, read_patch_manifest


# ── Color helpers (read from theme at call time) ─────────────────

def _row_colors():
    return {
        FileStatus.ADDED:    theme.qcolor("row_added"),
        FileStatus.DELETED:  theme.qcolor("row_deleted"),
        FileStatus.MODIFIED: theme.qcolor("row_modified"),
        FileStatus.SAME:     theme.qcolor("row_same"),
    }

def _row_colors_alt():
    return {
        FileStatus.ADDED:    theme.qcolor("row_added_alt"),
        FileStatus.DELETED:  theme.qcolor("row_deleted_alt"),
        FileStatus.MODIFIED: theme.qcolor("row_modified_alt"),
        FileStatus.SAME:     theme.qcolor("row_same_alt"),
    }

def _text_colors():
    return {
        FileStatus.ADDED:    theme.qcolor("green"),
        FileStatus.DELETED:  theme.qcolor("red"),
        FileStatus.MODIFIED: theme.qcolor("orange"),
        FileStatus.SAME:     theme.qcolor("text_2"),
    }

STATUS_ARROWS = {
    FileStatus.ADDED:    "\u2192",     # →
    FileStatus.DELETED:  "\u2190",     # ←
    FileStatus.MODIFIED: "\u2260",     # ≠
    FileStatus.SAME:     "=",          # =
}

# ── Column layout (Beyond Compare dual-pane) ───────────────────────
#  Left Name | Left Size | Left Time | [Arrow] | Right Name | Right Size | Right Time
COL_NAME_L  = 0
COL_SIZE_L  = 1
COL_MTIME_L = 2
COL_STATUS  = 3
COL_NAME_R  = 4
COL_SIZE_R  = 5
COL_MTIME_R = 6
NUM_COLS    = 7


def _format_size(size: int) -> str:
    if size == 0:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / (1024 * 1024 * 1024):.1f} GB"


def _make_color_icon(color: QColor, size: int = 14) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(color))
    p.setPen(QPen(color.darker(130), 1))
    p.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    p.end()
    return QIcon(pix)


class _FilterButton(QToolButton):
    def __init__(self, color: QColor, text: str, checked: bool = True, parent=None):
        super().__init__(parent)
        self._color = color
        self.setCheckable(True)
        self.setChecked(checked)
        self.setText(text)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIcon(_make_color_icon(color))
        self._apply_style()
        self.toggled.connect(lambda: self._apply_style())

    def update_color(self, color: QColor):
        self._color = color
        self.setIcon(_make_color_icon(color))
        self._apply_style()

    def _apply_style(self):
        if self.isChecked():
            self.setStyleSheet(f"""
                QToolButton {{
                    background: {self._color.darker(180).name()};
                    border: 1px solid {self._color.name()};
                    border-radius: 4px; padding: 4px 10px;
                    font-weight: bold; font-size: 12px; color: {self._color.lighter(130).name()}; min-width: 55px;
                }}
                QToolButton:hover {{ background: {self._color.darker(150).name()}; }}
            """)
        else:
            self.setStyleSheet(f"""
                QToolButton {{
                    background: {theme.c("btn2_bg")}; border: 1px solid {theme.c("btn2_border")}; border-radius: 4px;
                    padding: 4px 10px; font-size: 12px; color: {theme.c("text_3")}; min-width: 55px;
                }}
                QToolButton:hover {{ background: {theme.c("btn2_hover")}; color: {theme.c("text_2")}; }}
            """)

    def update_text(self, text: str):
        self.setText(text)


class _StatsLabel(QLabel):
    def __init__(self, color: QColor, text: str = "", parent=None):
        super().__init__(text, parent)
        self._color = color
        self._apply_style()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(80)

    def update_color(self, color: QColor):
        self._color = color
        self._apply_style()

    def _apply_style(self):
        self.setStyleSheet(f"""
            QLabel {{
                background-color: {self._color.darker(200).name()};
                border: 1px solid {self._color.darker(140).name()};
                border-radius: 3px; padding: 3px 10px;
                font-size: 12px; font-weight: bold; color: {self._color.lighter(120).name()};
            }}
        """)


class CompareThread(QThread):
    finished = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, left: str, right: str):
        super().__init__()
        self._left = left
        self._right = right

    def run(self):
        try:
            result = compare_folders(self._left, self._right)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class CompareWidget(QWidget):
    status_message = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._result: CompareResult | None = None
        self._compare_thread: CompareThread | None = None
        self._setup_ui()
        i18n.language_changed.connect(self._retranslate)
        theme.theme_changed.connect(self._retheme)

    # ── UI Setup ────────────────────────────────────────────────────

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        # ── Top: Dual path selectors side-by-side ──
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self._source_selector = FolderSelector("source_folder")
        self._target_selector = FolderSelector("target_folder")
        self._btn_swap = QPushButton(tr("btn_swap"))
        self._btn_swap.setProperty("class", "secondary")
        self._btn_swap.setFixedWidth(60)
        self._btn_swap.clicked.connect(self._swap_folders)
        path_row.addWidget(self._source_selector, 1)
        path_row.addWidget(self._btn_swap)
        path_row.addWidget(self._target_selector, 1)
        layout.addLayout(path_row)

        # ── Toolbar ──
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self._btn_compare = QPushButton(tr("btn_compare"))
        self._btn_compare.setFixedWidth(90)
        self._btn_compare.clicked.connect(self._do_compare)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.Shape.VLine)
        sep1.setStyleSheet(f"color: {theme.c('border')};")

        self._filter_same = _FilterButton(theme.qcolor("text_2"), tr("filter_same"), False)
        self._filter_modified = _FilterButton(theme.qcolor("orange"), tr("filter_modified"))
        self._filter_added = _FilterButton(theme.qcolor("green"), tr("filter_added"))
        self._filter_deleted = _FilterButton(theme.qcolor("red"), tr("filter_deleted"))
        for fb in (self._filter_same, self._filter_modified, self._filter_added, self._filter_deleted):
            fb.toggled.connect(self._apply_filter)

        self._sep1 = sep1
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.VLine)
        sep2.setStyleSheet(f"color: {theme.c('border')};")

        self._sep2 = sep2
        self._btn_expand = QToolButton()
        self._btn_expand.setText(tr("filter_expand_all"))
        self._btn_expand.clicked.connect(lambda: self._tree.expandAll())
        self._btn_collapse = QToolButton()
        self._btn_collapse.setText(tr("filter_collapse_all"))
        self._btn_collapse.clicked.connect(lambda: self._tree.collapseAll())
        self._apply_tool_btn_style()

        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setFixedHeight(18)
        self._progress.setFixedWidth(120)
        self._progress.setVisible(False)

        toolbar.addWidget(self._btn_compare)
        toolbar.addWidget(sep1)
        toolbar.addWidget(self._filter_same)
        toolbar.addWidget(self._filter_modified)
        toolbar.addWidget(self._filter_added)
        toolbar.addWidget(self._filter_deleted)
        toolbar.addWidget(sep2)
        toolbar.addWidget(self._btn_expand)
        toolbar.addWidget(self._btn_collapse)
        toolbar.addStretch()
        toolbar.addWidget(self._progress)
        layout.addLayout(toolbar)

        # ── Main tree (dual-pane columns) ──
        self._tree = QTreeWidget()
        self._tree.setColumnCount(NUM_COLS)
        self._tree.setAlternatingRowColors(False)
        self._tree.setRootIsDecorated(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tree.setIndentation(20)
        self._tree.setAnimated(True)
        self._update_header()

        header = self._tree.header()
        header.setStretchLastSection(False)
        # Left name and right name stretch equally
        header.setSectionResizeMode(COL_NAME_L, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_SIZE_L, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(COL_MTIME_L, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(COL_NAME_R, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_SIZE_R, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(COL_MTIME_R, QHeaderView.ResizeMode.Fixed)

        self._tree.setColumnWidth(COL_SIZE_L, 75)
        self._tree.setColumnWidth(COL_MTIME_L, 140)
        self._tree.setColumnWidth(COL_STATUS, 36)
        self._tree.setColumnWidth(COL_SIZE_R, 75)
        self._tree.setColumnWidth(COL_MTIME_R, 140)

        self._apply_tree_style()

        self._tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self._tree, 1)

        # ── Bottom bar: stats + actions ──
        bottom = QHBoxLayout()
        bottom.setSpacing(8)

        self._stat_total = _StatsLabel(theme.qcolor("text_2"), tr("stats_total").format(0))
        self._stat_same = _StatsLabel(theme.qcolor("text_2"), tr("stats_same").format(0))
        self._stat_modified = _StatsLabel(theme.qcolor("orange"), tr("stats_modified").format(0))
        self._stat_added = _StatsLabel(theme.qcolor("green"), tr("stats_added").format(0))
        self._stat_deleted = _StatsLabel(theme.qcolor("red"), tr("stats_deleted").format(0))

        bottom.addWidget(self._stat_total)
        bottom.addWidget(self._stat_same)
        bottom.addWidget(self._stat_modified)
        bottom.addWidget(self._stat_added)
        bottom.addWidget(self._stat_deleted)
        bottom.addStretch()

        self._btn_generate = QPushButton(tr("btn_generate_patch"))
        self._btn_generate.setProperty("class", "success")
        self._btn_generate.setEnabled(False)
        self._btn_generate.clicked.connect(self._generate_patch)

        self._btn_apply = QPushButton(tr("btn_apply_patch"))
        self._btn_apply.setProperty("class", "warning")
        self._btn_apply.clicked.connect(self._apply_patch)

        bottom.addWidget(self._btn_generate)
        bottom.addWidget(self._btn_apply)
        layout.addLayout(bottom)

    def _update_header(self):
        self._tree.setHeaderLabels([
            tr("col_name"),       # Left name
            tr("col_size_left"),  # Left size
            tr("col_mtime_left"), # Left time
            "",                   # Arrow
            tr("col_name"),       # Right name
            tr("col_size_right"), # Right size
            tr("col_mtime_right"),# Right time
        ])

    # ── Folder swap ─────────────────────────────────────────────────

    def _swap_folders(self):
        left = self._source_selector.path()
        right = self._target_selector.path()
        self._source_selector.set_path(right)
        self._target_selector.set_path(left)

    # ── Compare ─────────────────────────────────────────────────────

    def _do_compare(self):
        left = self._source_selector.path()
        right = self._target_selector.path()

        if not left or not right:
            QMessageBox.warning(self, "PatchTool", tr("please_select_folders"))
            return
        if not os.path.isdir(left):
            QMessageBox.warning(self, "PatchTool", tr("folder_not_exist").format(left))
            return
        if not os.path.isdir(right):
            QMessageBox.warning(self, "PatchTool", tr("folder_not_exist").format(right))
            return

        self._btn_compare.setEnabled(False)
        self._progress.setVisible(True)
        self.status_message.emit(tr("compare_progress"))

        self._compare_thread = CompareThread(left, right)
        self._compare_thread.finished.connect(self._on_compare_done)
        self._compare_thread.error.connect(self._on_compare_error)
        self._compare_thread.start()

    def _on_compare_done(self, result: CompareResult):
        self._result = result
        self._btn_compare.setEnabled(True)
        self._progress.setVisible(False)
        self._btn_generate.setEnabled(result.diff_count > 0)
        self._populate_tree()
        self._update_stats()

        total = len(result.entries)
        diff = result.diff_count
        if diff > 0:
            self.status_message.emit(tr("compare_done").format(diff, total))
        else:
            self.status_message.emit(tr("compare_no_diff").format(total))

    def _on_compare_error(self, msg: str):
        self._btn_compare.setEnabled(True)
        self._progress.setVisible(False)
        QMessageBox.critical(self, "PatchTool", msg)

    # ── Tree population (dual-pane hierarchical) ────────────────────

    def _populate_tree(self):
        self._tree.clear()
        if not self._result:
            return

        show_same = self._filter_same.isChecked()
        show_mod = self._filter_modified.isChecked()
        show_add = self._filter_added.isChecked()
        show_del = self._filter_deleted.isChecked()

        # Group by directory
        dir_tree: dict[str, list] = {}
        for entry in self._result.entries:
            if entry.status == FileStatus.SAME and not show_same:
                continue
            if entry.status == FileStatus.MODIFIED and not show_mod:
                continue
            if entry.status == FileStatus.ADDED and not show_add:
                continue
            if entry.status == FileStatus.DELETED and not show_del:
                continue
            d = entry.directory if entry.directory else "."
            dir_tree.setdefault(d, []).append(entry)

        folder_items: dict[str, QTreeWidgetItem] = {}
        bold_font = QFont()
        bold_font.setBold(True)

        def _get_folder_item(path: str) -> QTreeWidgetItem | None:
            if path in folder_items:
                return folder_items[path]
            if path == ".":
                return None

            parts = path.split("/")
            parent_path = "/".join(parts[:-1]) if len(parts) > 1 else None
            parent = _get_folder_item(parent_path) if parent_path else None

            display = "\U0001F4C1 " + parts[-1]
            cols = [""] * NUM_COLS
            cols[COL_NAME_L] = display
            cols[COL_NAME_R] = display
            item = QTreeWidgetItem(cols)
            item.setFont(COL_NAME_L, bold_font)
            item.setFont(COL_NAME_R, bold_font)
            item.setExpanded(True)

            if parent:
                parent.addChild(item)
            else:
                self._tree.addTopLevelItem(item)
            folder_items[path] = item
            return item

        sorted_dirs = sorted(dir_tree.keys())
        row_idx = 0

        arrow_font = QFont()
        arrow_font.setBold(True)
        arrow_font.setPointSize(12)

        for d in sorted_dirs:
            folder_node = _get_folder_item(d) if d != "." else None
            entries = sorted(dir_tree[d], key=lambda e: e.filename.lower())

            # Color folder node
            if folder_node:
                has_diff = any(e.status != FileStatus.SAME for e in entries)
                bg = theme.qcolor("row_modified") if has_diff else theme.qcolor("bg_elevated")
                for col in range(NUM_COLS):
                    folder_node.setBackground(col, QBrush(bg))

            rc = _row_colors()
            rca = _row_colors_alt()
            tc = _text_colors()
            for entry in entries:
                row_idx += 1
                is_alt = row_idx % 2 == 0
                colors = rca if is_alt else rc
                bg = QBrush(colors[entry.status])
                fg = QBrush(tc[entry.status])
                missing_fg = QBrush(theme.qcolor("text_3"))

                # Build the dual-pane row
                cols = [""] * NUM_COLS

                # Left side
                if entry.status == FileStatus.ADDED:
                    # Only on right — left side empty
                    cols[COL_NAME_L] = ""
                    cols[COL_SIZE_L] = ""
                    cols[COL_MTIME_L] = ""
                else:
                    cols[COL_NAME_L] = entry.filename
                    cols[COL_SIZE_L] = _format_size(entry.size_left)
                    cols[COL_MTIME_L] = entry.mtime_left_str

                # Center arrow
                cols[COL_STATUS] = STATUS_ARROWS[entry.status]

                # Right side
                if entry.status == FileStatus.DELETED:
                    # Only on left — right side empty
                    cols[COL_NAME_R] = ""
                    cols[COL_SIZE_R] = ""
                    cols[COL_MTIME_R] = ""
                else:
                    cols[COL_NAME_R] = entry.filename
                    cols[COL_SIZE_R] = _format_size(entry.size_right)
                    cols[COL_MTIME_R] = entry.mtime_right_str

                item = QTreeWidgetItem(cols)

                # Apply background to all columns
                for col in range(NUM_COLS):
                    item.setBackground(col, bg)

                # Apply foreground colors
                if entry.status == FileStatus.ADDED:
                    # Left side: greyed out, Right side: colored
                    for col in (COL_NAME_L, COL_SIZE_L, COL_MTIME_L):
                        item.setForeground(col, missing_fg)
                    for col in (COL_NAME_R, COL_SIZE_R, COL_MTIME_R):
                        item.setForeground(col, fg)
                elif entry.status == FileStatus.DELETED:
                    # Left side: colored, Right side: greyed out
                    for col in (COL_NAME_L, COL_SIZE_L, COL_MTIME_L):
                        item.setForeground(col, fg)
                    for col in (COL_NAME_R, COL_SIZE_R, COL_MTIME_R):
                        item.setForeground(col, missing_fg)
                else:
                    for col in range(NUM_COLS):
                        item.setForeground(col, fg)

                # Arrow column styling
                item.setTextAlignment(COL_STATUS, Qt.AlignmentFlag.AlignCenter)
                item.setFont(COL_STATUS, arrow_font)
                item.setForeground(COL_STATUS, fg)

                # Right-align sizes
                item.setTextAlignment(COL_SIZE_L,
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setTextAlignment(COL_SIZE_R,
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                item.setData(COL_NAME_L, Qt.ItemDataRole.UserRole, entry)

                if folder_node:
                    folder_node.addChild(item)
                else:
                    self._tree.addTopLevelItem(item)

        self._tree.expandAll()

    # ── Statistics ──────────────────────────────────────────────────

    def _update_stats(self):
        if not self._result:
            return
        total = len(self._result.entries)
        same = len(self._result.same)
        mod = len(self._result.modified)
        add = len(self._result.added)
        delete = len(self._result.deleted)

        self._stat_total.setText(tr("stats_total").format(total))
        self._stat_same.setText(tr("stats_same").format(same))
        self._stat_modified.setText(tr("stats_modified").format(mod))
        self._stat_added.setText(tr("stats_added").format(add))
        self._stat_deleted.setText(tr("stats_deleted").format(delete))

    # ── Filter ──────────────────────────────────────────────────────

    def _apply_filter(self):
        self._populate_tree()

    # ── Double click → diff viewer ──────────────────────────────────

    def _on_item_double_clicked(self, item: QTreeWidgetItem, column: int):
        entry = item.data(COL_NAME_L, Qt.ItemDataRole.UserRole)
        if entry is None or not self._result:
            return
        left_path = os.path.join(self._result.left_root, entry.rel_path)
        right_path = os.path.join(self._result.right_root, entry.rel_path)
        viewer = DiffViewer(left_path, right_path, entry.rel_path, self)
        viewer.exec()

    # ── Patch generation ────────────────────────────────────────────

    def _generate_patch(self):
        if not self._result or self._result.diff_count == 0:
            QMessageBox.information(self, "PatchTool", tr("no_diff_to_patch"))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("save_patch"), "", tr("patch_file"))
        if not path:
            return
        try:
            generate_patch(self._result, path)
            self.status_message.emit(tr("patch_generated").format(path))
            QMessageBox.information(self, "PatchTool", tr("patch_generated").format(path))
        except Exception as e:
            QMessageBox.critical(self, "PatchTool", tr("patch_generate_error").format(str(e)))

    # ── Patch application ───────────────────────────────────────────

    def _apply_patch(self):
        patch_path, _ = QFileDialog.getOpenFileName(
            self, tr("select_patch_file"), "", tr("patch_file"))
        if not patch_path:
            return
        target_dir = QFileDialog.getExistingDirectory(self, tr("select_target_folder"))
        if not target_dir:
            return
        try:
            manifest = read_patch_manifest(patch_path)
            added = len(manifest.get("added", []))
            modified = len(manifest.get("modified", []))
            deleted = len(manifest.get("deleted", []))
            reply = QMessageBox.question(
                self, tr("confirm_apply_patch"),
                tr("apply_patch_warning").format(added, modified, deleted),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return
            summary = apply_patch(patch_path, target_dir)
            self.status_message.emit(tr("patch_applied").format(target_dir))
            QMessageBox.information(self, "PatchTool", tr("patch_applied").format(target_dir))
        except Exception as e:
            QMessageBox.critical(self, "PatchTool", tr("patch_apply_error").format(str(e)))

    # ── Theme ──────────────────────────────────────────────────────

    def _apply_tree_style(self):
        self._tree.setStyleSheet(f"""
            QTreeWidget {{
                font-size: 13px;
                background-color: {theme.c("bg_base")};
                color: {theme.c("text_1")};
                border: 1px solid {theme.c("border")};
                border-radius: 4px;
            }}
            QTreeWidget::item {{
                padding: 2px 4px;
            }}
            QTreeWidget::item:selected {{
                background-color: {theme.c("bg_elevated")};
                color: {theme.c("accent")};
            }}
            QTreeWidget::item:hover:!selected {{
                background-color: {theme.c("bg_surface")};
            }}
            QHeaderView::section {{
                background-color: {theme.c("bg_surface")};
                border: none;
                border-bottom: 2px solid {theme.c("border")};
                border-right: 1px solid {theme.c("border_lite")};
                padding: 6px 8px;
                font-weight: bold;
                font-size: 13px;
                color: {theme.c("text_2")};
            }}
        """)

    def _apply_tool_btn_style(self):
        style = f"""
            QToolButton {{
                padding: 4px 8px; font-size: 12px;
                background: {theme.c("btn2_bg")}; border: 1px solid {theme.c("btn2_border")};
                border-radius: 4px; color: {theme.c("text_2")};
            }}
            QToolButton:hover {{ background: {theme.c("btn2_hover")}; color: {theme.c("text_1")}; }}
        """
        self._btn_expand.setStyleSheet(style)
        self._btn_collapse.setStyleSheet(style)

    def _retheme(self, name: str):
        self._apply_tree_style()
        self._apply_tool_btn_style()
        # Update separator colors
        sep_style = f"color: {theme.c('border')};"
        self._sep1.setStyleSheet(sep_style)
        self._sep2.setStyleSheet(sep_style)
        # Update filter button colors
        self._filter_same.update_color(theme.qcolor("text_2"))
        self._filter_modified.update_color(theme.qcolor("orange"))
        self._filter_added.update_color(theme.qcolor("green"))
        self._filter_deleted.update_color(theme.qcolor("red"))
        # Update stats label colors
        self._stat_total.update_color(QColor(theme.c("text_2")))
        self._stat_same.update_color(QColor(theme.c("text_2")))
        self._stat_modified.update_color(theme.qcolor("orange"))
        self._stat_added.update_color(theme.qcolor("green"))
        self._stat_deleted.update_color(theme.qcolor("red"))
        # Re-populate tree with new colors
        if self._result:
            self._populate_tree()

    # ── i18n ────────────────────────────────────────────────────────

    def _retranslate(self):
        self._btn_compare.setText(tr("btn_compare"))
        self._btn_swap.setText(tr("btn_swap"))
        self._btn_generate.setText(tr("btn_generate_patch"))
        self._btn_apply.setText(tr("btn_apply_patch"))
        self._filter_same.update_text(tr("filter_same"))
        self._filter_modified.update_text(tr("filter_modified"))
        self._filter_added.update_text(tr("filter_added"))
        self._filter_deleted.update_text(tr("filter_deleted"))
        self._btn_expand.setText(tr("filter_expand_all"))
        self._btn_collapse.setText(tr("filter_collapse_all"))
        self._update_header()
        self._update_stats()
        if self._result:
            self._populate_tree()
