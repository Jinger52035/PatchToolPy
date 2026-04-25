"""MemReport viewer widget — import, parse and display UE memreport files.

Uses JSON as intermediate data format: .memreport → JSON → UI display.
JSON cache is stored in the application's local cache folder.
Supports multi-report comparison with statistical charts.
"""

import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import i18n, tr
from ..theme import theme
from .cache import get_cache_dir, get_cached_json_path, is_cache_valid
from .chart_widgets import KVBarChart, MemoryPieChart, TableBarChart
from .compare_view import CompareView
from .memreport_parser import (
    KeyValueSection,
    MemReport,
    RawSection,
    Section,
    TableSection,
    export_json,
    import_json,
    parse_and_export,
    parse_memreport,
)


def _format_number(text: str) -> str:
    """Try to format a numeric string nicely."""
    cleaned = text.replace(",", "")
    try:
        val = float(cleaned)
        if val == int(val) and "." not in text:
            return f"{int(val):,}"
        return f"{val:,.2f}"
    except (ValueError, OverflowError):
        return text


def _is_numeric(text: str) -> bool:
    cleaned = text.replace(",", "").strip()
    try:
        float(cleaned)
        return True
    except (ValueError, OverflowError):
        return False


class _NumericTableItem(QTableWidgetItem):
    """Table item that sorts numerically."""

    def __init__(self, text: str):
        super().__init__(text)
        cleaned = text.replace(",", "").strip()
        try:
            self._value = float(cleaned)
        except (ValueError, OverflowError):
            self._value = 0.0

    def __lt__(self, other):
        if isinstance(other, _NumericTableItem):
            return self._value < other._value
        return super().__lt__(other)


# ── Key-Value display ──────────────────────────────────────────────

class KVView(QWidget):
    def __init__(self, section: KeyValueSection, parent=None):
        super().__init__(parent)
        self._section = section
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Tab widget: Table | Bar Chart | Pie Chart
        self._tabs = QTabWidget()
        self._tabs.setTabPosition(QTabWidget.TabPosition.South)
        layout.addWidget(self._tabs, 1)

        # Table tab
        table_widget = QWidget()
        table_layout = QVBoxLayout(table_widget)
        table_layout.setContentsMargins(0, 0, 0, 0)

        table = QTableWidget(len(section.data), 2)
        table.setHorizontalHeaderLabels([tr("mr_key"), tr("mr_value")])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setStyleSheet(
            f"QTableWidget {{ font-size: 13px; background-color: {theme.c('bg_base')}; color: {theme.c('text_1')}; }}"
        )

        bold_font = QFont()
        bold_font.setBold(True)

        for row, (key, value) in enumerate(section.data.items()):
            key_item = QTableWidgetItem(key)
            key_item.setFont(bold_font)
            val_item = QTableWidgetItem(value)
            table.setItem(row, 0, key_item)
            table.setItem(row, 1, val_item)

        table_layout.addWidget(table)
        self._tabs.addTab(table_widget, tr("mr_view_table"))

        # Bar chart tab
        bar_chart = KVBarChart(section)
        self._tabs.addTab(bar_chart, tr("mr_view_chart"))

        # Pie chart tab
        pie_chart = MemoryPieChart(section)
        self._tabs.addTab(pie_chart, tr("mr_view_pie"))


# ── Table display (with search & sort) ─────────────────────────────

class TableView(QWidget):
    def __init__(self, section: TableSection, parent=None):
        super().__init__(parent)
        self._section = section
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Tab widget: Table | Chart
        self._tabs = QTabWidget()
        self._tabs.setTabPosition(QTabWidget.TabPosition.South)
        layout.addWidget(self._tabs, 1)

        # Table tab
        table_widget = QWidget()
        table_layout = QVBoxLayout(table_widget)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(6)

        # Toolbar: search + info
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self._search = QLineEdit()
        self._search.setPlaceholderText(tr("mr_search_placeholder"))
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._apply_filter)
        self._search.setFixedWidth(250)

        self._info_label = QLabel()
        self._info_label.setStyleSheet(f"color: {theme.c('text_2')}; font-size: 12px;")

        toolbar.addWidget(QLabel(tr("mr_search")))
        toolbar.addWidget(self._search)
        toolbar.addStretch()
        toolbar.addWidget(self._info_label)
        table_layout.addLayout(toolbar)

        # Table
        num_rows = len(section.rows)
        num_cols = len(section.headers)

        self._table = QTableWidget(num_rows, num_cols)
        self._table.setHorizontalHeaderLabels(section.headers)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setStyleSheet(
            f"QTableWidget {{ font-size: 13px; background-color: {theme.c('bg_base')}; color: {theme.c('text_1')}; }}"
        )

        self._table.setSortingEnabled(False)

        # Determine which columns are numeric
        self._numeric_cols = set()
        for col_idx in range(num_cols):
            sample_count = 0
            numeric_count = 0
            for row in section.rows[:min(20, num_rows)]:
                if col_idx < len(row) and row[col_idx].strip():
                    sample_count += 1
                    if _is_numeric(row[col_idx]):
                        numeric_count += 1
            if sample_count > 0 and numeric_count / sample_count > 0.6:
                self._numeric_cols.add(col_idx)

        # Fill data
        for row_idx, row_data in enumerate(section.rows):
            for col_idx in range(num_cols):
                text = row_data[col_idx] if col_idx < len(row_data) else ""
                if col_idx in self._numeric_cols:
                    display = _format_number(text)
                    item = _NumericTableItem(display)
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                else:
                    item = QTableWidgetItem(text)
                self._table.setItem(row_idx, col_idx, item)

        self._table.setSortingEnabled(True)

        header = self._table.horizontalHeader()
        self._table.resizeColumnsToContents()
        for col in range(num_cols):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            header_width = max(
                self._table.columnWidth(col),
                len(section.headers[col]) * 10 + 20
            )
            self._table.setColumnWidth(col, header_width)

        table_layout.addWidget(self._table, 1)
        self._update_info()

        self._tabs.addTab(table_widget, tr("mr_view_table"))

        # Chart tab (only if there are numeric columns)
        if self._numeric_cols:
            chart = TableBarChart(section)
            self._tabs.addTab(chart, tr("mr_view_chart"))

    def _apply_filter(self):
        query = self._search.text().lower()
        for row in range(self._table.rowCount()):
            match = not query
            if query:
                for col in range(self._table.columnCount()):
                    item = self._table.item(row, col)
                    if item and query in item.text().lower():
                        match = True
                        break
            self._table.setRowHidden(row, not match)
        self._update_info()

    def _update_info(self):
        total = self._table.rowCount()
        visible = sum(1 for r in range(total) if not self._table.isRowHidden(r))
        if visible == total:
            self._info_label.setText(tr("mr_rows_total").format(total))
        else:
            self._info_label.setText(tr("mr_rows_filtered").format(visible, total))


# ── Raw text display ───────────────────────────────────────────────

class RawView(QWidget):
    def __init__(self, section: RawSection, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setPlainText("\n".join(section.lines))
        text_edit.setStyleSheet(
            f"font-family: {theme.c('font_mono')}; "
            f"font-size: 13px; background-color: {theme.c('bg_base')}; color: {theme.c('text_1')};"
        )
        layout.addWidget(text_edit)


# ── Summary overview ───────────────────────────────────────────────

class SummaryView(QWidget):
    def __init__(self, report: MemReport, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Title
        title = QLabel(f"\U0001F4CA {tr('mr_overview')} — {report.filename}")
        title.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {theme.c('accent')};")
        layout.addWidget(title)

        # File info
        info = QLabel(tr("mr_file_path").format(report.filepath))
        info.setStyleSheet(f"font-size: 12px; color: {theme.c('text_2')};")
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(info)

        sections_label = QLabel(tr("mr_sections_count").format(len(report.sections)))
        sections_label.setStyleSheet(f"font-size: 13px; color: {theme.c('text_2')};")
        layout.addWidget(sections_label)

        # Section summary table
        table = QTableWidget(len(report.sections), 3)
        table.setHorizontalHeaderLabels([
            tr("mr_section_name"), tr("mr_section_type"), tr("mr_section_detail")
        ])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        type_colors = {
            "table": QColor(theme.c("bg_elevated")),
            "kv": QColor(theme.c("diff_add_bg")),
            "raw": QColor(theme.c("row_modified")),
        }

        bold = QFont()
        bold.setBold(True)

        for row, section in enumerate(report.sections):
            name_item = QTableWidgetItem(section.name)
            name_item.setFont(bold)
            table.setItem(row, 0, name_item)

            if isinstance(section, TableSection):
                type_text = tr("mr_type_table")
                detail = tr("mr_table_info").format(len(section.rows), len(section.headers))
                color = type_colors["table"]
            elif isinstance(section, KeyValueSection):
                type_text = tr("mr_type_kv")
                detail = tr("mr_kv_info").format(len(section.data))
                color = type_colors["kv"]
            else:
                type_text = tr("mr_type_raw")
                detail = tr("mr_raw_info").format(len(section.lines))
                color = type_colors["raw"]

            type_item = QTableWidgetItem(type_text)
            detail_item = QTableWidgetItem(detail)

            for item in (name_item, type_item, detail_item):
                item.setBackground(QBrush(color))

            table.setItem(row, 1, type_item)
            table.setItem(row, 2, detail_item)

        layout.addWidget(table, 1)


# ── Main MemReport Widget ─────────────────────────────────────────

class MemReportWidget(QWidget):
    status_message = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._reports: list[MemReport] = []
        self._json_paths: dict[str, str] = {}  # filepath -> json_path
        self._setup_ui()
        i18n.language_changed.connect(self._retranslate)
        theme.theme_changed.connect(self._retheme)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        # ── Top toolbar ──
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self._btn_import = QPushButton(tr("mr_import"))
        self._btn_import.clicked.connect(self._import_files)

        self._btn_import_json = QPushButton(tr("mr_import_json"))
        self._btn_import_json.setProperty("class", "secondary")
        self._btn_import_json.clicked.connect(self._import_json_files)

        self._btn_export_json = QPushButton(tr("mr_export_json"))
        self._btn_export_json.clicked.connect(self._export_json)
        self._btn_export_json.setEnabled(False)

        self._btn_clear = QPushButton(tr("mr_clear"))
        self._btn_clear.setProperty("class", "secondary")
        self._btn_clear.clicked.connect(self._clear_all)
        self._btn_clear.setEnabled(False)

        self._file_combo = QComboBox()
        self._file_combo.setMinimumWidth(300)
        self._file_combo.currentIndexChanged.connect(self._on_file_changed)

        self._info_label = QLabel()
        self._info_label.setStyleSheet(f"color: {theme.c('text_2')}; font-size: 12px;")

        toolbar.addWidget(self._btn_import)
        toolbar.addWidget(self._btn_import_json)
        toolbar.addWidget(self._btn_export_json)
        toolbar.addWidget(self._btn_clear)
        toolbar.addWidget(self._file_combo, 1)
        toolbar.addWidget(self._info_label)
        layout.addLayout(toolbar)

        # ── Main splitter: section tree | content ──
        self._splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: section tree
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(4)

        self._section_label = QLabel(tr("mr_sections"))
        self._section_label.setStyleSheet(f"font-weight: bold; font-size: 13px; padding: 4px; color: {theme.c('accent')};")
        left_layout.addWidget(self._section_label)

        self._section_tree = QTreeWidget()
        self._section_tree.setHeaderHidden(True)
        self._section_tree.setIndentation(16)
        self._apply_section_tree_style()
        self._section_tree.currentItemChanged.connect(self._on_section_changed)
        left_layout.addWidget(self._section_tree, 1)

        # Right: content stack
        self._content_stack = QStackedWidget()

        # Empty placeholder
        empty = QLabel(tr("mr_empty_hint"))
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setStyleSheet(f"font-size: 15px; color: {theme.c('text_3')};")
        self._content_stack.addWidget(empty)

        self._splitter.addWidget(left_panel)
        self._splitter.addWidget(self._content_stack)
        self._splitter.setSizes([220, 780])

        layout.addWidget(self._splitter, 1)

    # ── Import files ────────────────────────────────────────────────

    def _import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("mr_import_title"),
            "",
            tr("mr_file_filter"),
        )
        if not paths:
            return

        for path in paths:
            # Skip if already loaded
            if any(r.filepath == path for r in self._reports):
                continue

            # Check cache first
            cache_path = get_cached_json_path(path)
            if is_cache_valid(path, cache_path):
                try:
                    report = import_json(cache_path)
                    self._reports.append(report)
                    self._json_paths[path] = cache_path
                    self._file_combo.addItem(report.filename, report.filepath)
                    continue
                except Exception:
                    pass  # Fall through to parse

            # Parse and save to cache
            report = parse_memreport(path)
            cache_path = get_cached_json_path(path)
            try:
                export_json(report, cache_path)
            except OSError:
                pass
            self._reports.append(report)
            self._json_paths[path] = cache_path
            self._file_combo.addItem(report.filename, report.filepath)

        self._update_buttons()

        if self._file_combo.count() > 0 and self._file_combo.currentIndex() < 0:
            self._file_combo.setCurrentIndex(0)

        count = len(self._reports)
        self.status_message.emit(tr("mr_loaded").format(count))
        self._info_label.setText(tr("mr_loaded").format(count))

    def _import_json_files(self):
        """Import pre-parsed JSON files directly (from cache or manual export)."""
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("mr_import_json_title"),
            get_cache_dir(),
            tr("mr_json_filter"),
        )
        if not paths:
            return

        for path in paths:
            try:
                report = import_json(path)
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Failed to load JSON: {e}")
                continue

            if any(r.filepath == report.filepath for r in self._reports):
                continue

            self._reports.append(report)
            self._json_paths[report.filepath] = path
            self._file_combo.addItem(report.filename, report.filepath)

        self._update_buttons()

        if self._file_combo.count() > 0 and self._file_combo.currentIndex() < 0:
            self._file_combo.setCurrentIndex(0)

        count = len(self._reports)
        self.status_message.emit(tr("mr_loaded").format(count))
        self._info_label.setText(tr("mr_loaded").format(count))

    def _export_json(self):
        """Export current report to a user-chosen JSON path."""
        idx = self._file_combo.currentIndex()
        if idx < 0 or idx >= len(self._reports):
            return

        report = self._reports[idx]
        default_name = os.path.splitext(report.filename)[0] + ".json"
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("mr_export_json_title"),
            default_name,
            tr("mr_json_filter"),
        )
        if path:
            export_json(report, path)
            self.status_message.emit(tr("mr_json_exported").format(path))

    def _clear_all(self):
        self._reports.clear()
        self._json_paths.clear()
        self._file_combo.clear()
        self._section_tree.clear()
        # Remove all widgets except the empty placeholder
        while self._content_stack.count() > 1:
            w = self._content_stack.widget(self._content_stack.count() - 1)
            self._content_stack.removeWidget(w)
            w.deleteLater()
        self._content_stack.setCurrentIndex(0)
        self._btn_clear.setEnabled(False)
        self._btn_export_json.setEnabled(False)
        self._info_label.setText("")
        self.status_message.emit(tr("status_ready"))

    def _update_buttons(self):
        has_reports = bool(self._reports)
        self._btn_clear.setEnabled(has_reports)
        self._btn_export_json.setEnabled(has_reports)

    # ── File selection ──────────────────────────────────────────────

    def _on_file_changed(self, index: int):
        if index < 0 or index >= len(self._reports):
            return
        report = self._reports[index]
        self._populate_section_tree(report)

    def _populate_section_tree(self, report: MemReport):
        self._section_tree.clear()

        # Overview item
        overview_item = QTreeWidgetItem(["\U0001F4CA " + tr("mr_overview")])
        overview_item.setData(0, Qt.ItemDataRole.UserRole, ("overview", report))
        self._section_tree.addTopLevelItem(overview_item)

        # Section type icons
        type_icons = {
            TableSection: "\U0001F4CB",    # clipboard
            KeyValueSection: "\U0001F511", # key
            RawSection: "\U0001F4C4",      # page
        }

        for section in report.sections:
            icon = type_icons.get(type(section), "\U0001F4C4")
            item = QTreeWidgetItem([f"{icon} {section.name}"])
            item.setData(0, Qt.ItemDataRole.UserRole, ("section", section))
            self._section_tree.addTopLevelItem(item)

        # Comparison item (if 2+ reports loaded)
        if len(self._reports) >= 2:
            compare_item = QTreeWidgetItem(["\U0001F4CA " + tr("cmp_node")])
            compare_item.setData(0, Qt.ItemDataRole.UserRole, ("compare", self._reports))
            font = compare_item.font(0)
            font.setBold(True)
            compare_item.setFont(0, font)
            compare_item.setForeground(0, QBrush(QColor(theme.c("orange"))))
            self._section_tree.addTopLevelItem(compare_item)

        self._section_tree.expandAll()

        # Select overview by default
        if self._section_tree.topLevelItemCount() > 0:
            self._section_tree.setCurrentItem(self._section_tree.topLevelItem(0))

    # ── Section display ─────────────────────────────────────────────

    def _on_section_changed(self, current: QTreeWidgetItem, previous):
        if current is None:
            return

        data = current.data(0, Qt.ItemDataRole.UserRole)
        if data is None:
            return

        kind, obj = data

        # Remove previous content (keep placeholder at index 0)
        while self._content_stack.count() > 1:
            w = self._content_stack.widget(self._content_stack.count() - 1)
            self._content_stack.removeWidget(w)
            w.deleteLater()

        if kind == "overview":
            widget = SummaryView(obj)
        elif kind == "compare":
            widget = CompareView(obj)
        elif kind == "section":
            section = obj
            if isinstance(section, TableSection):
                widget = TableView(section)
            elif isinstance(section, KeyValueSection):
                widget = KVView(section)
            else:
                widget = RawView(section)
        else:
            return

        self._content_stack.addWidget(widget)
        self._content_stack.setCurrentWidget(widget)

    # ── Theme ──────────────────────────────────────────────────────

    def _apply_section_tree_style(self):
        self._section_tree.setStyleSheet(
            f"QTreeWidget {{ font-size: 13px; background-color: {theme.c('bg_base')}; "
            f"color: {theme.c('text_1')}; border: 1px solid {theme.c('border')}; }}"
        )

    def _retheme(self, name: str):
        self._apply_section_tree_style()
        self._section_label.setStyleSheet(
            f"font-weight: bold; font-size: 13px; padding: 4px; color: {theme.c('accent')};"
        )
        self._info_label.setStyleSheet(f"color: {theme.c('text_2')}; font-size: 12px;")
        # Refresh the current section view
        current = self._section_tree.currentItem()
        if current:
            self._on_section_changed(current, None)

    # ── i18n ────────────────────────────────────────────────────────

    def _retranslate(self):
        self._btn_import.setText(tr("mr_import"))
        self._btn_import_json.setText(tr("mr_import_json"))
        self._btn_export_json.setText(tr("mr_export_json"))
        self._btn_clear.setText(tr("mr_clear"))
