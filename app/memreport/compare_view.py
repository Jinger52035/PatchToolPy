"""Multi-report comparison view for MemReport.

Focuses on overall summary and chart-based comparison across reports.
Individual per-key deltas are NOT shown here — each report's section
views handle their own data display.
"""

import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..theme import theme
from .chart_widgets import (
    BAR_PALETTE,
    CompareBarChart,
    CompareLineChart,
    _extract_numeric,
)
from .memreport_parser import KeyValueSection, MemReport, TableSection


# ── Helpers ──────────────────────────────────────────────────────

# Sections whose FULL content is shown in overview (small, important sections)
_OVERVIEW_SECTIONS = {
    "platform memory stats",
    "rendertargets summary",
}

# For large sections, only pick entries matching these patterns
_OVERVIEW_KEY_PATTERNS = [
    re.compile(r"^process (physical|virtual) memory", re.IGNORECASE),
    re.compile(r"^(physical|virtual) memory$", re.IGNORECASE),
    re.compile(r"^total\b", re.IGNORECASE),
    re.compile(r"^(used|peak|free)\b", re.IGNORECASE),
]

_MAX_OVERVIEW_ITEMS = 20


def _collect_overview_metrics(report: MemReport) -> dict[str, str]:
    """Extract key overview metrics from a report's KV sections.

    For small well-known sections, include everything.
    For large sections, only include entries matching top-level patterns.
    """
    metrics: dict[str, str] = {}

    for section in report.sections:
        if not isinstance(section, KeyValueSection):
            continue

        section_lower = section.name.lower()
        include_all = section_lower in _OVERVIEW_SECTIONS

        for key, val in section.data.items():
            num = _extract_numeric(val)
            if num is None:
                continue

            if include_all:
                metrics[f"{section.name} / {key}"] = val
            else:
                for pat in _OVERVIEW_KEY_PATTERNS:
                    if pat.match(key):
                        metrics[f"{section.name} / {key}"] = val
                        break

    # Keep only top N by absolute value
    if len(metrics) > _MAX_OVERVIEW_ITEMS:
        ranked = sorted(
            metrics.items(),
            key=lambda kv: abs(_extract_numeric(kv[1]) or 0),
            reverse=True,
        )
        metrics = dict(ranked[:_MAX_OVERVIEW_ITEMS])

    return metrics


# ── Overview summary table ───────────────────────────────────────


class _OverviewTable(QWidget):
    """Compact table showing key metrics for each loaded report."""

    def __init__(self, reports: list[MemReport], parent=None):
        super().__init__(parent)
        self._build(reports)

    def _build(self, reports: list[MemReport]):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        label = QLabel(tr("cmp_overview_summary"))
        label.setStyleSheet(
            f"font-weight: bold; font-size: 14px; color: {theme.c('accent')}; padding: 2px 0;"
        )
        layout.addWidget(label)

        # Collect all metrics for all reports
        all_metrics: list[dict[str, str]] = []
        all_keys: list[str] = []
        seen_keys: set[str] = set()

        for report in reports:
            m = _collect_overview_metrics(report)
            all_metrics.append(m)
            for k in m:
                if k not in seen_keys:
                    all_keys.append(k)
                    seen_keys.add(k)

        if not all_keys:
            hint = QLabel(tr("cmp_no_summary"))
            hint.setStyleSheet(f"color: {theme.c('text_3')}; font-size: 13px;")
            layout.addWidget(hint)
            return

        # Build table: rows = metrics, columns = reports
        num_rows = len(all_keys)
        num_cols = 1 + len(reports)  # metric name + one column per report
        headers = [tr("cmp_col_metric")] + [r.filename[:30] for r in reports]

        table = QTableWidget(num_rows, num_cols)
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setStyleSheet(
            f"QTableWidget {{ font-size: 13px; background-color: {theme.c('bg_base')}; "
            f"color: {theme.c('text_1')}; }}"
        )

        bold = QFont()
        bold.setBold(True)
        green = QColor(theme.c("green"))
        red = QColor(theme.c("red"))

        for row_idx, key in enumerate(all_keys):
            key_item = QTableWidgetItem(key)
            key_item.setFont(bold)
            table.setItem(row_idx, 0, key_item)

            prev_val: float | None = None
            for col_idx, metrics in enumerate(all_metrics):
                val_text = metrics.get(key, "-")
                item = QTableWidgetItem(val_text)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )

                # Color code: compare to previous report
                num = _extract_numeric(val_text)
                if num is not None and prev_val is not None:
                    delta = num - prev_val
                    if delta > 0.01:
                        item.setForeground(QBrush(red))
                    elif delta < -0.01:
                        item.setForeground(QBrush(green))
                prev_val = num

                table.setItem(row_idx, 1 + col_idx, item)

        h = table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, num_cols):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)

        # Limit table height to avoid taking up too much space
        row_height = 28
        max_visible = min(num_rows, 12)
        table.setMaximumHeight(36 + max_visible * row_height)

        layout.addWidget(table)


# ── Main comparison view ─────────────────────────────────────────


class CompareView(QWidget):
    """Multi-report comparison: overview summary + section charts."""

    def __init__(self, reports: list[MemReport], parent=None):
        super().__init__(parent)
        self._reports = reports
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Header
        title = QLabel(tr("cmp_title"))
        title.setStyleSheet(
            f"font-size: 16px; font-weight: bold; color: {theme.c('accent')};"
        )
        layout.addWidget(title)

        # Report list
        names = ", ".join(r.filename for r in self._reports)
        info = QLabel(tr("cmp_info").format(len(self._reports)) + f"  —  {names}")
        info.setStyleSheet(f"font-size: 12px; color: {theme.c('text_2')};")
        info.setWordWrap(True)
        layout.addWidget(info)

        # ── Scrollable content area ──
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        content = QWidget()
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(12)

        # 1) Overview summary table
        overview = _OverviewTable(self._reports)
        self._content_layout.addWidget(overview)

        # 2) Section chart selector
        selector_row = QHBoxLayout()
        selector_row.setSpacing(8)

        selector_row.addWidget(QLabel(tr("cmp_section")))
        self._section_combo = QComboBox()
        self._section_combo.setMinimumWidth(300)
        selector_row.addWidget(self._section_combo, 1)

        selector_row.addWidget(QLabel(tr("cmp_chart_type")))
        self._chart_combo = QComboBox()
        self._chart_combo.addItem(tr("cmp_chart_bar"), "bar")
        self._chart_combo.addItem(tr("cmp_chart_line"), "line")
        selector_row.addWidget(self._chart_combo)

        self._content_layout.addLayout(selector_row)

        # 3) Chart area
        self._chart_container = QWidget()
        self._chart_layout = QVBoxLayout(self._chart_container)
        self._chart_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.addWidget(self._chart_container, 1)

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        # Populate sections & connect signals
        self._populate_sections()
        self._section_combo.currentIndexChanged.connect(self._on_section_changed)
        self._chart_combo.currentIndexChanged.connect(self._on_section_changed)

        # Show first section chart if available
        if self._section_combo.count() > 0:
            self._on_section_changed()

    # ── Section list ──────────────────────────────────────────────

    def _populate_sections(self):
        if not self._reports:
            return

        min_count = min(2, len(self._reports))

        # KV sections common to multiple reports
        kv_counts: dict[str, int] = {}
        for report in self._reports:
            seen: set[str] = set()
            for section in report.sections:
                if isinstance(section, KeyValueSection) and section.name not in seen:
                    kv_counts[section.name] = kv_counts.get(section.name, 0) + 1
                    seen.add(section.name)

        for name in sorted(kv_counts):
            if kv_counts[name] >= min_count:
                self._section_combo.addItem(f"\U0001F511 {name}", ("kv", name))

        # Table sections common to multiple reports
        tbl_counts: dict[str, int] = {}
        for report in self._reports:
            seen2: set[str] = set()
            for section in report.sections:
                if isinstance(section, TableSection) and section.name not in seen2:
                    tbl_counts[section.name] = tbl_counts.get(section.name, 0) + 1
                    seen2.add(section.name)

        for name in sorted(tbl_counts):
            if tbl_counts[name] >= min_count:
                self._section_combo.addItem(f"\U0001F4CB {name}", ("table", name))

    # ── Chart rendering ──────────────────────────────────────────

    def _on_section_changed(self, _index=None):
        data = self._section_combo.currentData()
        if data is None:
            return

        section_type, section_name = data
        chart_type = self._chart_combo.currentData() or "bar"

        # Clear previous chart
        self._clear_layout(self._chart_layout)

        if section_type == "kv":
            self._show_kv_chart(section_name, chart_type)
        elif section_type == "table":
            self._show_table_chart(section_name, chart_type)

    def _show_kv_chart(self, section_name: str, chart_type: str):
        """Show comparison chart for a KV section across reports."""
        report_sections: list[tuple[str, dict[str, str]]] = []
        for report in self._reports:
            section = report.get_section(section_name)
            if isinstance(section, KeyValueSection):
                report_sections.append((report.filename, section.data))

        if len(report_sections) < 2:
            return

        if chart_type == "line":
            # Pick top 10 keys by max value
            all_keys: dict[str, float] = {}
            for _, kv_data in report_sections:
                for key, val in kv_data.items():
                    num = _extract_numeric(val)
                    if num is not None:
                        all_keys[key] = max(all_keys.get(key, 0), num)
            top_keys = sorted(all_keys, key=lambda k: all_keys[k], reverse=True)[:10]
            chart = CompareLineChart(report_sections, top_keys)
        else:
            chart = CompareBarChart(report_sections)

        self._chart_layout.addWidget(chart)

    def _show_table_chart(self, section_name: str, chart_type: str):
        """Show comparison chart for a Table section — compare numeric column sums."""
        report_sections: list[tuple[str, TableSection]] = []
        for report in self._reports:
            section = report.get_section(section_name)
            if isinstance(section, TableSection):
                report_sections.append((report.filename, section))

        if len(report_sections) < 2:
            return

        # Detect numeric columns from first report
        ref = report_sections[0][1]
        numeric_cols: list[int] = []
        for col_idx in range(len(ref.headers)):
            sample_count = 0
            numeric_count = 0
            for row in ref.rows[:20]:
                if col_idx < len(row) and row[col_idx].strip():
                    sample_count += 1
                    if _extract_numeric(row[col_idx]) is not None:
                        numeric_count += 1
            if sample_count > 0 and numeric_count / sample_count > 0.5:
                numeric_cols.append(col_idx)

        if not numeric_cols:
            hint = QLabel(tr("cmp_no_numeric"))
            hint.setStyleSheet(f"color: {theme.c('text_3')}; font-size: 13px;")
            self._chart_layout.addWidget(hint)
            return

        # Build comparison data: SUM of each numeric column per report
        kv_pairs: list[tuple[str, dict[str, str]]] = []
        for name, section in report_sections:
            kv: dict[str, str] = {}
            for col_idx in numeric_cols:
                col_sum = 0.0
                for row in section.rows:
                    if col_idx < len(row):
                        val = _extract_numeric(row[col_idx])
                        if val is not None:
                            col_sum += val
                kv[f"SUM({ref.headers[col_idx]})"] = f"{col_sum:.2f}"
            kv_pairs.append((name, kv))

        # Row count comparison info
        row_info = "  |  ".join(
            f"{name[:20]}: {len(sec.rows)} rows"
            for name, sec in report_sections
        )
        info_label = QLabel(row_info)
        info_label.setStyleSheet(f"font-size: 12px; color: {theme.c('text_2')};")
        self._chart_layout.addWidget(info_label)

        if chart_type == "line":
            top_keys = [f"SUM({ref.headers[c]})" for c in numeric_cols[:10]]
            chart = CompareLineChart(kv_pairs, top_keys)
        else:
            chart = CompareBarChart(kv_pairs, top_n=len(numeric_cols))

        self._chart_layout.addWidget(chart)

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
