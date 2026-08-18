"""Matplotlib-based chart widgets for MemReport visualization.

All charts are theme-aware and update when the application theme changes.
"""

import re

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib
import matplotlib.ticker as mticker

from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..theme import theme

matplotlib.use("QtAgg")

# ── Helpers ──────────────────────────────────────────────────────

_MB_PATTERN = re.compile(r"^([-\d.,]+)\s*MB", re.IGNORECASE)
_NUM_PATTERN = re.compile(r"^[-\d.,]+$")


def _extract_numeric(text: str) -> float | None:
    """Try to extract a numeric value from text (supports '1,234.56 MB' etc.)."""
    text = text.strip()
    m = _MB_PATTERN.match(text)
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            pass
    cleaned = text.replace(",", "")
    try:
        return float(cleaned)
    except (ValueError, OverflowError):
        return None


def _theme_colors() -> dict:
    """Return Matplotlib-compatible semantic colors from the current theme."""
    return {
        "bg": theme.c("chart_bg"),
        "grid": theme.c("chart_grid"),
        "text": theme.c("text_1"),
        "text2": theme.c("text_2"),
        "accent": theme.c("accent"),
        "font": "Segoe UI",
    }


def _series_colors() -> list[str]:
    """Return the current theme's ordered chart series palette."""
    return theme.series()


def _apply_theme(fig: Figure, ax, colors: dict):
    """Apply theme colors and UI typography to a figure and axes."""
    matplotlib.rcParams["font.family"] = colors["font"]
    fig.patch.set_facecolor(colors["bg"])
    ax.set_facecolor(colors["bg"])
    ax.tick_params(colors=colors["text2"], labelsize=9)
    ax.set_axisbelow(True)
    ax.grid(True, axis="x", color=colors["grid"], linewidth=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["bottom"].set_color(colors["grid"])
    ax.spines["left"].set_color(colors["grid"])
    for text in (ax.xaxis.label, ax.yaxis.label, ax.title):
        text.set_fontfamily(colors["font"])
    ax.xaxis.label.set_color(colors["text2"])
    ax.yaxis.label.set_color(colors["text2"])
    ax.title.set_color(colors["text"])


class _ThemeChart(QWidget):
    """Chart base that redraws existing data and controls on theme changes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        theme.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _name: str):
        self._refresh()


# ── KV Section Bar Chart ────────────────────────────────────────


class KVBarChart(_ThemeChart):
    """Horizontal bar chart for KeyValueSection data with numeric values."""

    def __init__(self, section, top_n: int = 20, parent=None):
        super().__init__(parent)
        self._section = section
        self._top_n = top_n
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # Controls
        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)
        ctrl.addWidget(QLabel(tr("mr_chart_top_n")))
        self._spin = QSpinBox()
        self._spin.setRange(5, 100)
        self._spin.setValue(self._top_n)
        self._spin.valueChanged.connect(self._refresh)
        ctrl.addWidget(self._spin)
        ctrl.addStretch()
        layout.addLayout(ctrl)

        # Canvas
        self._fig = Figure(figsize=(8, 5), dpi=100)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._canvas, 1)

        self._refresh()

    def _refresh(self):
        top_n = self._spin.value()
        self._fig.clear()
        colors = _theme_colors()
        ax = self._fig.add_subplot(111)
        _apply_theme(self._fig, ax, colors)

        # Extract numeric entries
        entries = []
        unit = ""
        for key, val in self._section.data.items():
            num = _extract_numeric(val)
            if num is not None and num > 0:
                entries.append((key, num))
                if not unit and _MB_PATTERN.match(val.strip()):
                    unit = "MB"

        if not entries:
            ax.text(0.5, 0.5, tr("mr_chart_no_numeric_data"), ha="center", va="center",
                    color=colors["text2"], fontsize=14, transform=ax.transAxes)
            self._canvas.draw()
            return

        # Sort by value descending, take top N
        entries.sort(key=lambda x: x[1], reverse=True)
        entries = entries[:top_n]
        entries.reverse()  # bottom-up for horizontal bar

        labels = [e[0] for e in entries]
        values = [e[1] for e in entries]

        # Truncate long labels
        labels = [l[:40] + "..." if len(l) > 40 else l for l in labels]

        bars = ax.barh(range(len(labels)), values, color=colors["accent"], height=0.7, edgecolor="none")
        ax.set_yticks(range(len(labels)))
        ax.set_yticklabels(labels, fontsize=8, color=colors["text2"])
        if unit:
            ax.set_xlabel(unit, fontsize=10)
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.1f}"))

        # Value labels on bars
        max_val = max(values) if values else 1
        for bar, val in zip(bars, values):
            ax.text(bar.get_width() + max_val * 0.01, bar.get_y() + bar.get_height() / 2,
                    f"{val:,.2f}", va="center", fontsize=7, color=colors["text2"])

        self._fig.tight_layout()
        self._canvas.draw()


# ── Table Top-N Bar Chart ────────────────────────────────────────


class TableBarChart(_ThemeChart):
    """Bar chart showing top-N values from a selected numeric column in a TableSection."""

    def __init__(self, section, parent=None):
        super().__init__(parent)
        self._section = section
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # Controls: column selector + top N
        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)

        ctrl.addWidget(QLabel(tr("mr_chart_column")))
        self._col_combo = QComboBox()
        self._col_combo.setMinimumWidth(150)
        ctrl.addWidget(self._col_combo)

        ctrl.addWidget(QLabel(tr("mr_chart_top_n")))
        self._spin = QSpinBox()
        self._spin.setRange(5, 100)
        self._spin.setValue(20)
        ctrl.addWidget(self._spin)

        ctrl.addStretch()
        layout.addLayout(ctrl)

        # Canvas
        self._fig = Figure(figsize=(8, 5), dpi=100)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._canvas, 1)

        # Find numeric columns
        self._numeric_cols: list[int] = []
        for col_idx, header in enumerate(self._section.headers):
            sample_count = 0
            numeric_count = 0
            for row in self._section.rows[:30]:
                if col_idx < len(row) and row[col_idx].strip():
                    sample_count += 1
                    if _extract_numeric(row[col_idx]) is not None:
                        numeric_count += 1
            if sample_count > 0 and numeric_count / sample_count > 0.5:
                self._numeric_cols.append(col_idx)

        for col_idx in self._numeric_cols:
            self._col_combo.addItem(self._section.headers[col_idx], col_idx)

        self._col_combo.currentIndexChanged.connect(self._refresh)
        self._spin.valueChanged.connect(self._refresh)

        if self._numeric_cols:
            self._refresh()
        else:
            self._show_no_data()

    def _show_no_data(self):
        self._fig.clear()
        colors = _theme_colors()
        ax = self._fig.add_subplot(111)
        _apply_theme(self._fig, ax, colors)
        ax.text(0.5, 0.5, tr("mr_chart_no_numeric_columns"), ha="center", va="center",
                color=colors["text2"], fontsize=14, transform=ax.transAxes)
        self._canvas.draw()

    def _refresh(self):
        col_idx = self._col_combo.currentData()
        if col_idx is None:
            return

        top_n = self._spin.value()
        self._fig.clear()
        colors = _theme_colors()
        ax = self._fig.add_subplot(111)
        _apply_theme(self._fig, ax, colors)

        # Find a label column (first non-numeric, typically a name)
        label_col = 0
        for i, h in enumerate(self._section.headers):
            if i not in self._numeric_cols:
                label_col = i
                break

        # Extract data
        entries = []
        for row in self._section.rows:
            if col_idx < len(row):
                val = _extract_numeric(row[col_idx])
                if val is not None and val > 0:
                    label = row[label_col] if label_col < len(row) else ""
                    entries.append((label, val))

        if not entries:
            ax.text(0.5, 0.5, tr("mr_chart_no_data"), ha="center", va="center",
                    color=colors["text2"], fontsize=14, transform=ax.transAxes)
            self._canvas.draw()
            return

        entries.sort(key=lambda x: x[1], reverse=True)
        entries = entries[:top_n]
        entries.reverse()

        labels = [e[0][:35] + "..." if len(e[0]) > 35 else e[0] for e in entries]
        values = [e[1] for e in entries]

        bars = ax.barh(range(len(labels)), values, color=colors["accent"], height=0.7, edgecolor="none")
        ax.set_yticks(range(len(labels)))
        ax.set_yticklabels(labels, fontsize=7, color=colors["text2"])
        ax.set_xlabel(self._section.headers[col_idx], fontsize=10)
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.1f}"))

        max_val = max(values) if values else 1
        for bar, val in zip(bars, values):
            ax.text(bar.get_width() + max_val * 0.01, bar.get_y() + bar.get_height() / 2,
                    f"{val:,.2f}", va="center", fontsize=7, color=colors["text2"])

        self._fig.tight_layout()
        self._canvas.draw()


# ── Memory Pie Chart ─────────────────────────────────────────────


class MemoryPieChart(_ThemeChart):
    """Pie chart for memory breakdown from a KeyValueSection."""

    def __init__(self, section, parent=None):
        super().__init__(parent)
        self._section = section
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._fig = Figure(figsize=(6, 5), dpi=100)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._canvas, 1)

        self._refresh()

    def _refresh(self):
        self._fig.clear()
        colors = _theme_colors()
        ax = self._fig.add_subplot(111)
        _apply_theme(self._fig, ax, colors)
        ax.grid(False)
        ax.set_axis_off()

        entries = []
        for key, val in self._section.data.items():
            num = _extract_numeric(val)
            if num is not None and num > 0:
                entries.append((key, num))

        if not entries:
            ax.text(0.5, 0.5, tr("mr_chart_no_numeric_data"), ha="center", va="center",
                    color=colors["text2"], fontsize=14, transform=ax.transAxes)
            self._canvas.draw()
            return

        entries.sort(key=lambda x: x[1], reverse=True)

        # Group small entries into "Other"
        total = sum(v for _, v in entries)
        threshold = total * 0.02
        main_entries = [(k, v) for k, v in entries if v >= threshold]
        other_val = sum(v for _, v in entries if v < threshold)
        if other_val > 0:
            main_entries.append((tr("mr_chart_other"), other_val))

        labels = [e[0][:25] for e in main_entries]
        values = [e[1] for e in main_entries]
        series = _series_colors()
        palette = [series[i % len(series)] for i in range(len(values))]

        wedges, texts, autotexts = ax.pie(
            values, labels=None, autopct="%1.1f%%",
            colors=palette[:len(values)],
            pctdistance=0.8,
            startangle=90,
        )
        for t in autotexts:
            t.set_fontsize(7)
            t.set_color(colors["text"])

        ax.legend(
            wedges, [f"{l} ({v:,.1f})" for l, v in zip(labels, values)],
            loc="center left", bbox_to_anchor=(1.0, 0.5),
            fontsize=7, frameon=False,
            labelcolor=colors["text2"],
        )

        self._fig.tight_layout()
        self._canvas.draw()


# ── Comparison Grouped Bar Chart ─────────────────────────────────


class CompareBarChart(_ThemeChart):
    """Grouped bar chart comparing the same KV section across multiple reports."""

    def __init__(self, report_sections: list[tuple[str, dict[str, str]]], top_n: int = 15, parent=None):
        """
        Args:
            report_sections: list of (report_name, kv_data_dict) tuples.
            top_n: number of top entries to show.
        """
        super().__init__(parent)
        self._report_sections = report_sections
        self._top_n = top_n
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)
        ctrl.addWidget(QLabel(tr("mr_chart_top_n")))
        self._spin = QSpinBox()
        self._spin.setRange(5, 50)
        self._spin.setValue(self._top_n)
        self._spin.valueChanged.connect(self._refresh)
        ctrl.addWidget(self._spin)
        ctrl.addStretch()
        layout.addLayout(ctrl)

        self._fig = Figure(figsize=(10, 6), dpi=100)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._canvas, 1)

        self._refresh()

    def _refresh(self):
        import numpy as np

        top_n = self._spin.value()
        self._fig.clear()
        colors = _theme_colors()
        ax = self._fig.add_subplot(111)
        _apply_theme(self._fig, ax, colors)

        if not self._report_sections:
            ax.text(0.5, 0.5, tr("mr_chart_no_data"), ha="center", va="center",
                    color=colors["text2"], fontsize=14, transform=ax.transAxes)
            self._canvas.draw()
            return

        # Collect all keys and their values across reports
        all_keys: dict[str, list[float]] = {}
        num_reports = len(self._report_sections)

        for _, kv_data in self._report_sections:
            for key, val in kv_data.items():
                num = _extract_numeric(val)
                if num is not None and num > 0:
                    if key not in all_keys:
                        all_keys[key] = [0.0] * num_reports

        for i, (_, kv_data) in enumerate(self._report_sections):
            for key in all_keys:
                val = kv_data.get(key, "0")
                num = _extract_numeric(val)
                all_keys[key][i] = num if num is not None else 0.0

        if not all_keys:
            ax.text(0.5, 0.5, tr("mr_chart_no_numeric_data"), ha="center", va="center",
                    color=colors["text2"], fontsize=14, transform=ax.transAxes)
            self._canvas.draw()
            return

        # Sort by max value across reports, take top N
        sorted_keys = sorted(all_keys.keys(), key=lambda k: max(all_keys[k]), reverse=True)
        sorted_keys = sorted_keys[:top_n]
        sorted_keys.reverse()  # bottom-up for horizontal bar

        y = np.arange(len(sorted_keys))
        bar_height = 0.8 / num_reports
        series = _series_colors()

        for i, (name, _) in enumerate(self._report_sections):
            values = [all_keys[k][i] for k in sorted_keys]
            color = series[i % len(series)]
            ax.barh(y + i * bar_height - 0.4 + bar_height / 2, values,
                    height=bar_height, label=name[:30], color=color, edgecolor="none")

        ax.set_yticks(y)
        ax.set_yticklabels([k[:35] + "..." if len(k) > 35 else k for k in sorted_keys],
                           fontsize=7, color=colors["text2"])
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.1f}"))

        ax.legend(fontsize=8, frameon=False, labelcolor=colors["text2"],
                  loc="lower right")

        self._fig.tight_layout()
        self._canvas.draw()


# ── Comparison Line Chart ────────────────────────────────────────


class CompareLineChart(_ThemeChart):
    """Line chart showing trends of selected keys across multiple reports."""

    def __init__(self, report_sections: list[tuple[str, dict[str, str]]], keys: list[str], parent=None):
        """
        Args:
            report_sections: list of (report_name, kv_data_dict).
            keys: list of keys to plot as separate lines.
        """
        super().__init__(parent)
        self._report_sections = report_sections
        self._keys = keys
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._fig = Figure(figsize=(10, 5), dpi=100)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._canvas, 1)

        self._refresh()

    def _refresh(self):
        self._fig.clear()
        colors = _theme_colors()
        ax = self._fig.add_subplot(111)
        _apply_theme(self._fig, ax, colors)

        report_names = [name[:20] for name, _ in self._report_sections]
        x = list(range(len(report_names)))
        series = _series_colors()

        for i, key in enumerate(self._keys):
            values = []
            for _, kv_data in self._report_sections:
                val = kv_data.get(key, "0")
                num = _extract_numeric(val)
                values.append(num if num is not None else 0.0)

            color = series[i % len(series)]
            ax.plot(x, values, marker="o", label=key[:30], color=color, linewidth=2, markersize=6)

        ax.set_xticks(x)
        ax.set_xticklabels(report_names, fontsize=8, color=colors["text2"], rotation=15, ha="right")
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:,.1f}"))
        ax.grid(True, alpha=0.2, color=colors["grid"])
        ax.legend(fontsize=7, frameon=False, labelcolor=colors["text2"],
                  loc="upper left", bbox_to_anchor=(1.0, 1.0))

        self._fig.tight_layout()
        self._canvas.draw()
