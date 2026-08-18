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

import json
import re
import threading
from collections import Counter
from typing import List, Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QSplitter,
    QLabel, QFrame, QScrollArea, QWidget, QSizePolicy,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QApplication, QTabWidget, QTabBar, QPushButton, QButtonGroup,
)
from PyQt6.QtGui import QColor, QPainter, QPen, QBrush, QCursor, QIcon, QPixmap, QPainterPath, QPolygon
from PyQt6.QtCore import Qt, QRect, QSize, pyqtSignal, QPoint, QThread

from app.uasset.table_handler import OutlineSelectionDelegate
from app.uasset.profiler import timeit, profile_block


# ── colours ───────────────────────────────────────────────────────────
_C_DIFF     = QColor("#FFD0D0")
_C_LEFT     = QColor("#FFFACD")
_C_RIGHT    = QColor("#D0E8FF")
_C_SAME     = QColor("#E8F5E9")
_C_BAR_SEC  = QColor("#E07B54")   # section chart bar colour
_C_BAR_FLD  = QColor("#5C8FD6")   # field chart bar colour
_C_BAR_BG   = QColor("#E8EAED")
_C_LINE_POS = QColor("#E07B54")   # size increase
_C_LINE_NEG = QColor("#5C8FD6")   # size decrease
_C_GRID     = QColor("#DDDDDD")

# Tab identity colours
_TAB_COLORS = {
    'overview':  "#4A90D9",   # blue   — 概览
    'ext':       "#7AB87A",   # green  — 文件类型
    'reason':    "#E07B54",   # orange — 变更原因
    'section':   "#9B7BD6",   # purple — Section 频率
    'field':     "#5BADB0",   # teal   — 字段频率
    'files':     "#D4A843",   # amber  — 涉及文件
}

# Tab stylesheet — colour the tab text and give active tabs a tinted bg
_TAB_QSS = """
QTabBar::tab {{
    min-width: 80px;
    min-height: 26px;
    padding: 2px 10px;
    font-size: 11px;
    border: 1px solid #C0C0C0;
    border-bottom: none;
    border-radius: 4px 4px 0 0;
    margin-right: 2px;
    color: #333;
    background: #F0F0F0;
}}
QTabBar::tab:selected {{
    font-weight: bold;
    background: white;
    border-bottom: 2px solid white;
    color: {color};
}}
QTabBar::tab:hover:!selected {{
    background: #E8E8E8;
}}
QTabWidget::pane {{
    border: 1px solid #C0C0C0;
    border-top: none;
}}
"""


def _make_dot_icon(color: str, size: int = 14) -> QIcon:
    """Return a small filled-circle QIcon in the given hex colour."""
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    margin = 1
    p.drawEllipse(margin, margin, size - 2 * margin, size - 2 * margin)
    p.end()
    return QIcon(px)


def _make_icon(kind: str, size: int = 16) -> QIcon:
    """Draw a semantic icon for tab identification.

    Supported kinds: overview, ext, reason, section, field, files,
    asset, compare_folder, compare_asset, stats

    Results are cached so repeated calls with the same arguments don't
    re-render the pixmap (each render is ~1-3ms; all tab icons are
    requested on every DiffStatsPage / _FileListWidget construction).
    """
    _cache_key = (kind, size)
    _cached = _make_icon._cache.get(_cache_key)
    if _cached is not None:
        return _cached
    color = QColor(_TAB_COLORS.get(kind, "#888888"))
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(color))

    s = size

    if kind == 'overview':
        # Dashboard: 2×2 grid of rounded squares
        h = s // 2 - 2
        r = 2
        for rx, ry in [(1, 1), (h + 3, 1), (1, h + 3), (h + 3, h + 3)]:
            p.drawRoundedRect(rx, ry, h, h, r, r)

    elif kind == 'ext':
        # Pie-chart style: filled circle with a wedge cut out
        p.drawEllipse(1, 1, s - 2, s - 2)
        p.setBrush(QBrush(Qt.GlobalColor.transparent))
        p.setPen(QPen(Qt.GlobalColor.white, 1.5))
        p.drawLine(s // 2, s // 2, s - 2, s // 2)
        p.drawLine(s // 2, s // 2, s // 2, 2)
        p.setPen(Qt.PenStyle.NoPen)
        # wedge (top-right quarter lighter)
        path = QPainterPath()
        path.moveTo(s // 2, s // 2)
        path.lineTo(s // 2, 2)
        path.arcTo(2, 2, s - 4, s - 4, 90, -90)
        path.closeSubpath()
        p.setBrush(QBrush(QColor(255, 255, 255, 80)))
        p.drawPath(path)

    elif kind == 'reason':
        # Magnifying glass
        cx, cy, r2 = s * 5 // 12, s * 5 // 12, s * 3 // 10
        pen = QPen(color, max(2, s // 7))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.GlobalColor.transparent)
        p.drawEllipse(cx - r2, cy - r2, r2 * 2, r2 * 2)
        x1 = cx + int(r2 * 0.7)
        y1 = cy + int(r2 * 0.7)
        p.drawLine(x1, y1, s - 2, s - 2)

    elif kind == 'section':
        # Horizontal list lines (3 bars of decreasing width)
        rnd = 1
        heights = [s * 2 // 9, s * 5 // 9, s * 8 // 9]
        widths  = [s - 4, s * 7 // 10, s * 5 // 10]
        bh = max(2, s // 6)
        for cy, bw in zip(heights, widths):
            p.drawRoundedRect(2, cy - bh // 2, bw, bh, rnd, rnd)

    elif kind == 'field':
        # Tag / label shape (rounded rect with a small notch on left)
        path = QPainterPath()
        m, r2 = 2, 3
        path.addRoundedRect(m + 3, m, s - m * 2 - 3, s - m * 2, r2, r2)
        # notch triangle on left
        mid = s // 2
        path.moveTo(m + 3, mid - 3)
        path.lineTo(m, mid)
        path.lineTo(m + 3, mid + 3)
        path.closeSubpath()
        p.drawPath(path)

    elif kind == 'files':
        # Document with folded corner
        fold = s // 4
        path = QPainterPath()
        path.moveTo(2, 1)
        path.lineTo(s - 2 - fold, 1)
        path.lineTo(s - 2, 1 + fold)
        path.lineTo(s - 2, s - 1)
        path.lineTo(2, s - 1)
        path.closeSubpath()
        p.drawPath(path)
        # fold triangle lighter
        p.setBrush(QBrush(QColor(255, 255, 255, 100)))
        tri = QPainterPath()
        tri.moveTo(s - 2 - fold, 1)
        tri.lineTo(s - 2 - fold, 1 + fold)
        tri.lineTo(s - 2, 1 + fold)
        tri.closeSubpath()
        p.drawPath(tri)

    elif kind == 'asset':
        # Cube / box (isometric top face + two side faces)
        cx = s // 2
        top_y = 1
        mid_y = s * 2 // 5
        bot_y = s - 2
        # top face
        top = QPolygon([QPoint(cx, top_y), QPoint(s - 2, mid_y),
                        QPoint(cx, mid_y + (mid_y - top_y)),
                        QPoint(2, mid_y)])
        p.drawPolygon(top)
        # left face (darker)
        p.setBrush(QBrush(QColor(color).darker(130)))
        left = QPolygon([QPoint(2, mid_y), QPoint(cx, mid_y + (mid_y - top_y)),
                         QPoint(cx, bot_y), QPoint(2, mid_y + (bot_y - mid_y))])
        p.drawPolygon(left)
        # right face (slightly darker)
        p.setBrush(QBrush(QColor(color).darker(110)))
        right = QPolygon([QPoint(cx, mid_y + (mid_y - top_y)), QPoint(s - 2, mid_y),
                          QPoint(s - 2, mid_y + (bot_y - mid_y)), QPoint(cx, bot_y)])
        p.drawPolygon(right)

    elif kind == 'compare_folder':
        # Two overlapping folder shapes
        def _folder_path(x, y, w, h):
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
        # back folder (lighter)
        p.setBrush(QBrush(QColor(color).lighter(140)))
        p.drawPath(_folder_path(s // 4, 1, s * 3 // 4 - 1, s * 5 // 8))
        # front folder
        p.setBrush(QBrush(color))
        p.drawPath(_folder_path(1, s * 3 // 8, s * 3 // 4 - 1, s * 5 // 8))

    elif kind == 'compare_asset':
        # Two documents side by side with arrows between
        dw = s * 3 // 10
        dh = s - 4
        fold = dw // 3
        def _doc(x):
            fp = QPainterPath()
            fp.moveTo(x, 2)
            fp.lineTo(x + dw - fold, 2)
            fp.lineTo(x + dw, 2 + fold)
            fp.lineTo(x + dw, 2 + dh)
            fp.lineTo(x, 2 + dh)
            fp.closeSubpath()
            return fp
        # left doc
        p.drawPath(_doc(1))
        # right doc
        p.drawPath(_doc(s - 1 - dw))
        # double-headed arrow in center
        cx2 = s // 2
        ay = s // 2
        pen2 = QPen(color, max(1, s // 8))
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        p.setBrush(Qt.GlobalColor.transparent)
        gap = dw + 2
        p.drawLine(gap, ay, s - gap, ay)
        aw = max(2, s // 8)
        p.drawLine(gap, ay, gap + aw, ay - aw)
        p.drawLine(gap, ay, gap + aw, ay + aw)
        p.drawLine(s - gap, ay, s - gap - aw, ay - aw)
        p.drawLine(s - gap, ay, s - gap - aw, ay + aw)

    elif kind == 'stats':
        # Bar chart (3 vertical bars of increasing height)
        bars = [(1, s * 4 // 6), (s // 3 + 1, s * 2 // 6), (s * 2 // 3 + 1, s - 3)]
        bw = max(2, s // 4 - 1)
        for bx, bh in bars:
            p.drawRoundedRect(bx, s - 1 - bh, bw, bh, 1, 1)

    else:
        # fallback: dot
        p.drawEllipse(1, 1, s - 2, s - 2)

    p.end()
    icon = QIcon(px)
    _make_icon._cache[_cache_key] = icon
    return icon

_make_icon._cache: dict = {}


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


def _extract_field_names(detail: str, section_cat: str = "") -> List[str]:
    names = []
    # NameMap detail 用 "  " 双空格拼接多段（"+N: a, b  -N: c"），先展开
    segments = re.split(r'  +', detail)
    for seg in segments:
        for token in seg.split(","):
            token = token.strip()
            if token.startswith("(") or token.startswith("…") or not token:
                continue
            # NameMap 计数前缀格式：+N: name 或 -N: name
            # 提取冒号后面的实际名字，贡献到字段频率统计
            m_nm = re.match(r'^[+\-~]\d+:\s*(.*)', token)
            if m_nm:
                name = m_nm.group(1).strip()
                name = re.sub(r'\s*….*$', '', name).strip()
                if name:
                    # 完整资产路径（以 / 开头）→ 只取最后一段短名
                    if name.startswith('/'):
                        name = name.rsplit('/', 1)[-1]
                    if name:
                        names.append(_asset_short_name_to_group_label(name, section_cat))
                continue
            # 纯计数（~N，无冒号后跟名字），直接跳过
            if re.match(r'^[+\-~]\d+\b', token):
                continue
            # 字节大小描述，如 "35742 B → 35760 B" 或 "1024 B (content changed)"
            # 归一化为 "<section_cat> Byte Change"，保留在字段频率中
            if re.match(r'^\d+\s*B\b', token):
                label = f"{section_cat} Byte Change" if section_cat else "Byte Change"
                if label not in names:
                    names.append(label)
                continue
            # ExportInfo detail 格式："export名: SerialSize ±NB" 或 "export名: class(...)"
            # 这些是 header 字段描述，不是有意义的属性名字段，跳过
            if re.match(r'^.+:\s*SerialSize\s*[+\-]?\d+B', token):
                continue
            if re.match(r'^.+:\s*(class|super|is_asset)\s*\(', token):
                continue
            # 孤立的 "SerialSize ±NB"（从逗号分割后的尾部 token 中出现）
            if re.match(r'^SerialSize\s*[+\-]?\d+B$', token):
                continue
            # "N imports differ" / "N export headers differ" 等纯计数描述，跳过
            if re.match(r'^\d+\s+(import|export)', token, re.IGNORECASE):
                continue
            token = re.sub(r'\s*….*$', '', token).strip()
            # 去掉类型后缀，如 "(值变化)"
            token = re.sub(r'\s*\([^)]*\)\s*$', '', token).strip()
            # 完整资产路径（以 / 开头）→ 只取短名，与 NameMap 短名 token 归一
            if token.startswith('/'):
                token = token.rsplit('/', 1)[-1]
            if token:
                names.append(_asset_short_name_to_group_label(token, section_cat))
    return names


_EXT_ORDER = ['uasset', 'umap', 'uexp', 'ubulk', 'uptnl']


def _sort_exts(exts):
    return sorted(exts, key=lambda x: (_EXT_ORDER.index(x) if x in _EXT_ORDER else len(_EXT_ORDER), x))


def _obj_stable_prefix(obj: str) -> str:
    """按下划线分词，取遇到含数字的段之前的所有段作为稳定前缀。

    PCG_GroundShapeActor1322_SM_3  → PCG
    SM_Gen_Prop_Table_02_C_0       → SM_Gen_Prop_Table
    BP_Trigger_Box_C_0             → BP_Trigger_Box_C
    DefaultSceneRoot               → DefaultSceneRoot  (无数字段，整体保留)
    StaticMeshComponent0           → StaticMeshComponent0  (数字附在末尾非独立段)
    """
    parts = obj.split('_')
    stable = []
    for p in parts:
        if re.search(r'\d', p):   # 含数字（包括混合段）就停止
            break
        stable.append(p)
    return '_'.join(stable) if stable else obj


_UE_ASSET_PREFIXES = re.compile(
    r'^(SM|BP|SKM|MI|M|T|NS|PS|ABP|DA|DT|WBP|NPC|VFX|SFX|LM|MSH|MAT|MSK|INST|'
    r'SK|AL|SB|FX|Mesh|Texture|Material|Blueprint|Anim|Curve|Enum|Struct|Widget)_',
    re.IGNORECASE,
)


def _asset_short_name_to_group_label(name: str, section_cat: str) -> str:
    """Convert an asset short name (from NameMap changes) into a groupable label.

    Assets like "SM_Gen_Prop_Decorate_Balloon_A_Merge_Wood_01" are emitted by
    NameMap section.  For UE-convention assets (SM_, BP_, SKM_, etc.) we take only
    the first two underscore-joined segments as the group prefix (e.g. "SM_Gen",
    "SM_PD", "BP_PD") and emit "NameMap [SM_Gen] Asset Change".

    Non-asset names (e.g. "PrimitiveCustomTag") are returned as-is.
    """
    parts = name.split('_')
    if len(parts) >= 3 and _UE_ASSET_PREFIXES.match(name):
        # UE asset: use first 2 segments as the type+category prefix
        prefix = '_'.join(parts[:2])
    else:
        prefix = _obj_stable_prefix(name)

    # Only group if the prefix is shorter than the full name and non-trivial
    if prefix and prefix != name:
        if '_' in prefix or re.match(r'^[A-Z]{2,}$', prefix):
            cat_kind = section_cat if section_cat else "NameMap"
            return f"{cat_kind} [{prefix}] Asset Change"
    return name


def _section_category(sec: str) -> str:
    """Normalise a raw section label into a chart category key.

    Examples:
      "Props #3 DefaultSceneRoot"                    → "Props [DefaultSceneRoot]"
      "ExtraData #51 PCG_GroundShapeActor1322_SM_3"  → "ExtraData [PCG]"
      "ExtraData #6 DefaultSceneRoot"                → "ExtraData [DefaultSceneRoot]"
      "Header"                                       → "Header"
      "NameMap"                                      → "NameMap"
    """
    m = re.match(r'^(\w+)\s+#-?\d+\s*(.*)', sec)
    if not m:
        return sec.strip()
    kind = m.group(1)          # e.g. "ExtraData" or "Props"
    obj  = m.group(2).strip()  # e.g. "PCG_GroundShapeActor1322_SM_3"

    if not obj:
        return kind

    prefix = _obj_stable_prefix(obj)
    return f"{kind} [{prefix}]"


def _build_reason_ext_stats(diff_entries):
    """Return (sorted_reasons, ext_order, stats) for the reason-breakdown table.

    stats[reason] = {
        'count':          int,               # primary files with this reason
        'ext_diff_count': {ext: int},        # files where this ext itself differs
        'ext_size_a':     {ext: int},        # total left-side bytes
        'ext_size_b':     {ext: int},        # total right-side bytes
    }
    Reasons are sorted by descending total |size delta|.
    """
    from collections import defaultdict

    all_exts: set = set()
    stats: dict = {}

    for e in diff_entries:
        sections = _parse_summary(e.diff_summary)
        reasons: set = set()
        for sec, _cnt, _detail in sections:
            cat = _section_category(sec)
            if cat:
                reasons.add(cat)
        if not reasons:
            # binary-only or parse error — bucket them separately
            tag = e.diff_summary if e.diff_summary else '(binary only)'
            reasons = {tag}

        ext_sizes = getattr(e, 'ext_sizes', None) or {}
        diff_exts = set(e.note.split()) if e.note else set()
        all_exts.update(ext_sizes.keys())

        for reason in reasons:
            if reason not in stats:
                stats[reason] = {
                    'count': 0,
                    'ext_diff_count': defaultdict(int),
                    'ext_size_a':     defaultdict(int),
                    'ext_size_b':     defaultdict(int),
                }
            d = stats[reason]
            d['count'] += 1
            for ext, (sa, sb) in ext_sizes.items():
                if ext in diff_exts:
                    d['ext_size_a'][ext] += sa
                    d['ext_size_b'][ext] += sb
                    d['ext_diff_count'][ext] += 1
    ext_order = _sort_exts(all_exts)

    def _abs_delta(reason):
        d = stats[reason]
        return sum(abs(d['ext_size_b'][x] - d['ext_size_a'][x]) for x in ext_order)

    sorted_reasons = sorted(stats.keys(), key=_abs_delta, reverse=True)
    return sorted_reasons, ext_order, stats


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
            cat = _section_category(sec)
            section_counter[cat] += 1
            for name in _extract_field_names(detail, cat):
                field_counter[name] += 1
    return section_counter, field_counter


def _build_counters_file(diff_entries) -> tuple[Counter, Counter]:
    """Return (section_file_counter, field_file_counter): number of *distinct files*
    that contain each section/field label (each file counted at most once per label).
    """
    section_counter: Counter = Counter()
    field_counter: Counter = Counter()
    for e in diff_entries:
        sections = _parse_summary(e.diff_summary)
        seen_sec: set = set()
        seen_fld: set = set()
        for sec, _cnt, detail in sections:
            cat = _section_category(sec)
            if cat and cat not in seen_sec:
                section_counter[cat] += 1
                seen_sec.add(cat)
            for name in _extract_field_names(detail, cat):
                if name not in seen_fld:
                    field_counter[name] += 1
                    seen_fld.add(name)
    return section_counter, field_counter


def _total_diff_size_b(diff_entries) -> int:
    """Return total right-side bytes across all diff entries, counting only
    exts that actually changed — matching the '合计' row in the file type table."""
    total = 0
    for e in diff_entries:
        ext_sizes = getattr(e, 'ext_sizes', None) or {}
        diff_exts_set = set((e.note or '').split())
        if ext_sizes and diff_exts_set:
            total += sum(sb for ext, (_sa, sb) in ext_sizes.items() if ext in diff_exts_set)
        elif ext_sizes:
            total += sum(sb for _sa, sb in ext_sizes.values())
        else:
            total += e.size_b or 0
    return total


def _build_label_file_info(diff_entries) -> tuple[dict, list]:
    """Build (label_to_entry_ids, entry_sizes) in a single pass over diff_entries.

    label_to_entry_ids : dict[str, set[int]]  — for each field label, the set of
                         entry indices (into diff_entries) that contain that label.
                         Each entry contributes at most once per label.
    entry_sizes        : list[int]            — entry_sizes[i] is the right-side size
                         of diff_entries[i] (same logic as _build_counters_size).

    Used by _build_grouped_fld_items to compute parent-group values as the union
    of child entry sets, avoiding double-counting when a file has multiple children.
    """
    label_to_idx: dict = {}   # label → set of entry indices
    entry_sizes: list  = []   # index → size in bytes

    for idx, e in enumerate(diff_entries):
        ext_sizes     = getattr(e, 'ext_sizes', None) or {}
        diff_exts_set = set((e.note or '').split())
        if ext_sizes and diff_exts_set:
            sz = sum(sb for ext, (_sa, sb) in ext_sizes.items() if ext in diff_exts_set)
        elif ext_sizes:
            sz = sum(sb for _sa, sb in ext_sizes.values())
        else:
            sz = e.size_b or 0
        entry_sizes.append(sz)

        sections = _parse_summary(e.diff_summary)
        if not sections:
            continue
        seen_fld: set = set()
        for sec, _cnt, detail in sections:
            cat = _section_category(sec)
            for name in _extract_field_names(detail, cat):
                if name not in seen_fld:
                    label_to_idx.setdefault(name, set()).add(idx)
                    seen_fld.add(name)

    return label_to_idx, entry_sizes


def _build_counters_size(diff_entries) -> tuple[Counter, Counter]:
    """Return (section_size_counter, field_size_counter): total right-side size of
    the changed exts for entries containing each section/field label
    (each file counted once per label, using the same counting logic as the ext table).
    """
    section_counter: Counter = Counter()
    field_counter: Counter = Counter()
    for e in diff_entries:
        sections = _parse_summary(e.diff_summary)
        if not sections:
            continue
        ext_sizes = getattr(e, 'ext_sizes', None) or {}
        diff_exts_set = set((e.note or '').split())
        if ext_sizes and diff_exts_set:
            entry_size = sum(sb for ext, (_sa, sb) in ext_sizes.items() if ext in diff_exts_set)
        elif ext_sizes:
            entry_size = sum(sb for _sa, sb in ext_sizes.values())
        else:
            entry_size = e.size_b or 0
        seen_sec: set = set()
        seen_fld: set = set()
        for sec, _cnt, detail in sections:
            cat = _section_category(sec)
            if cat and cat not in seen_sec:
                section_counter[cat] += entry_size
                seen_sec.add(cat)
            for name in _extract_field_names(detail, cat):
                if name not in seen_fld:
                    field_counter[name] += entry_size
                    seen_fld.add(name)
    return section_counter, field_counter


# ── horizontal bar chart ──────────────────────────────────────────────

class _BarChart(QWidget):
    """Horizontal bar chart.  items = [(label, count), ...]

    Clicking a row emits ``item_clicked(label, count)``.
    """

    item_clicked = pyqtSignal(str, int)   # (label, count)

    _ROW_H    = 24
    _LABEL_W  = 200
    _COUNT_W  = 130   # space for "1,234 (99.9%)" / "999.99 MB (99.9%)"

    def __init__(self, items: List[tuple],
                 bar_color: Optional[QColor] = None,
                 value_formatter=None,
                 show_index: bool = False,
                 parent=None):
        super().__init__(parent)
        self._items           = items
        self._bar_color       = bar_color or _C_BAR_FLD
        self._value_formatter = value_formatter  # callable(int) -> str, or None
        self._show_index      = show_index
        self._max             = max((c for _, c in items), default=1)
        self._hover_row       = -1
        self._cached_lw: Optional[int] = None   # label width, computed once
        self._cached_idx_w: int = 0
        self.setMinimumHeight(len(items) * self._ROW_H + 8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Preferred)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMouseTracking(True)

    def _row_at(self, y: int) -> int:
        """Return row index at pixel y, or -1 if out of range."""
        idx = (y - 4) // self._ROW_H
        if 0 <= idx < len(self._items):
            return idx
        return -1

    def mouseMoveEvent(self, event):
        row = self._row_at(int(event.position().y()))
        if row != self._hover_row:
            old = self._hover_row
            self._hover_row = row
            rh = self._ROW_H
            if old >= 0:
                self.update(QRect(0, 4 + old * rh, self.width(), rh))
            if row >= 0:
                self.update(QRect(0, 4 + row * rh, self.width(), rh))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        old = self._hover_row
        self._hover_row = -1
        if old >= 0:
            self.update(QRect(0, 4 + old * self._ROW_H, self.width(), self._ROW_H))
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            row = self._row_at(int(event.position().y()))
            if row >= 0:
                label, count = self._items[row]
                self.item_clicked.emit(label, count)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        row = self._row_at(int(event.pos().y()))
        if row < 0:
            return
        label, _ = self._items[row]
        from PyQt6.QtWidgets import QMenu
        menu = QMenu(self)
        act = menu.addAction(f"复制字段名：{label}")
        chosen = menu.exec(event.globalPos())
        if chosen == act:
            QApplication.clipboard().setText(label)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        if not self._items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w      = self.width()
        rh     = self._ROW_H
        fm     = self.fontMetrics()

        # Index column width (only when enabled)
        idx_w  = fm.horizontalAdvance(f"{len(self._items)}.") + 6 if self._show_index else 0

        # Compute label width from actual text — cap at 60% of widget width, cached
        if self._cached_lw is None:
            max_label_w = max((fm.horizontalAdvance(lbl) for lbl, _ in self._items), default=0)
            self._cached_lw    = min(max_label_w + 8, int(w * 0.60))
            self._cached_idx_w = idx_w
        lw    = self._cached_lw
        idx_w = self._cached_idx_w

        bar_x  = idx_w + lw + 6
        bar_mw = max(w - bar_x - self._COUNT_W - 4, 20)

        # 只绘制 dirty rect 覆盖的行，跳过不可见行
        dirty   = event.rect()
        row_min = max(0, (dirty.top() - 4) // rh)
        row_max = min(len(self._items) - 1, (dirty.bottom() - 4) // rh)

        for i in range(row_min, row_max + 1):
            label, count = self._items[i]
            y = 4 + i * rh

            # hover highlight
            if i == self._hover_row:
                p.fillRect(QRect(0, y, w, rh - 2), QColor(0, 0, 0, 18))

            # index number
            if self._show_index:
                p.setPen(QPen(QColor("#999999")))
                p.drawText(QRect(2, y, idx_w - 2, rh - 2),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                           f"{i + 1}.")

            # label (right-aligned)
            p.setPen(QPen(Qt.GlobalColor.black))
            p.drawText(QRect(idx_w + 2, y, lw - 4, rh - 2),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       label)

            # bar track
            p.fillRect(QRect(bar_x, y + 4, bar_mw, rh - 10), _C_BAR_BG)

            # bar fill
            fill_w = int(bar_mw * count / self._max) if self._max else 0
            if fill_w > 0:
                p.fillRect(QRect(bar_x, y + 4, fill_w, rh - 10), self._bar_color)

            # count
            p.setPen(QPen(Qt.GlobalColor.black))
            if self._value_formatter:
                count_str = self._value_formatter(count)
            else:
                count_str = str(count)
            p.drawText(bar_x + bar_mw + 4,
                       y + rh // 2 + fm.ascent() // 2,
                       count_str)

        p.end()


_RE_GROUPED_FIELD = re.compile(r'^(\w+)\s+\[([^\]]+)\]\s+(.+)$')
_C_GROUP_BG       = QColor("#EEF3FB")   # group row background
_C_GROUP_BG_HOV   = QColor("#DDE8F8")   # group row hover background
_C_CHILD_BG       = QColor("#F5F8FF")   # child row background (expanded area)
_C_CHILD_BG_HOV   = QColor("#E8EEFA")   # child row hover background
_CHILD_INDENT     = 16                  # child row label indent (px)


def _build_grouped_fld_items(fld_counter: "Counter",
                              label_to_entry_ids: "dict | None" = None,
                              entry_sizes: "list | None" = None) -> list:
    """Convert a flat field Counter into a two-level grouped list.

    Each element is one of:
      {"kind": "plain", "label": str, "value": int}
      {"kind": "group", "label": str, "value": int,
       "children": [{"label": str, "value": int}, ...]}

    Fields matching ``Kind [Prefix] Suffix`` (e.g. "ExtraData [PCG] Byte Change")
    are grouped under a parent ``Kind Suffix`` (e.g. "ExtraData Byte Change").
    All other fields are plain rows.

    When ``label_to_entry_ids`` is provided the parent value is computed as the
    *union* of child entry sets (files counted at most once per parent), rather
    than the sum, preventing >100% totals when a file appears in multiple children.
    If ``entry_sizes`` is also provided the union value is the total size of those
    unique files; otherwise it is the count of unique files.

    The final list is sorted by value descending; children within a group are
    also sorted by value descending.
    """
    groups: dict = {}   # parent_label → {"children": [...], "entry_union": set}
    plains: list = []

    for label, value in fld_counter.items():
        m = _RE_GROUPED_FIELD.match(label)
        if m:
            parent_label = f"{m.group(1)} {m.group(3)}"
            if parent_label not in groups:
                groups[parent_label] = {"children": [], "entry_union": set()}
            groups[parent_label]["children"].append({"label": label, "value": value})
            if label_to_entry_ids is not None:
                groups[parent_label]["entry_union"].update(
                    label_to_entry_ids.get(label, set())
                )
        else:
            plains.append({"kind": "plain", "label": label, "value": value})

    result: list = list(plains)
    for parent_label, g in groups.items():
        children = sorted(g["children"], key=lambda x: x["value"], reverse=True)
        if label_to_entry_ids is not None:
            union_ids = g["entry_union"]
            if entry_sizes is not None:
                parent_value = sum(entry_sizes[i] for i in union_ids)
            else:
                parent_value = len(union_ids)
        else:
            parent_value = sum(c["value"] for c in children)
        result.append({"kind": "group", "label": parent_label,
                        "value": parent_value, "children": children})

    result.sort(key=lambda x: x["value"], reverse=True)
    return result


class _GroupedBarChart(QWidget):
    """Horizontal bar chart with two-level collapsible groups and checkboxes.

    Group rows (kind='group') show a ▶/▼ indicator and can be expanded
    to reveal child rows.  Plain rows and child rows emit ``item_clicked``.
    Group rows toggle expand/collapse on click.
    Left side of each row has a checkbox for selection.
    """

    item_clicked = pyqtSignal(str, int)   # (label, value) for plain/child rows

    _ROW_H    = 24
    _COUNT_W  = 130
    _IND_W    = 14    # triangle indicator column width
    _CB_W     = 20    # checkbox column width

    def __init__(self, grouped_items: list,
                 bar_color: Optional[QColor] = None,
                 value_formatter=None,
                 show_index: bool = False,
                 parent=None):
        super().__init__(parent)
        self._all_items       = grouped_items
        self._bar_color       = bar_color or _C_BAR_FLD
        self._value_formatter = value_formatter
        self._show_index      = show_index
        self._expanded: dict  = {}   # group_label → bool (default False)
        self._checked: set    = set()  # set of checked row labels
        self._select_mode     = False  # checkbox column only visible in select mode
        self._hover_row       = -1
        self._cached_lw: Optional[int] = None
        self._rows: list      = []   # flat rendered row list
        self._rebuild_rows()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMouseTracking(True)

    def set_select_mode(self, enabled: bool):
        """Show/hide the checkbox column."""
        if self._select_mode == enabled:
            return
        self._select_mode = enabled
        if not enabled:
            self._checked.clear()
        self._cached_lw = None
        self.update()

    def get_checked_labels(self) -> list:
        """Return list of checked row labels (in display order)."""
        return [r["label"] for r in self._rows if r["label"] in self._checked]

    def _child_labels_of(self, group_label: str) -> list:
        """Return all child labels for a group."""
        for item in self._all_items:
            if item.get("kind") == "group" and item["label"] == group_label:
                return [c["label"] for c in item.get("children", [])]
        return []

    # ── row list ──────────────────────────────────────────────────────

    def _rebuild_rows(self):
        """Flatten _all_items respecting expanded state into _rows."""
        rows = []
        for item in self._all_items:
            if item["kind"] == "group":
                rows.append(item)
                if self._expanded.get(item["label"], False):
                    for child in item["children"]:
                        rows.append({"kind": "child",
                                     "label": child["label"],
                                     "value": child["value"],
                                     "parent": item["label"]})
            else:
                rows.append(item)
        self._rows = rows
        # Recompute max across all visible values
        self._max = max((r["value"] for r in rows), default=1)
        self._cached_lw = None   # invalidate label-width cache
        total_h = len(rows) * self._ROW_H + 8
        self.setFixedHeight(total_h)
        self.updateGeometry()
        self.update()

    # ── hit testing ───────────────────────────────────────────────────

    def _row_at(self, y: int) -> int:
        idx = (y - 4) // self._ROW_H
        if 0 <= idx < len(self._rows):
            return idx
        return -1

    # ── events ────────────────────────────────────────────────────────

    def mouseMoveEvent(self, event):
        row = self._row_at(int(event.position().y()))
        if row != self._hover_row:
            old = self._hover_row
            self._hover_row = row
            rh = self._ROW_H
            if old >= 0:
                self.update(QRect(0, 4 + old * rh, self.width(), rh))
            if row >= 0:
                self.update(QRect(0, 4 + row * rh, self.width(), rh))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        old = self._hover_row
        self._hover_row = -1
        if old >= 0:
            self.update(QRect(0, 4 + old * self._ROW_H, self.width(), self._ROW_H))
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        idx = self._row_at(int(event.position().y()))
        if idx < 0:
            super().mousePressEvent(event)
            return
        row = self._rows[idx]
        x = int(event.position().x())
        cb_w = self._CB_W if self._select_mode else 0

        if self._select_mode and x < cb_w:
            # Toggle check on checkbox click
            lbl = row["label"]
            if row["kind"] == "group":
                # Check/uncheck all children
                children = self._child_labels_of(lbl)
                targets = children if children else [lbl]
                if all(t in self._checked for t in targets):
                    for t in targets:
                        self._checked.discard(t)
                else:
                    for t in targets:
                        self._checked.add(t)
            else:
                if lbl in self._checked:
                    self._checked.discard(lbl)
                else:
                    self._checked.add(lbl)
            self.update()
        elif self._select_mode:
            # In select mode, clicking anywhere on a row toggles it (same as checkbox)
            lbl = row["label"]
            if row["kind"] == "group":
                children = self._child_labels_of(lbl)
                targets = children if children else [lbl]
                if all(t in self._checked for t in targets):
                    for t in targets:
                        self._checked.discard(t)
                else:
                    for t in targets:
                        self._checked.add(t)
                # Also toggle expand
                self._expanded[lbl] = not self._expanded.get(lbl, False)
                self._rebuild_rows()
            else:
                if lbl in self._checked:
                    self._checked.discard(lbl)
                else:
                    self._checked.add(lbl)
                self.update()
        elif row["kind"] == "group":
            lbl = row["label"]
            self._expanded[lbl] = not self._expanded.get(lbl, False)
            self._rebuild_rows()
        else:
            self.item_clicked.emit(row["label"], row["value"])
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        idx = self._row_at(int(event.pos().y()))
        if idx < 0:
            return
        row = self._rows[idx]
        if row["kind"] == "group":
            return   # no context menu for group rows
        from PyQt6.QtWidgets import QMenu
        menu = QMenu(self)
        act = menu.addAction(f"复制字段名：{row['label']}")
        chosen = menu.exec(event.globalPos())
        if chosen == act:
            QApplication.clipboard().setText(row["label"])

    # ── painting ──────────────────────────────────────────────────────

    def paintEvent(self, event):
        if not self._rows:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w  = self.width()
        rh = self._ROW_H
        fm = self.fontMetrics()

        font_normal = p.font()
        font_bold   = p.font()
        font_bold.setBold(True)

        cb_w  = self._CB_W if self._select_mode else 0
        idx_w = fm.horizontalAdvance(f"{len(self._rows)}.") + 6 if self._show_index else 0

        if self._cached_lw is None:
            max_lw = max(
                (fm.horizontalAdvance(r["label"]) + (_CHILD_INDENT if r["kind"] == "child" else 0)
                 for r in self._rows),
                default=0
            )
            self._cached_lw = min(max_lw + self._IND_W + 8, int(w * 0.60))
        lw = self._cached_lw

        bar_x  = cb_w + idx_w + lw + 6
        bar_mw = max(w - bar_x - self._COUNT_W - 4, 20)

        dirty   = event.rect()
        row_min = max(0, (dirty.top() - 4) // rh)
        row_max = min(len(self._rows) - 1, (dirty.bottom() - 4) // rh)

        for i in range(row_min, row_max + 1):
            row   = self._rows[i]
            label = row["label"]
            value = row["value"]
            kind  = row["kind"]
            y     = 4 + i * rh

            is_group = kind == "group"
            is_child = kind == "child"
            expanded = is_group and self._expanded.get(label, False)
            checked  = label in self._checked

            # Row background
            if is_group:
                bg = _C_GROUP_BG_HOV if i == self._hover_row else _C_GROUP_BG
                p.fillRect(QRect(0, y, w, rh - 1), bg)
            elif is_child:
                bg = _C_CHILD_BG_HOV if i == self._hover_row else _C_CHILD_BG
                p.fillRect(QRect(0, y, w, rh - 1), bg)
            elif i == self._hover_row:
                p.fillRect(QRect(0, y, w, rh - 2), QColor(0, 0, 0, 18))

            # Checkbox (select mode only)
            if self._select_mode:
                cb_size = 12
                cb_x = (self._CB_W - cb_size) // 2
                cb_y = y + (rh - cb_size) // 2
                # For group rows: checked if ALL children are checked
                if is_group:
                    children = self._child_labels_of(label)
                    targets = children if children else [label]
                    checked = bool(targets) and all(t in self._checked for t in targets)
                    partial = not checked and any(t in self._checked for t in targets)
                else:
                    partial = False
                p.setPen(QPen(QColor("#888888"), 1))
                fill_color = QColor("#5BADB0") if checked else (QColor("#A0CFC0") if partial else QColor("#FFFFFF"))
                p.setBrush(QBrush(fill_color))
                p.drawRoundedRect(cb_x, cb_y, cb_size, cb_size, 2, 2)
                if checked:
                    pen_ck = QPen(QColor("#FFFFFF"), 2)
                    pen_ck.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen_ck)
                    p.drawLine(cb_x + 2, cb_y + 6, cb_x + 5, cb_y + 9)
                    p.drawLine(cb_x + 5, cb_y + 9, cb_x + 10, cb_y + 3)
                elif partial:
                    pen_ck = QPen(QColor("#FFFFFF"), 2)
                    pen_ck.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen_ck)
                    p.drawLine(cb_x + 2, cb_y + 6, cb_x + 10, cb_y + 6)

            # Index number
            if self._show_index and not is_group:
                p.setPen(QPen(QColor("#999999")))
                p.drawText(QRect(cb_w + 2, y, idx_w - 2, rh - 2),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                           f"{i + 1}.")

            # Triangle indicator for group rows
            label_left = cb_w + idx_w + self._IND_W
            if is_group:
                tri_x = cb_w + idx_w + 2
                tri_cy = y + rh // 2
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor("#5C8FD6")))
                tri = QPainterPath()
                if expanded:
                    tri.moveTo(tri_x,     tri_cy - 4)
                    tri.lineTo(tri_x + 8, tri_cy - 4)
                    tri.lineTo(tri_x + 4, tri_cy + 3)
                else:
                    tri.moveTo(tri_x,     tri_cy - 4)
                    tri.lineTo(tri_x + 7, tri_cy)
                    tri.lineTo(tri_x,     tri_cy + 4)
                tri.closeSubpath()
                p.drawPath(tri)

            # Label text
            indent = _CHILD_INDENT if is_child else 0
            label_rect = QRect(label_left + indent, y, lw - self._IND_W - indent - 4, rh - 2)
            p.setPen(QPen(QColor("#222222") if is_group else Qt.GlobalColor.black))
            if is_group:
                p.setFont(font_bold)
            p.drawText(label_rect,
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       label)
            if is_group:
                p.setFont(font_normal)

            # Bar track
            p.fillRect(QRect(bar_x, y + 4, bar_mw, rh - 10), _C_BAR_BG)

            # Bar fill
            bar_color = self._bar_color.lighter(130) if is_group else self._bar_color
            fill_w = int(bar_mw * value / self._max) if self._max else 0
            if fill_w > 0:
                p.fillRect(QRect(bar_x, y + 4, fill_w, rh - 10), bar_color)

            # Value text
            p.setPen(QPen(Qt.GlobalColor.black))
            count_str = self._value_formatter(value) if self._value_formatter else str(value)
            p.drawText(bar_x + bar_mw + 4,
                       y + rh // 2 + fm.ascent() // 2,
                       count_str)

        p.end()


# ── file list populate worker ─────────────────────────────────────────

class _FileListPopulateWorker(QThread):
    """Compute matched rows for _FileListWidget off the main thread.

    Emits `done` with the list of (entry, matched_labels) tuples so that
    the main thread only has to do the cheap QTableWidgetItem creation.
    """
    done = pyqtSignal(list)

    def __init__(self, label: str, mode: str, diff_entries, parent=None):
        super().__init__(parent)
        self._label        = label
        self._mode         = mode
        self._diff_entries = diff_entries

    def run(self):
        rows = []
        for entry in self._diff_entries:
            matched = self._matches(entry)
            if matched:
                rows.append((entry, matched))
        self.done.emit(rows)

    def _matches(self, entry) -> list:
        sections = _parse_summary(entry.diff_summary)
        matched = []
        if self._mode == "section":
            for sec, cnt, detail in sections:
                cat = _section_category(sec)
                if cat == self._label:
                    matched.append(sec + (f" ({cnt}: {detail})" if detail else f" ({cnt})"))
        else:
            for sec, cnt, detail in sections:
                cat = _section_category(sec)
                names = _extract_field_names(detail, cat)
                if self._label in names:
                    matched.append(f"{sec} → {self._label}")
        return matched


# ── file list widget (embeddable) ─────────────────────────────────────

class _FileListWidget(QWidget):
    """Embeddable widget showing diff files matching a section/field label.

    Can be used standalone (embedded in a tab) instead of a separate dialog.
    """

    compare_requested = pyqtSignal(str, str)
    compare_requested_at = pyqtSignal(str, str, str)  # (path_a, path_b, section)

    def __init__(self, label: str, mode: str, diff_entries, parent=None):
        super().__init__(parent)
        self._label        = label
        self._mode         = mode
        self._diff_entries = diff_entries
        self._build_ui()

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # title / hint
        kind = "Section 类型" if self._mode == "section" else "字段名"
        hint = QLabel(
            f"{kind}：<b>{self._label}</b>"
            "　　　双击行跳转对比界面"
        )
        hint.setTextFormat(Qt.TextFormat.RichText)
        root.addWidget(hint)

        # file type distribution mini-table
        self._dist_table = QTableWidget()
        self._dist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._dist_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._dist_table.verticalHeader().setVisible(False)
        self._dist_table.setMaximumHeight(110)
        root.addWidget(self._dist_table)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        root.addWidget(sep)

        # file list table
        tbl = QTableWidget()
        tbl.setColumnCount(4)
        tbl.setHorizontalHeaderLabels(["文件路径", "匹配 Section / 字段", "大小变化", "diff_summary"])
        tbl.setItemDelegate(OutlineSelectionDelegate(tbl))
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        tbl.setColumnWidth(0, 340)
        tbl.setColumnWidth(1, 220)
        tbl.itemDoubleClicked.connect(self._on_double_click)
        root.addWidget(tbl, 1)

        self._tbl = tbl
        self._lbl_count = QLabel("匹配中…")
        root.addWidget(self._lbl_count)

        # Run the heavy _matches scan off the main thread so the tab
        # appears instantly; _on_populate_done fills tables on return.
        self._populate_worker = _FileListPopulateWorker(
            self._label, self._mode, self._diff_entries, parent=self
        )
        self._populate_worker.done.connect(self._on_populate_done)
        self._populate_worker.start()

    # ------------------------------------------------------------------
    def _on_populate_done(self, rows: list):
        """Called on main thread when the background scan finishes."""
        self._populate_worker = None
        matched_entries = [e for e, _ in rows]
        self._populate_table(rows)
        self._populate_dist(matched_entries)
        cnt = len(rows)
        total_delta = sum(
            (e.size_b or 0) - (e.size_a or 0)
            for e in matched_entries
        )
        self._lbl_count.setText(
            f"共 {cnt} 个文件　　主文件总大小变化：{_fmt_delta(total_delta) if total_delta != 0 else '±0'}"
        )

    def _populate_table(self, rows):
        tbl = self._tbl
        tbl.setUpdatesEnabled(False)
        tbl.setRowCount(len(rows))
        try:
            for row_idx, (entry, matched) in enumerate(rows):
                path_text = getattr(entry, "rel_path", None) or entry.path_a or ""
                item_path = QTableWidgetItem(path_text)
                item_path.setToolTip(str(entry.path_a or ""))
                item_path.setData(Qt.ItemDataRole.UserRole, entry)
                tbl.setItem(row_idx, 0, item_path)
                tbl.setItem(row_idx, 1, QTableWidgetItem("  |  ".join(matched)))
                delta = (entry.size_b or 0) - (entry.size_a or 0)
                delta_text = _fmt_delta(delta) if entry.size_a or entry.size_b else "—"
                item_delta = QTableWidgetItem(delta_text)
                item_delta.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
                if delta > 0:
                    item_delta.setForeground(QBrush(_C_LINE_POS))
                elif delta < 0:
                    item_delta.setForeground(QBrush(_C_LINE_NEG))
                tbl.setItem(row_idx, 2, item_delta)
                tbl.setItem(row_idx, 3, QTableWidgetItem(entry.diff_summary or ""))
        finally:
            tbl.setUpdatesEnabled(True)

    # ------------------------------------------------------------------
    def _populate_dist(self, matched_entries):
        from collections import defaultdict

        ext_stats: dict = defaultdict(lambda: dict(count=0, size_a=0, size_b=0))
        for e in matched_entries:
            ext_sizes = getattr(e, 'ext_sizes', None) or {}
            diff_exts = set(e.note.split()) if e.note else set()
            for ext, (sa, sb) in ext_sizes.items():
                if ext in diff_exts:
                    ext_stats[ext]['count'] += 1
                    ext_stats[ext]['size_a'] += sa
                    ext_stats[ext]['size_b'] += sb

        sorted_exts = _sort_exts(ext_stats.keys())
        tbl = self._dist_table
        tbl.setColumnCount(5)
        tbl.setHorizontalHeaderLabels(["类型", "差异文件数", "左侧大小", "右侧大小", "大小变化"])
        tbl.setRowCount(len(sorted_exts))
        dh = tbl.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for c in range(1, 5):
            dh.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)

        def _item(text, align=Qt.AlignmentFlag.AlignCenter):
            it = QTableWidgetItem(text)
            it.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | align)
            return it

        for row_idx, ext in enumerate(sorted_exts):
            d = ext_stats[ext]
            delta = d['size_b'] - d['size_a']
            tbl.setItem(row_idx, 0, _item(f'.{ext}', Qt.AlignmentFlag.AlignLeft))
            tbl.setItem(row_idx, 1, _item(str(d['count'])))
            tbl.setItem(row_idx, 2, _item(_fmt_size(d['size_a']), Qt.AlignmentFlag.AlignRight))
            tbl.setItem(row_idx, 3, _item(_fmt_size(d['size_b']), Qt.AlignmentFlag.AlignRight))
            delta_text = _fmt_delta(delta) if delta != 0 else "±0"
            it_d = _item(delta_text, Qt.AlignmentFlag.AlignRight)
            if delta > 0:
                it_d.setForeground(QBrush(_C_LINE_POS))
            elif delta < 0:
                it_d.setForeground(QBrush(_C_LINE_NEG))
            tbl.setItem(row_idx, 4, it_d)

        row_h = 24
        header_h = tbl.horizontalHeader().height()
        tbl.setMaximumHeight(header_h + row_h * len(sorted_exts) + 4)

    # ------------------------------------------------------------------
    def _matches(self, entry) -> list[str]:
        sections = _parse_summary(entry.diff_summary)
        matched = []
        if self._mode == "section":
            for sec, cnt, detail in sections:
                cat = _section_category(sec)
                if cat == self._label:
                    matched.append(sec + (f" ({cnt}: {detail})" if detail else f" ({cnt})"))
        else:
            for sec, cnt, detail in sections:
                cat = _section_category(sec)
                names = _extract_field_names(detail, cat)
                if self._label in names:
                    matched.append(f"{sec} → {self._label}")
        return matched

    def _on_double_click(self, item):
        path_item = self._tbl.item(item.row(), 0)
        if path_item is None:
            return
        entry = path_item.data(Qt.ItemDataRole.UserRole)
        if entry and getattr(entry, "path_a", None) and getattr(entry, "path_b", None):
            matched = self._matches(entry)
            section = ""
            if matched:
                raw = matched[0]
                section = raw.split(" → ")[0].strip() if " → " in raw else raw.split(" (")[0].strip()
            self.compare_requested_at.emit(entry.path_a, entry.path_b, section)
        else:
            QApplication.clipboard().setText(path_item.text())


# ── background data worker ────────────────────────────────────────────

class _TabDataWorker(QThread):
    """Compute tab data off the main thread; emit result dict via `done`."""
    done = pyqtSignal(dict)

    def __init__(self, tab_kind: str, entries, diff_entries,
                 sec_mode: str = "count", fld_mode: str = "count", parent=None):
        super().__init__(parent)
        self._kind        = tab_kind
        self._entries     = entries
        self._diff_entries = diff_entries
        self._sec_mode    = sec_mode
        self._fld_mode    = fld_mode

    def run(self):
        try:
            data = self._compute()
        except Exception as exc:
            import traceback; traceback.print_exc()
            data = {"error": str(exc)}
        self.done.emit(data)

    def _compute(self) -> dict:
        from collections import defaultdict

        if self._kind == "ext":
            stats: dict = defaultdict(lambda: dict(diff=0, left_only=0, right_only=0,
                                                    size_a=0, size_b=0))
            for e in self._entries:
                ext_sizes = getattr(e, 'ext_sizes', None) or {}
                if not ext_sizes:
                    ext = e.rel_path.rsplit('.', 1)[-1].lower() if '.' in e.rel_path else '?'
                    ext_sizes = {ext: (e.size_a, e.size_b)}
                diff_exts = set(e.note.split()) if e.note else set()
                for ext, (sa, sb) in ext_sizes.items():
                    row = stats[ext]
                    if e.status == 'diff':
                        if ext in diff_exts:
                            row['diff'] += 1; row['size_a'] += sa; row['size_b'] += sb
                    elif e.status == 'left_only':
                        if sa > 0: row['left_only'] += 1; row['size_a'] += sa
                    elif e.status == 'right_only':
                        if sb > 0: row['right_only'] += 1; row['size_b'] += sb

            sorted_exts = _sort_exts(stats.keys())
            total_sa = total_sb = total_diff = total_left = total_right = 0
            for ext in sorted_exts:
                d = stats[ext]
                total_sa += d['size_a']; total_sb += d['size_b']
                total_diff += d['diff']; total_left += d['left_only']; total_right += d['right_only']
            return dict(sorted_exts=sorted_exts, stats=dict(stats),
                        total_sa=total_sa, total_sb=total_sb, total_diff=total_diff,
                        total_left=total_left, total_right=total_right)

        elif self._kind == "reason":
            sorted_reasons, ext_order, stats = _build_reason_ext_stats(self._diff_entries)
            return dict(sorted_reasons=sorted_reasons, ext_order=ext_order, stats=stats)

        elif self._kind == "charts":
            mode_s = self._sec_mode
            mode_f = self._fld_mode
            total_diff = len(self._diff_entries)
            total_size = _total_diff_size_b(self._diff_entries)

            # section counter
            sec_counter, fld_counter = (
                _build_counters_file(self._diff_entries) if mode_s == "file"
                else _build_counters_size(self._diff_entries) if mode_s == "size"
                else _build_counters(self._diff_entries)
            )
            sec_items = sec_counter.most_common()

            # field counter (may need separate build if modes differ)
            if mode_f == mode_s:
                fld_items = fld_counter.most_common()
            else:
                _, fld_counter2 = (
                    _build_counters_file(self._diff_entries) if mode_f == "file"
                    else _build_counters_size(self._diff_entries) if mode_f == "size"
                    else _build_counters(self._diff_entries)
                )
                fld_counter = fld_counter2
                fld_items = fld_counter.most_common()

            if fld_items:
                if mode_f == "file":
                    lbl_to_ids, _ = _build_label_file_info(self._diff_entries)
                    grouped = _build_grouped_fld_items(fld_counter, lbl_to_ids)
                elif mode_f == "size":
                    lbl_to_ids, esizes = _build_label_file_info(self._diff_entries)
                    grouped = _build_grouped_fld_items(fld_counter, lbl_to_ids, esizes)
                else:
                    grouped = _build_grouped_fld_items(fld_counter)
            else:
                grouped = []

            return dict(sec_mode=mode_s, fld_mode=mode_f,
                        sec_items=sec_items, fld_items=fld_items, grouped=grouped,
                        total_diff=total_diff, total_size=total_size)

        return {}


# ── main page (embeddable widget) ─────────────────────────────────────

class DiffStatsPage(QWidget):
    """Aggregate statistics & visualisation for a folder comparison scan.

    Designed to be embedded as a workspace tab in MainWindow via _add_tool_page.
    """

    compare_requested    = pyqtSignal(str, str)      # (path_a, path_b)
    compare_requested_at = pyqtSignal(str, str, str)  # (path_a, path_b, section)
    close_ready          = pyqtSignal()               # for _add_tool_page protocol

    # Fixed tab indices
    _TAB_OVERVIEW = 0
    _TAB_EXT      = 1
    _TAB_REASON   = 2
    _TAB_SECTION  = 3
    _TAB_FIELD    = 4

    def __init__(self, entries, parent=None):
        super().__init__(parent)
        self._entries      = entries
        self._diff_entries = [e for e in entries if e.status == 'diff']
        self._filled: set  = set()   # tabs whose data computation is done/started
        self._workers: dict = {}     # tab_index → QThread (kept alive until finished)
        self._build_ui()
        self._fill_tab(self._TAB_OVERVIEW)

    def begin_close(self) -> bool:
        """Stop tab background workers before the page is destroyed.

        The workers are pure-Python computations — they can't be interrupted,
        but we disconnect their ``done`` signal so that any in-flight result
        is silently dropped instead of being delivered to a destroyed widget.
        """
        for worker in list(self._workers.values()):
            if isinstance(worker, QThread):
                try:
                    worker.done.disconnect()
                except RuntimeError:
                    pass
        # Also cancel the _FileListPopulateWorker on any open file-list tabs.
        for i in range(self._tabs.count()):
            w = self._tabs.widget(i)
            if isinstance(w, _FileListWidget) and getattr(w, '_populate_worker', None):
                try:
                    w._populate_worker.done.disconnect()
                except RuntimeError:
                    pass
        return True

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(0)

        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(_TAB_QSS.format(color=_TAB_COLORS['overview']))
        self._tabs.tabBar().setIconSize(QSize(14, 14))
        self._tabs.setTabsClosable(True)
        self._tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        self._tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self._tabs)

        # Block signals while building tabs so currentChanged doesn't fire
        # for each addTab, and disable updates to skip per-tab repaints.
        # We manually call _fill_tab(TAB_OVERVIEW) in __init__ after build.
        self._tabs.blockSignals(True)
        self._tabs.setUpdatesEnabled(False)

        # ── Tab 0: 概览 ──────────────────────────────────────────────
        overview_w = QWidget()
        ov_lay = QVBoxLayout(overview_w)
        ov_lay.setContentsMargins(8, 8, 8, 8)
        ov_lay.setSpacing(6)

        self._overview_table = QTableWidget()
        self._overview_table.setColumnCount(8)
        self._overview_table.setHorizontalHeaderLabels(
            ["类型", "总文件数", "差异", "仅左侧", "仅右侧", "相同", "左侧总大小", "右侧总大小"]
        )
        self._overview_table.setRowCount(2)
        self._overview_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._overview_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._overview_table.verticalHeader().setVisible(False)
        oh = self._overview_table.horizontalHeader()
        oh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, 8):
            oh.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        self._overview_table.setFixedHeight(
            self._overview_table.horizontalHeader().height() + 36 * 2
        )
        ov_lay.addWidget(self._overview_table)
        ov_lay.addStretch(1)
        self._tabs.addTab(overview_w, _make_icon('overview'), "概览")

        # ── Tab 1: 文件类型分布 ───────────────────────────────────────
        ext_w = QWidget()
        ext_lay = QVBoxLayout(ext_w)
        ext_lay.setContentsMargins(8, 8, 8, 8)
        ext_lay.setSpacing(4)

        self._ext_table = QTableWidget()
        self._ext_table.setColumnCount(7)
        self._ext_table.setItemDelegate(
            OutlineSelectionDelegate(self._ext_table))
        self._ext_table.setHorizontalHeaderLabels(
            ["类型", "差异数", "仅左侧", "仅右侧", "左侧大小", "右侧大小", "大小变化"]
        )
        self._ext_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._ext_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._ext_table.verticalHeader().setVisible(False)
        self._ext_table.setAlternatingRowColors(True)
        eh = self._ext_table.horizontalHeader()
        eh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, 7):
            eh.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        ext_lay.addWidget(self._ext_table, 1)
        self._tabs.addTab(ext_w, _make_icon('ext'), "文件类型分布")

        # ── Tab 2: 变更原因分析 ───────────────────────────────────────
        reason_w = QWidget()
        reason_lay = QVBoxLayout(reason_w)
        reason_lay.setContentsMargins(8, 8, 8, 8)
        reason_lay.setSpacing(4)

        hint_r = QLabel("← 点击行查看涉及文件（将在新 Tab 中打开）")
        reason_lay.addWidget(hint_r)

        self._reason_table = QTableWidget()
        self._reason_table.setItemDelegate(
            OutlineSelectionDelegate(self._reason_table))
        self._reason_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._reason_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._reason_table.verticalHeader().setVisible(False)
        self._reason_table.setAlternatingRowColors(True)
        self._reason_table.cellClicked.connect(self._on_reason_row_clicked)
        reason_lay.addWidget(self._reason_table, 1)
        self._tabs.addTab(reason_w, _make_icon('reason'), "变更原因分析")

        # ── Tab 3: Section 频率 ───────────────────────────────────────
        sec_w = QWidget()
        sec_lay = QVBoxLayout(sec_w)
        sec_lay.setContentsMargins(8, 8, 8, 8)
        sec_lay.setSpacing(4)

        sec_top = QHBoxLayout()
        lbl_sec = QLabel("Section 类型频率　← 点击查看涉及文件")
        f = lbl_sec.font(); f.setBold(True); lbl_sec.setFont(f)
        sec_top.addWidget(lbl_sec)
        sec_top.addStretch(1)

        self._sec_mode = "count"
        self._sec_btn_group = QButtonGroup(sec_w)
        self._sec_btn_group.setExclusive(True)
        for label, mode in [("频次", "count"), ("主文件数", "file"), ("大小影响", "size")]:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFixedHeight(24)
            btn.setChecked(mode == "count")
            btn.setProperty("chartMode", mode)
            btn.setStyleSheet(
                "QPushButton { padding: 2px 10px; border: 1px solid #B0B0B0; border-radius: 4px; }"
                "QPushButton:checked { background: #4A90D9; color: white; border-color: #4A90D9; }"
            )
            self._sec_btn_group.addButton(btn)
            sec_top.addWidget(btn)

        sec_lay.addLayout(sec_top)

        self._sec_scroll = QScrollArea()
        self._sec_scroll.setWidgetResizable(True)
        self._sec_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sec_lay.addWidget(self._sec_scroll, 1)
        self._tabs.addTab(sec_w, _make_icon('section'), "Section 频率")

        self._sec_btn_group.buttonClicked.connect(self._on_sec_mode_changed)

        # ── Tab 4: 字段频率 ───────────────────────────────────────────
        fld_w = QWidget()
        fld_lay = QVBoxLayout(fld_w)
        fld_lay.setContentsMargins(8, 8, 8, 8)
        fld_lay.setSpacing(4)

        fld_top = QHBoxLayout()
        self._lbl_field = QLabel("Detail 字段名频率")
        f2 = self._lbl_field.font(); f2.setBold(True); self._lbl_field.setFont(f2)
        fld_top.addWidget(self._lbl_field)
        fld_top.addStretch(1)

        self._fld_mode = "count"
        self._fld_btn_group = QButtonGroup(fld_w)
        self._fld_btn_group.setExclusive(True)
        for label, mode in [("频次", "count"), ("主文件数", "file"), ("大小影响", "size")]:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFixedHeight(24)
            btn.setChecked(mode == "count")
            btn.setProperty("chartMode", mode)
            btn.setStyleSheet(
                "QPushButton { padding: 2px 10px; border: 1px solid #B0B0B0; border-radius: 4px; }"
                "QPushButton:checked { background: #5BADB0; color: white; border-color: #5BADB0; }"
            )
            self._fld_btn_group.addButton(btn)
            fld_top.addWidget(btn)

        btn_export_fld = QPushButton("导出 JSON")
        btn_export_fld.setFixedHeight(24)
        btn_export_fld.setStyleSheet(
            "QPushButton { padding: 2px 10px; border: 1px solid #B0B0B0; border-radius: 4px; }"
            "QPushButton:hover { background: #E8F4E8; border-color: #6AAD6A; }"
        )
        btn_export_fld.clicked.connect(self._export_fld_json)
        fld_top.addWidget(btn_export_fld)

        btn_export_fld_csv = QPushButton("导出选中行 JSON")
        btn_export_fld_csv.setFixedHeight(24)
        btn_export_fld_csv.setToolTip("将选中的字段行（含涉及文件路径）导出为 JSON；不选则导出全部")
        btn_export_fld_csv.setStyleSheet(
            "QPushButton { padding: 2px 10px; border: 1px solid #B0B0B0; border-radius: 4px; }"
            "QPushButton:hover { background: #E8F0FA; border-color: #5BADB0; }"
        )
        btn_export_fld_csv.clicked.connect(self._export_fld_csv)
        fld_top.addWidget(btn_export_fld_csv)
        self._btn_export_fld_csv = btn_export_fld_csv

        fld_lay.addLayout(fld_top)

        self._fld_scroll = QScrollArea()
        self._fld_scroll.setWidgetResizable(True)
        self._fld_scroll.setFrameShape(QFrame.Shape.NoFrame)
        fld_lay.addWidget(self._fld_scroll, 1)
        self._tabs.addTab(fld_w, _make_icon('field'), "字段频率")

        self._fld_btn_group.buttonClicked.connect(self._on_fld_mode_changed)

        # hide close buttons on the 5 fixed tabs
        for i in range(5):
            self._tabs.tabBar().setTabButton(i, QTabBar.ButtonPosition.RightSide, None)
            self._tabs.tabBar().setTabButton(i, QTabBar.ButtonPosition.LeftSide, None)

        # Restore normal updates and signals now that all fixed tabs exist.
        self._tabs.setUpdatesEnabled(True)
        self._tabs.blockSignals(False)

    # ------------------------------------------------------------------
    def _on_tab_changed(self, index: int):
        """Update tab bar colour and lazily populate the tab on first visit."""
        with profile_block(f"DiffStats._on_tab_changed/{index}", tag="perf"):
            kind_map = {
                self._TAB_OVERVIEW: 'overview',
                self._TAB_EXT:      'ext',
                self._TAB_REASON:   'reason',
                self._TAB_SECTION:  'section',
                self._TAB_FIELD:    'field',
            }
            color = _TAB_COLORS.get(kind_map.get(index, ''), _TAB_COLORS['files'])
            # setStyleSheet re-parses the QSS string every call (~3ms each).
            # Skip the call when the colour hasn't actually changed.
            if color != getattr(self, '_current_tab_color', None):
                self._current_tab_color = color
                self._tabs.setStyleSheet(_TAB_QSS.format(color=color))
            self._fill_tab(index)

    def _fill_tab(self, index: int):
        """Fill a tab the first time it is visited.

        Overview (Tab 0) is cheap enough to run on the main thread.
        All other tabs kick off a background worker so the UI stays responsive.
        """
        if index in self._filled:
            return
        self._filled.add(index)

        if index == self._TAB_OVERVIEW:
            self._fill_overview()
            return

        # Show a loading placeholder immediately so the tab feels responsive.
        tab_widget = self._tabs.widget(index)
        loading_lbl = QLabel("加载中…")
        loading_lbl.setObjectName("_loading_lbl")
        loading_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if tab_widget and tab_widget.layout():
            tab_widget.layout().addWidget(loading_lbl)

        if index == self._TAB_EXT:
            worker = _TabDataWorker("ext", self._entries, self._diff_entries)
            worker.done.connect(lambda data, idx=index: self._on_tab_data_ready(idx, data))
        elif index == self._TAB_REASON:
            worker = _TabDataWorker("reason", self._entries, self._diff_entries)
            worker.done.connect(lambda data, idx=index: self._on_tab_data_ready(idx, data))
        elif index in (self._TAB_SECTION, self._TAB_FIELD):
            # Both charts share the same computation; only run it once.
            other = self._TAB_FIELD if index == self._TAB_SECTION else self._TAB_SECTION
            self._filled.add(other)   # prevent double-start
            worker = _TabDataWorker("charts", self._entries, self._diff_entries,
                                    sec_mode=self._sec_mode, fld_mode=self._fld_mode)
            worker.done.connect(lambda data, idx=index: self._on_tab_data_ready(idx, data))
        else:
            return

        self._workers[index] = worker
        worker.finished.connect(lambda idx=index: self._workers.pop(idx, None))
        worker.start()

    def _on_tab_data_ready(self, index: int, data: dict):
        """Called from the main thread when a background tab worker finishes."""
        # Remove the loading placeholder.
        tab_widget = self._tabs.widget(index)
        if tab_widget and tab_widget.layout():
            lbl = tab_widget.findChild(QLabel, "_loading_lbl")
            if lbl:
                tab_widget.layout().removeWidget(lbl)
                lbl.deleteLater()

        if index == self._TAB_EXT:
            self._fill_ext_table_from(data)
        elif index == self._TAB_REASON:
            self._fill_reason_table_from(data)
        elif index in (self._TAB_SECTION, self._TAB_FIELD):
            self._fill_charts_from(data)

    # ------------------------------------------------------------------
    @timeit(tag="perf")
    def _fill_ext_table_from(self, data: dict):
        """Populate the extension table from pre-computed data (main thread only)."""
        sorted_exts  = data['sorted_exts']
        stats        = data['stats']
        total_sa     = data['total_sa']
        total_sb     = data['total_sb']
        total_diff   = data['total_diff']
        total_left   = data['total_left']
        total_right  = data['total_right']

        tbl = self._ext_table
        tbl.setUpdatesEnabled(False)
        tbl.setRowCount(len(sorted_exts) + 1)
        try:
            for row_idx, ext in enumerate(sorted_exts):
                d = stats[ext]
                delta = d['size_b'] - d['size_a']

                def _item(text, align=Qt.AlignmentFlag.AlignCenter):
                    it = QTableWidgetItem(text)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | align)
                    return it

                tbl.setItem(row_idx, 0, _item(f'.{ext}', Qt.AlignmentFlag.AlignLeft))
                tbl.setItem(row_idx, 1, _item(str(d['diff'])))
                tbl.setItem(row_idx, 2, _item(str(d['left_only'])))
                tbl.setItem(row_idx, 3, _item(str(d['right_only'])))
                tbl.setItem(row_idx, 4, _item(_fmt_size(d['size_a']), Qt.AlignmentFlag.AlignRight))
                tbl.setItem(row_idx, 5, _item(_fmt_size(d['size_b']), Qt.AlignmentFlag.AlignRight))

                delta_text = _fmt_delta(delta) if delta != 0 else "±0"
                it_delta = _item(delta_text, Qt.AlignmentFlag.AlignRight)
                if delta > 0:
                    it_delta.setForeground(QBrush(_C_LINE_POS))
                elif delta < 0:
                    it_delta.setForeground(QBrush(_C_LINE_NEG))
                tbl.setItem(row_idx, 6, it_delta)

            # Summary row
            sum_row = len(sorted_exts)
            total_delta = total_sb - total_sa

            def _sum_item(text, align=Qt.AlignmentFlag.AlignCenter):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | align)
                it.setBackground(QColor("#E8EDF2"))
                f = it.font(); f.setBold(True); it.setFont(f)
                return it

            tbl.setItem(sum_row, 0, _sum_item("合计", Qt.AlignmentFlag.AlignLeft))
            tbl.setItem(sum_row, 1, _sum_item(str(total_diff)))
            tbl.setItem(sum_row, 2, _sum_item(str(total_left)))
            tbl.setItem(sum_row, 3, _sum_item(str(total_right)))
            tbl.setItem(sum_row, 4, _sum_item(_fmt_size(total_sa), Qt.AlignmentFlag.AlignRight))
            tbl.setItem(sum_row, 5, _sum_item(_fmt_size(total_sb), Qt.AlignmentFlag.AlignRight))
            it_total_delta = _sum_item(
                _fmt_delta(total_delta) if total_delta != 0 else "±0",
                Qt.AlignmentFlag.AlignRight
            )
            if total_delta > 0:
                it_total_delta.setForeground(QBrush(_C_LINE_POS))
            elif total_delta < 0:
                it_total_delta.setForeground(QBrush(_C_LINE_NEG))
            tbl.setItem(sum_row, 6, it_total_delta)
        finally:
            tbl.setUpdatesEnabled(True)

    # ------------------------------------------------------------------
    @timeit(tag="perf")
    def _fill_reason_table_from(self, data: dict):
        """Populate the reason table from pre-computed data (main thread only)."""
        sorted_reasons = data['sorted_reasons']
        ext_order      = data['ext_order']
        stats          = data['stats']

        headers = ["变更原因", "涉及文件数"]
        for ext in ext_order:
            headers += [f".{ext} 差异数", f".{ext} 大小Δ"]
        headers.append("总大小Δ")

        tbl = self._reason_table
        tbl.setColumnCount(len(headers))
        tbl.setHorizontalHeaderLabels(headers)
        rh = tbl.horizontalHeader()
        rh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        rh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        for c in range(2, len(headers) - 1):
            rh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.ResizeToContents)
        tbl.setColumnWidth(0, 220)

        self._reason_rows: list[str] = []

        def _item(text, align=Qt.AlignmentFlag.AlignCenter):
            it = QTableWidgetItem(text)
            it.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | align)
            return it

        def _delta_item(delta):
            text = _fmt_delta(delta) if delta != 0 else "±0"
            it = _item(text, Qt.AlignmentFlag.AlignRight)
            if delta > 0:
                it.setForeground(QBrush(_C_LINE_POS))
            elif delta < 0:
                it.setForeground(QBrush(_C_LINE_NEG))
            return it

        tbl.setUpdatesEnabled(False)
        tbl.setRowCount(len(sorted_reasons))
        try:
            for row_idx, reason in enumerate(sorted_reasons):
                self._reason_rows.append(reason)
                d = stats[reason]
                total_delta = sum(
                    d['ext_size_b'][x] - d['ext_size_a'][x] for x in ext_order
                )
                col = 0
                tbl.setItem(row_idx, col, _item(reason, Qt.AlignmentFlag.AlignLeft)); col += 1
                tbl.setItem(row_idx, col, _item(str(d['count']))); col += 1
                for ext in ext_order:
                    diff_cnt = d['ext_diff_count'].get(ext, 0)
                    delta    = d['ext_size_b'][ext] - d['ext_size_a'][ext]
                    tbl.setItem(row_idx, col, _item(str(diff_cnt))); col += 1
                    tbl.setItem(row_idx, col, _delta_item(delta)); col += 1
                tbl.setItem(row_idx, col, _delta_item(total_delta))
        finally:
            tbl.setUpdatesEnabled(True)

    # ------------------------------------------------------------------
    @timeit(tag="perf")
    def _fill_charts_from(self, data: dict):
        """Populate both chart tabs from pre-computed data (main thread only)."""
        self._fill_sec_chart_from(data)
        self._fill_fld_chart_from(data)

    def _on_reason_row_clicked(self, row: int, col: int):
        if not hasattr(self, '_reason_rows') or row >= len(self._reason_rows):
            return
        reason = self._reason_rows[row]
        self._show_file_list(reason, "section")

    # ------------------------------------------------------------------
    @timeit(tag="perf")
    def _fill_overview(self):
        entries  = self._entries
        total    = len(entries)
        diffs    = sum(1 for e in entries if e.status == 'diff')
        l_only   = sum(1 for e in entries if e.status == 'left_only')
        r_only   = sum(1 for e in entries if e.status == 'right_only')
        same     = total - diffs - l_only - r_only

        # umap-specific: a map is fully identical only when status == 'same'
        # (meaning the umap + every sidecar were byte-for-byte equal)
        umap_entries = [e for e in entries if e.rel_path.lower().endswith('.umap')]
        umap_total  = len(umap_entries)
        umap_diffs  = sum(1 for e in umap_entries if e.status == 'diff')
        umap_l_only = sum(1 for e in umap_entries if e.status == 'left_only')
        umap_r_only = sum(1 for e in umap_entries if e.status == 'right_only')
        umap_same   = umap_total - umap_diffs - umap_l_only - umap_r_only

        def _ext_totals(subset):
            sa = sb = 0
            for e in subset:
                ext_sizes = getattr(e, 'ext_sizes', None) or {}
                if ext_sizes:
                    for _sa, _sb in ext_sizes.values():
                        sa += _sa
                        sb += _sb
                else:
                    sa += e.size_a
                    sb += e.size_b
            return sa, sb

        total_size_a, total_size_b = _ext_totals(entries)
        umap_size_a,  umap_size_b  = _ext_totals(umap_entries)

        tbl = self._overview_table
        tbl.setUpdatesEnabled(False)
        try:
            def _item(text, color=None, bold=False):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
                if color:
                    it.setBackground(color)
                if bold:
                    f = it.font(); f.setBold(True); it.setFont(f)
                return it

            # Row 0: all entries
            tbl.setItem(0, 0, _item("全部",       bold=True))
            tbl.setItem(0, 1, _item(str(total)))
            tbl.setItem(0, 2, _item(str(diffs),  _C_DIFF))
            tbl.setItem(0, 3, _item(str(l_only), _C_LEFT))
            tbl.setItem(0, 4, _item(str(r_only), _C_RIGHT))
            tbl.setItem(0, 5, _item(str(same),   _C_SAME))
            tbl.setItem(0, 6, _item(_fmt_size(total_size_a)))
            tbl.setItem(0, 7, _item(_fmt_size(total_size_b)))

            # Row 1: umap entries only (umap + its sidecars all must match to be "same")
            tbl.setItem(1, 0, _item(".umap",      bold=True))
            tbl.setItem(1, 1, _item(str(umap_total)))
            tbl.setItem(1, 2, _item(str(umap_diffs),  _C_DIFF))
            tbl.setItem(1, 3, _item(str(umap_l_only), _C_LEFT))
            tbl.setItem(1, 4, _item(str(umap_r_only), _C_RIGHT))
            tbl.setItem(1, 5, _item(str(umap_same),   _C_SAME))
            tbl.setItem(1, 6, _item(_fmt_size(umap_size_a)))
            tbl.setItem(1, 7, _item(_fmt_size(umap_size_b)))
        finally:
            tbl.setUpdatesEnabled(True)

    # ------------------------------------------------------------------
    def _fill_charts(self):
        # kept as a no-op fallback; actual work is done via _fill_charts_from
        pass

    def _on_sec_mode_changed(self, btn):
        mode = btn.property("chartMode")
        if mode and mode != self._sec_mode:
            self._sec_mode = mode
            if self._TAB_SECTION in self._filled:
                # Disconnect any still-running worker so its stale result is
                # dropped, then remove it from _workers before storing the new
                # one (prevents the old finished-lambda from evicting the new
                # worker when it fires).
                old = self._workers.pop('sec_mode', None)
                if old:
                    try:
                        old.done.disconnect()
                    except RuntimeError:
                        pass
                worker = _TabDataWorker("charts", self._entries, self._diff_entries,
                                        sec_mode=mode, fld_mode=self._fld_mode)
                worker.done.connect(lambda data: self._fill_sec_chart_from(data))
                self._workers['sec_mode'] = worker
                # Identity check: only pop if _this_ worker is still current.
                worker.finished.connect(
                    lambda w=worker: self._workers.pop('sec_mode', None)
                    if self._workers.get('sec_mode') is w else None
                )
                worker.start()

    def _on_fld_mode_changed(self, btn):
        mode = btn.property("chartMode")
        if mode and mode != self._fld_mode:
            self._fld_mode = mode
            if self._TAB_FIELD in self._filled:
                old = self._workers.pop('fld_mode', None)
                if old:
                    try:
                        old.done.disconnect()
                    except RuntimeError:
                        pass
                worker = _TabDataWorker("charts", self._entries, self._diff_entries,
                                        sec_mode=self._sec_mode, fld_mode=mode)
                worker.done.connect(lambda data: self._fill_fld_chart_from(data))
                self._workers['fld_mode'] = worker
                worker.finished.connect(
                    lambda w=worker: self._workers.pop('fld_mode', None)
                    if self._workers.get('fld_mode') is w else None
                )
                worker.start()

    def _get_sec_fld_counters(self, mode: str) -> tuple:
        if mode == "file":
            return _build_counters_file(self._diff_entries)
        elif mode == "size":
            return _build_counters_size(self._diff_entries)
        else:
            return _build_counters(self._diff_entries)

    def _mode_label(self, mode: str) -> str:
        return {
            "count": "出现频次",
            "file":  "涉及主文件数 (uasset/umap)",
            "size":  "涉及文件总大小",
        }[mode]

    def _fmt_value(self, mode: str, value: int) -> str:
        if mode == "size":
            return _fmt_size(value)
        return str(value)

    @timeit(tag="perf")
    def _fill_sec_chart_from(self, data: dict):
        mode      = data.get('sec_mode', 'count')
        sec_items = data.get('sec_items', [])
        total_diff = data.get('total_diff', 0)
        total_size = data.get('total_size', 0)

        def _make_fmt(m, tot):
            if m == "file" and tot:
                return lambda v: f"{v} ({v / tot * 100:.1f}%)"
            elif m == "size" and tot:
                return lambda v: f"{_fmt_size(v)} ({v / tot * 100:.1f}%)"
            return None

        fmt = _make_fmt(mode, total_diff if mode == "file" else total_size)

        if sec_items:
            chart = _BarChart(
                sec_items,
                bar_color=_C_BAR_SEC,
                value_formatter=fmt,
            )
            chart.setMinimumHeight(len(sec_items) * _BarChart._ROW_H + 16)
            chart.item_clicked.connect(
                lambda label, _cnt: self._show_file_list(label, "section")
            )
            self._sec_scroll.setWidget(chart)
        else:
            lbl = QLabel("无 Section 数据")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._sec_scroll.setWidget(lbl)

    @timeit(tag="perf")
    def _fill_fld_chart_from(self, data: dict):
        mode      = data.get('fld_mode', 'count')
        fld_items = data.get('fld_items', [])
        grouped   = data.get('grouped', [])
        total_fields = len(fld_items)
        total_diff = data.get('total_diff', 0)
        total_size = data.get('total_size', 0)

        def _make_fmt(m, tot):
            if m == "file" and tot:
                return lambda v: f"{v} ({v / tot * 100:.1f}%)"
            elif m == "size" and tot:
                return lambda v: f"{_fmt_size(v)} ({v / tot * 100:.1f}%)"
            return None

        fmt = _make_fmt(mode, total_diff if mode == "file" else total_size)

        mode_desc = self._mode_label(mode)
        self._lbl_field.setText(
            f"Detail 字段名频率（{mode_desc}，共 {total_fields} 种）　← 勾选后导出 / 点击查看文件"
        )
        self._fld_chart = None
        # Reset export button if chart data is being replaced (mode changed)
        btn = getattr(self, '_btn_export_fld_csv', None)
        if btn and btn.text() != "导出选中行 JSON":
            btn.setText("导出选中行 JSON")
        if grouped:
            chart2 = _GroupedBarChart(
                grouped,
                bar_color=_C_BAR_FLD,
                value_formatter=fmt,
                show_index=True,
            )
            chart2.item_clicked.connect(
                lambda label, _cnt: self._show_file_list(label, "field")
            )
            self._fld_chart = chart2
            self._fld_scroll.setWidget(chart2)
        else:
            lbl2 = QLabel("无字段数据（仅二进制差异或未解析）")
            lbl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._fld_scroll.setWidget(lbl2)

    # ------------------------------------------------------------------
    def _on_tab_close_requested(self, index: int):
        if index >= 5:
            self._tabs.removeTab(index)

    # ------------------------------------------------------------------
    def _show_file_list(self, label: str, mode: str):
        # Reuse existing tab if same label+mode already open
        for i in range(self._tabs.count()):
            w = self._tabs.widget(i)
            if isinstance(w, _FileListWidget) and w._label == label and w._mode == mode:
                self._tabs.setCurrentIndex(i)
                return

        kind = "Section" if mode == "section" else "字段"
        title = f"{kind}: {label[:20]}{'…' if len(label) > 20 else ''}"

        # Show a placeholder tab immediately so the click feels instant,
        # then build the real widget on the next event loop iteration.
        placeholder = QLabel("加载中…")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        idx = self._tabs.addTab(placeholder, _make_icon('files'), title)
        self._tabs.setCurrentIndex(idx)

        from PyQt6.QtCore import QTimer
        def _build():
            # Tab may have been closed before the timer fires
            if self._tabs.indexOf(placeholder) < 0:
                return
            widget = _FileListWidget(label, mode, self._diff_entries, parent=self._tabs)
            widget.compare_requested_at.connect(self.compare_requested_at)
            cur_idx = self._tabs.indexOf(placeholder)
            self._tabs.removeTab(cur_idx)
            new_idx = self._tabs.insertTab(cur_idx, widget, _make_icon('files'), title)
            self._tabs.setCurrentIndex(new_idx)
            placeholder.deleteLater()

        QTimer.singleShot(0, _build)

    def _build_fld_export_rows(self, mode: str) -> list:
        """Build export rows directly from the same grouped data shown in the chart.

        Reuses _build_grouped_fld_items (the same path as _fill_fld_chart) so
        the exported values exactly match what is displayed on screen.
        """
        _, fld_counter = self._get_sec_fld_counters(mode)

        total_diff = len(self._diff_entries)
        total_size = _total_diff_size_b(self._diff_entries)
        denom = total_diff if mode == "file" else total_size

        if mode == "file":
            lbl_to_ids, _ = _build_label_file_info(self._diff_entries)
            grouped = _build_grouped_fld_items(fld_counter, lbl_to_ids)
        elif mode == "size":
            lbl_to_ids, esizes = _build_label_file_info(self._diff_entries)
            grouped = _build_grouped_fld_items(fld_counter, lbl_to_ids, esizes)
        else:
            grouped = _build_grouped_fld_items(fld_counter)

        def _row(item):
            v = item["value"]
            pct = round(v / denom * 100, 2) if denom else 0.0
            r = {"field": item["label"], "value": v, "pct": pct}
            if item.get("kind") == "group":
                r["children"] = [_row({"kind": "child", **c}) for c in item["children"]]
            return r

        return [_row(item) for item in grouped]

    def _export_fld_csv(self):
        """将字段频率条形图中勾选的行（含涉及文件路径）导出为 JSON。

        第一次点击进入选择模式（显示勾选框），再次点击执行导出并退出选择模式。
        """
        from PyQt6.QtWidgets import QFileDialog, QMessageBox

        chart = getattr(self, '_fld_chart', None)
        if chart is None:
            QMessageBox.information(self, "导出", "字段频率数据尚未加载。")
            return

        # First click: enter select mode and show checkboxes
        if not chart._select_mode:
            chart.set_select_mode(True)
            btn = self.sender()
            if btn:
                btn.setText("确认导出 JSON")
            return

        # Second click: perform export
        checked = chart.get_checked_labels()
        if not checked:
            checked = [r["label"] for r in chart._rows]

        if not checked:
            chart.set_select_mode(False)
            btn = self.sender()
            if btn:
                btn.setText("导出选中行 JSON")
            return

        rows_out = []
        for field_label in checked:
            matched_files = []
            for entry in self._diff_entries:
                sections = _parse_summary(entry.diff_summary)
                for sec, cnt, detail in sections:
                    cat = _section_category(sec)
                    names = _extract_field_names(detail, cat)
                    if field_label in names:
                        matched_files.append({
                            "section":  sec,
                            "path_a":   getattr(entry, "path_a", "") or "",
                            "path_b":   getattr(entry, "path_b", "") or "",
                        })
                        break

            rows_out.append({
                "field":  field_label,
                "files":  matched_files,
            })

        save_path, _ = QFileDialog.getSaveFileName(
            self, "导出字段频率 JSON", "field_frequency_files.json",
            "JSON 文件 (*.json);;所有文件 (*)"
        )
        if not save_path:
            return

        try:
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(rows_out, f, ensure_ascii=False, indent=2)
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return

        # Exit select mode silently
        chart.set_select_mode(False)
        btn = self.sender()
        if btn:
            btn.setText("导出选中行 JSON")

    def _export_fld_json(self):
        """Export field frequency data (all three modes) to a JSON file."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox

        path, _ = QFileDialog.getSaveFileName(
            self, "导出字段频率 JSON", "field_frequency.json",
            "JSON 文件 (*.json)"
        )
        if not path:
            return

        # Use cached data if available, otherwise build on demand
        cache = getattr(self, '_fld_data_cache', {})
        count_rows = cache.get('count') or self._build_fld_export_rows('count')
        file_rows  = cache.get('file')  or self._build_fld_export_rows('file')
        size_rows  = cache.get('size')  or self._build_fld_export_rows('size')

        # Merge into a single list keyed by field label
        def _index(rows):
            idx = {}
            def _walk(items, parent=None):
                for r in items:
                    idx[r["field"]] = {"value": r["value"], "pct": r["pct"], "parent": parent}
                    for c in r.get("children", []):
                        _walk([c], parent=r["field"])
            _walk(items=rows)
            return idx

        cnt_idx  = _index(count_rows)
        file_idx = _index(file_rows)
        size_idx = _index(size_rows)

        all_fields = list(dict.fromkeys(
            list(cnt_idx) + list(file_idx) + list(size_idx)
        ))

        def _merged_row(label):
            c  = cnt_idx.get(label,  {})
            f  = file_idx.get(label, {})
            s  = size_idx.get(label, {})
            return {
                "field":       label,
                "count":       c.get("value", 0),
                "count_pct":   c.get("pct",   0.0),
                "file_count":  f.get("value", 0),
                "file_pct":    f.get("pct",   0.0),
                "size_mb":     round(s.get("value", 0) / 1048576, 3),
                "size_pct":    s.get("pct",   0.0),
            }

        # Rebuild grouped structure for export (use count ordering as base)
        parent_map: dict = {}   # parent_label → [child_labels]
        for r in count_rows:
            if "children" in r:
                parent_map[r["field"]] = [c["field"] for c in r["children"]]

        exported: list = []
        seen: set = set()
        for r in count_rows:
            label = r["field"]
            seen.add(label)
            row = _merged_row(label)
            if label in parent_map:
                row["children"] = [_merged_row(cl) for cl in parent_map[label]]
                for cl in parent_map[label]:
                    seen.add(cl)
            exported.append(row)
        # append any labels that only appear in file/size modes
        for label in all_fields:
            if label not in seen:
                exported.append(_merged_row(label))

        export_data = {
            "meta": {
                "total_diff_files": len(self._diff_entries),
                "total_size_mb":    round(_total_diff_size_b(self._diff_entries) / 1048576, 3),
                "field_count":      len(exported),
            },
            "fields": exported,
        }

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(export_data, f, ensure_ascii=False, indent=2)
            QMessageBox.information(self, "导出成功",
                                    f"已导出 {len(exported)} 条字段频率数据\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))

    def _close_files_tab(self, idx: int):
        if idx >= 5:
            self._tabs.removeTab(idx)


# backward-compat alias
DiffStatsDialog = DiffStatsPage
