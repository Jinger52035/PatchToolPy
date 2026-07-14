"""
gui/diff_stats_dialog.py

Diff statistics visualisation dialog for folder comparison results.

Layout:
  ┌─────────────────────────────────────────────────────────────────────┐
  │  [概览卡片: 总计 / 差异 / 仅左 / 仅右 / 相同 / 大小变化]             │
  ├─────────────────────────────────────────────────────────────────────┤
  │  Section 类型频率 (全量)    │  Detail 字段名频率 (全量)               │
  │  [横向条形图]               │  [横向条形图]                           │
  └─────────────────────────────────────────────────────────────────────┘
"""

from __future__ import annotations

import re
from collections import Counter
from typing import List, Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QSplitter,
    QLabel, QFrame, QScrollArea, QWidget, QSizePolicy,
)
from PyQt6.QtGui import QColor, QPainter, QPen, QBrush, QPolygonF
from PyQt6.QtCore import Qt, QRect, QPointF

from app.theme import theme


def _color(token: str) -> QColor:
    return theme.qcolor(token)


# ── helpers ───────────────────────────────────────────────────────────

def _fmt_size(n: int) -> str:
    if n == 0:
        return "—"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.2f} MB"


def _fmt_delta(delta: int) -> str:
    sign = "+" if delta > 0 else ""
    return (sign + _fmt_size(abs(delta))) if delta != 0 else "±0"


def _parse_summary(summary: str) -> List[tuple]:
    """Parse 'Props #1 Mesh (3: Health, MaxHealth) | ExtraData #1 (1)' etc."""
    if not summary or summary in ("(binary only)", "(parse error)"):
        return []
    result = []
    for part in summary.split("  |  "):
        part = part.strip()
        m = re.match(r'^(.+?)\s*\((\d+)(?::\s*(.*))?\)\s*$', part)
        if m:
            result.append((m.group(1).strip(), m.group(2), m.group(3) or ""))
        else:
            result.append((part, "", ""))
    return result


def _extract_field_names(detail: str) -> List[str]:
    names = []
    for token in detail.split(","):
        token = token.strip()
        if token.startswith("(") or token.startswith("…") or not token:
            continue
        token = re.sub(r'\s*….*$', '', token).strip()
        if token:
            names.append(token)
    return names


def _build_counters(diff_entries) -> tuple[Counter, Counter]:
    """Return (section_counter, field_counter) from diff entries.

    Counts total occurrences across all files — if a section or field
    appears N times in one file, it contributes N to the counter.
    """
    section_counter: Counter = Counter()
    field_counter: Counter = Counter()
    for e in diff_entries:
        sections = _parse_summary(e.diff_summary)
        for sec, _cnt, detail in sections:
            cat = re.sub(r'\s*#\d+.*$', '', sec).strip()
            section_counter[cat] += 1
            for name in _extract_field_names(detail):
                field_counter[name] += 1
    return section_counter, field_counter


# ── line chart ────────────────────────────────────────────────────────

class _LineChart(QWidget):
    """Line chart showing per-file size delta for diff entries.

    Points are sorted by delta value (largest positive first).
    Positive deltas are drawn in orange, negative in blue.
    Zero line is always visible.
    """

    _PAD_L = 64   # left  padding (y-axis labels)
    _PAD_R = 16
    _PAD_T = 12
    _PAD_B = 32   # bottom padding (x-axis label)

    def __init__(self, deltas: list[int], parent=None):
        super().__init__(parent)
        # Sort descending so the curve flows from biggest gain to biggest loss
        self._deltas = sorted(deltas, reverse=True)
        self._min = min(self._deltas) if self._deltas else 0
        self._max = max(self._deltas) if self._deltas else 0
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)

    # ------------------------------------------------------------------
    @staticmethod
    def _nice(value: int) -> str:
        if value == 0:
            return "0"
        sign = "+" if value > 0 else ""
        abs_v = abs(value)
        if abs_v < 1024:
            return f"{sign}{value} B"
        if abs_v < 1024 * 1024:
            return f"{sign}{value / 1024:.1f} KB"
        return f"{sign}{value / 1024 / 1024:.2f} MB"

    def paintEvent(self, _event):
        if not self._deltas:
            p = QPainter(self)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "无差异文件数据")
            p.end()
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w  = self.width()
        h  = self.height()
        pl = self._PAD_L
        pr = self._PAD_R
        pt = self._PAD_T
        pb = self._PAD_B

        chart_w = max(w - pl - pr, 2)
        chart_h = max(h - pt - pb, 2)
        n       = len(self._deltas)

        # background
        p.fillRect(self.rect(), _color("bg_base"))
        p.fillRect(pl, pt, chart_w, chart_h, _color("chart_bg"))

        # value range — ensure zero is always in view
        lo = min(self._min, 0)
        hi = max(self._max, 0)
        span = hi - lo if hi != lo else 1

        def _fy(v: int) -> float:
            return pt + chart_h - (v - lo) / span * chart_h

        def _fx(i: int) -> float:
            if n == 1:
                return pl + chart_w / 2
            return pl + i / (n - 1) * chart_w

        # grid lines (4 intervals)
        p.setPen(QPen(_color("chart_grid"), 1, Qt.PenStyle.DashLine))
        for k in range(5):
            gv = lo + span * k / 4
            gy = _fy(gv)
            p.drawLine(int(pl), int(gy), int(pl + chart_w), int(gy))
            label = self._nice(int(gv))
            p.setPen(QPen(_color("text_2")))
            p.drawText(QRect(0, int(gy) - 10, pl - 4, 20),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       label)
            p.setPen(QPen(_color("chart_grid"), 1, Qt.PenStyle.DashLine))

        # zero line
        zero_y = _fy(0)
        p.setPen(QPen(_color("chart_zero"), 1, Qt.PenStyle.SolidLine))
        p.drawLine(int(pl), int(zero_y), int(pl + chart_w), int(zero_y))

        # fill area under curve (split positive/negative)
        if n > 1:
            pos_poly = QPolygonF()
            neg_poly = QPolygonF()
            pos_poly.append(QPointF(_fx(0), zero_y))
            neg_poly.append(QPointF(_fx(0), zero_y))
            for i, v in enumerate(self._deltas):
                fx, fy = _fx(i), _fy(v)
                if v >= 0:
                    pos_poly.append(QPointF(fx, fy))
                else:
                    neg_poly.append(QPointF(fx, fy))
            pos_poly.append(QPointF(_fx(n - 1), zero_y))
            neg_poly.append(QPointF(_fx(n - 1), zero_y))

            fill_pos = QColor(_color("series_3")); fill_pos.setAlpha(40)
            fill_neg = QColor(_color("series_1")); fill_neg.setAlpha(40)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(fill_pos)); p.drawPolygon(pos_poly)
            p.setBrush(QBrush(fill_neg)); p.drawPolygon(neg_poly)

        # polyline — colour segments by sign
        pen_pos = QPen(_color("series_3"), 2)
        pen_neg = QPen(_color("series_1"), 2)
        for i in range(n - 1):
            v0, v1 = self._deltas[i], self._deltas[i + 1]
            p.setPen(pen_pos if (v0 + v1) >= 0 else pen_neg)
            p.drawLine(QPointF(_fx(i),   _fy(v0)),
                       QPointF(_fx(i+1), _fy(v1)))

        # dots
        for i, v in enumerate(self._deltas):
            color = _color("series_3") if v >= 0 else _color("series_1")
            p.setPen(QPen(color, 1))
            p.setBrush(QBrush(color))
            p.drawEllipse(QPointF(_fx(i), _fy(v)), 2.5, 2.5)

        # x-axis label
        p.setPen(QPen(_color("text_2")))
        p.drawText(QRect(pl, h - pb + 4, chart_w, pb - 4),
                   Qt.AlignmentFlag.AlignCenter,
                   f"差异文件（共 {n} 个，按大小变化排序）")

        p.end()


# ── overview card widget ───────────────────────────────────────────────

class _CardLabel(QFrame):
    """Small stat card: title line + big bold value."""

    def __init__(self, title: str, value: str,
                 color_token: Optional[str] = None, parent=None):
        super().__init__(parent)
        self._color_token = color_token
        self.setFrameShape(QFrame.Shape.Box)
        self.setFrameShadow(QFrame.Shadow.Sunken)
        self.setLineWidth(1)
        self.setMinimumWidth(110)
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.apply_theme()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(0)
        lbl_t = QLabel(title)
        lbl_t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ft = lbl_t.font(); ft.setPointSize(8); lbl_t.setFont(ft)
        lbl_v = QLabel(value)
        lbl_v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        fv = lbl_v.font(); fv.setPointSize(16); fv.setBold(True); lbl_v.setFont(fv)
        lay.addWidget(lbl_t)
        lay.addWidget(lbl_v)

    def apply_theme(self):
        pal = self.palette()
        pal.setColor(
            self.backgroundRole(),
            _color(self._color_token or "bg_elevated"),
        )
        self.setPalette(pal)
        self.setAutoFillBackground(True)


# ── horizontal bar chart ──────────────────────────────────────────────

class _BarChart(QWidget):
    """Horizontal bar chart.  items = [(label, count), ...]"""

    _ROW_H    = 24
    _LABEL_W  = 200
    _COUNT_W  = 46   # space for count text on the right

    def __init__(self, items: List[tuple],
                 bar_token: str = "series_1", parent=None):
        super().__init__(parent)
        self._items     = items
        self._bar_token = bar_token
        self._max       = max((c for _, c in items), default=1)
        self.setMinimumHeight(len(items) * self._ROW_H + 8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Preferred)

    def paintEvent(self, _event):
        if not self._items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w      = self.width()
        rh     = self._ROW_H
        lw     = self._LABEL_W
        bar_x  = lw + 6
        bar_mw = max(w - bar_x - self._COUNT_W - 4, 20)
        fm     = self.fontMetrics()

        for i, (label, count) in enumerate(self._items):
            y = 4 + i * rh

            # label (right-aligned)
            p.setPen(QPen(_color("text_1")))
            p.drawText(QRect(2, y, lw - 4, rh - 2),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       label)

            # bar track
            p.fillRect(QRect(bar_x, y + 4, bar_mw, rh - 10), _color("chart_track"))

            # bar fill
            fill_w = int(bar_mw * count / self._max) if self._max else 0
            if fill_w > 0:
                p.fillRect(QRect(bar_x, y + 4, fill_w, rh - 10), _color(self._bar_token))

            # count
            p.setPen(QPen(_color("text_1")))
            count_str = str(count)
            p.drawText(bar_x + bar_mw + 4,
                       y + rh // 2 + fm.ascent() // 2,
                       count_str)

        p.end()


# ── main dialog ───────────────────────────────────────────────────────

class DiffStatsDialog(QDialog):
    """Aggregate statistics & visualisation for a folder comparison scan."""

    def __init__(self, entries, parent=None):
        super().__init__(parent)
        self.setWindowTitle("差异统计分析")
        self.resize(1100, 860)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowCloseButtonHint |
            Qt.WindowType.WindowMinMaxButtonsHint
        )
        self._entries      = entries
        self._diff_entries = [e for e in entries if e.status == 'diff']
        self._build_ui()
        self._fill_overview()
        self._fill_charts()
        theme.theme_changed.connect(self._retheme)

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # overview cards
        self._overview_row = QHBoxLayout()
        self._overview_row.setSpacing(8)
        root.addLayout(self._overview_row)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        root.addWidget(sep)

        # two chart panels side by side
        charts_split = QSplitter(Qt.Orientation.Horizontal)

        # ── left: section frequency ──────────────────────────────────
        sec_w   = QWidget()
        sec_lay = QVBoxLayout(sec_w)
        sec_lay.setContentsMargins(0, 0, 4, 0)
        sec_lay.setSpacing(4)

        lbl_sec = QLabel("Section 类型频率（出现次数，全量）")
        f = lbl_sec.font(); f.setBold(True); lbl_sec.setFont(f)
        sec_lay.addWidget(lbl_sec)

        self._sec_scroll = QScrollArea()
        self._sec_scroll.setWidgetResizable(True)
        self._sec_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sec_lay.addWidget(self._sec_scroll, 1)
        charts_split.addWidget(sec_w)

        # ── right: field name frequency ──────────────────────────────
        fld_w   = QWidget()
        fld_lay = QVBoxLayout(fld_w)
        fld_lay.setContentsMargins(4, 0, 0, 0)
        fld_lay.setSpacing(4)

        self._lbl_field = QLabel("Detail 字段名频率（出现次数，全量）")
        f2 = self._lbl_field.font(); f2.setBold(True); self._lbl_field.setFont(f2)
        fld_lay.addWidget(self._lbl_field)

        self._fld_scroll = QScrollArea()
        self._fld_scroll.setWidgetResizable(True)
        self._fld_scroll.setFrameShape(QFrame.Shape.NoFrame)
        fld_lay.addWidget(self._fld_scroll, 1)
        charts_split.addWidget(fld_w)

        charts_split.setSizes([500, 600])

        # ── line chart panel ─────────────────────────────────────────
        line_w   = QWidget()
        line_lay = QVBoxLayout(line_w)
        line_lay.setContentsMargins(0, 4, 0, 0)
        line_lay.setSpacing(4)

        self._lbl_line = QLabel("差异文件大小变化折线（按变化量排序）")
        f3 = self._lbl_line.font(); f3.setBold(True); self._lbl_line.setFont(f3)
        line_lay.addWidget(self._lbl_line)

        self._line_container = QWidget()
        self._line_container.setSizePolicy(QSizePolicy.Policy.Expanding,
                                           QSizePolicy.Policy.Expanding)
        lc_lay = QVBoxLayout(self._line_container)
        lc_lay.setContentsMargins(0, 0, 0, 0)
        line_lay.addWidget(self._line_container, 1)

        # vertical splitter: bar charts on top, line chart on bottom
        v_split = QSplitter(Qt.Orientation.Vertical)
        v_split.addWidget(charts_split)
        v_split.addWidget(line_w)
        v_split.setSizes([480, 220])
        root.addWidget(v_split, 1)

    # ------------------------------------------------------------------
    def _retheme(self, _name: str = ""):
        for card in self.findChildren(_CardLabel):
            card.apply_theme()
        self.update()
        for widget in self.findChildren(QWidget):
            widget.update()

    def _fill_overview(self):
        entries      = self._entries
        total        = len(entries)
        diffs        = sum(1 for e in entries if e.status == 'diff')
        l_only       = sum(1 for e in entries if e.status == 'left_only')
        r_only       = sum(1 for e in entries if e.status == 'right_only')
        same         = total - diffs - l_only - r_only
        size_delta   = sum(e.size_b - e.size_a for e in entries if e.status == 'diff')
        total_size_a = sum(e.size_a for e in entries)
        total_size_b = sum(e.size_b for e in entries)

        for title, val, color_token in [
            ("总文件数",   str(total),              None),
            ("差异",       str(diffs),               "diff_changed"),
            ("仅左侧",     str(l_only),              "diff_left_only"),
            ("仅右侧",     str(r_only),              "diff_right_only"),
            ("相同",       str(same),                "row_added"),
            ("左侧总大小", _fmt_size(total_size_a),  None),
            ("右侧总大小", _fmt_size(total_size_b),  None),
            ("大小变化",   _fmt_delta(size_delta),   None),
        ]:
            self._overview_row.addWidget(_CardLabel(title, val, color_token))

    # ------------------------------------------------------------------
    def _fill_charts(self):
        sec_counter, fld_counter = _build_counters(self._diff_entries)

        # Section chart — all entries, sorted descending
        sec_items = sec_counter.most_common()
        if sec_items:
            chart = _BarChart(sec_items, bar_token="series_3")
            chart.setMinimumHeight(len(sec_items) * _BarChart._ROW_H + 16)
            self._sec_scroll.setWidget(chart)
        else:
            lbl = QLabel("无 Section 数据")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._sec_scroll.setWidget(lbl)

        # Field chart — all entries, sorted descending
        fld_items = fld_counter.most_common()
        total_fields = len(fld_items)
        self._lbl_field.setText(
            f"Detail 字段名频率（出现次数，共 {total_fields} 种）"
        )
        if fld_items:
            chart2 = _BarChart(fld_items, bar_token="series_1")
            chart2.setMinimumHeight(len(fld_items) * _BarChart._ROW_H + 16)
            self._fld_scroll.setWidget(chart2)
        else:
            lbl2 = QLabel("无字段数据（仅二进制差异或未解析）")
            lbl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._fld_scroll.setWidget(lbl2)

        # Line chart — size delta per diff file
        deltas = [e.size_b - e.size_a for e in self._diff_entries]
        line_chart = _LineChart(deltas)
        # replace any previous widget in the container
        lay = self._line_container.layout()
        while lay.count():
            item = lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        lay.addWidget(line_chart)
        pos_count = sum(1 for d in deltas if d > 0)
        neg_count = sum(1 for d in deltas if d < 0)
        self._lbl_line.setText(
            f"差异文件大小变化折线（共 {len(deltas)} 个，"
            f"增大 {pos_count} / 减小 {neg_count}，橙色=增大，蓝色=减小）"
        )

