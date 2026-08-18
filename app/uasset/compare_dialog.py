"""
gui/compare_dialog.py

Side-by-side asset comparison dialog.

Layout:
  ┌─────────────────────────────────────────────────────────────────────┐
  │ [Open Left…] <left name>   [Open Right…] <right name>              │
  │ [Show Diff Only]  Differences: N                                    │
  ├──────────────┬──────────────────────────┬──────────────────────────┤
  │ Tree         │ Table A (left asset)     │ Table B (right asset)    │
  │              │                          │                           │
  └──────────────┴──────────────────────────┴──────────────────────────┘
  │ status bar                                                          │
  └─────────────────────────────────────────────────────────────────────┘

Diff colours:
  same    → default
  diff    → #FFD0D0  (light red)
  only_a  → #FFFACD  (light yellow)
  only_b  → #D0E8FF  (light blue)
"""

from __future__ import annotations

import os
from typing import Optional, List, Tuple

from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QSplitter, QTreeWidget, QTreeWidgetItem,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QPushButton, QLabel, QCheckBox, QLineEdit, QComboBox, QFileDialog,
    QStatusBar, QStyledItemDelegate, QMenu, QApplication, QMessageBox,
    QProgressBar, QSizePolicy,
)
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QBrush
from PyQt6.QtCore import Qt, QRect, QEvent, pyqtSignal, QSettings, QThread

from app.uasset.parser.backend import UAssetParser
from app.uasset.table_handler import (
    TableHandlerMode, OutlineSelectionDelegate,
    paint_selection_outline,
)
from app.uasset.workers import AssetLoadWorker
from app.uasset.profiler import timeit, profile_block

# ── binary diff worker ────────────────────────────────────────────────

class BinaryDiffWorker(QThread):
    """Compute hex diff rows off the main thread to keep the UI responsive."""
    diff_ready = pyqtSignal(int, object, int, list)  # req_id, mode, exp_idx, diff_rows

    def __init__(self, req_id: int, mode, exp_idx: int,
                 pa, pb, parent=None):
        super().__init__(parent)
        self._req_id  = req_id
        self._mode    = mode
        self._exp_idx = exp_idx
        self._pa      = pa
        self._pb      = pb

    def run(self) -> None:
        try:
            m = self._mode
            if m == TableHandlerMode.ExportData:
                rows = _diff_hex(self._pa, self._pb, self._exp_idx)
            elif m == TableHandlerMode.RawBinary:
                rows = _diff_raw_binary(self._pa, self._pb, self._exp_idx)
            elif m == TableHandlerMode.RawBinaryAll:
                rows = _diff_raw_binary_all(self._pa, self._pb)
            else:
                rows = []
        except Exception:
            rows = []
        if not self.isInterruptionRequested():
            self.diff_ready.emit(self._req_id, self._mode, self._exp_idx, rows)

# ── roles ────────────────────────────────────────────────────────────
_ROLE_MODE      = Qt.ItemDataRole.UserRole
_ROLE_EXPIDX    = Qt.ItemDataRole.UserRole + 1
_ROLE_DIFF_MASK = Qt.ItemDataRole.UserRole + 2  # List[bool] per-byte diff mask
_ROLE_COL_TYPE  = Qt.ItemDataRole.UserRole + 3  # 'hex' | 'ascii'
_ROLE_ROW_BG    = Qt.ItemDataRole.UserRole + 4  # QColor | None
_ROLE_HEX_META  = Qt.ItemDataRole.UserRole + 5  # dict {offset, regions, props}

# ── diff colours ─────────────────────────────────────────────────────
COL_DIFF           = QColor("#FFD0D0")   # table row diff
COL_ONLY_A         = QColor("#FFFACD")
COL_ONLY_B         = QColor("#D0E8FF")
COL_OFFSET         = QColor("#FFF3E0")   # offset-only change (amber, not red)
COL_BYTE_DIFF      = QColor("#FF5050")   # individual differing byte
COL_TREE_DIFF      = QColor("#FF6B6B")   # real diff group (saturated red)
COL_TREE_DIFF_WEAK = QColor("#FFE8E8")   # leaf node with diff (very pale red)

SUPPORTED = "虚幻资产 (*.uasset *.umap);;所有文件 (*)"
HEX_MONO  = "Consolas"
HEX_BPR   = 16   # bytes per hex row
PLAIN_COLUMN_MAX_WIDTH = 360


def dialog_control_qss(widget) -> str:
    pal = widget.palette()
    dark = pal.color(pal.ColorRole.Window).lightness() < pal.color(
        pal.ColorRole.WindowText).lightness()
    if dark:
        base, hover, pressed = "#4A4E52", "#575C61", "#303A44"
        border, hover_border, text = "#6E7277", "#9AA0A8", "#F3F5F7"
        disabled_bg, disabled_border, disabled_text = "#3A3E42", "#555A60", "#8A8F96"
        input_bg = "#34383C"
        accent, accent_hover, accent_pressed = "#3B82F6", "#4A8CF8", "#2E6AD3"
    else:
        base, hover, pressed = "#F7F8FA", "#EEF3FA", "#DCE7F6"
        border, hover_border, text = "#B7BEC8", "#7E8A97", "#1E2329"
        disabled_bg, disabled_border, disabled_text = "#F1F2F4", "#D7DCE2", "#9AA1A9"
        input_bg = "#FFFFFF"
        accent, accent_hover, accent_pressed = "#3574F0", "#2F6FE4", "#285DBD"
    return f"""
    QPushButton {{
        min-height: 25px;
        padding: 4px 10px;
        border: 1px solid {border};
        border-radius: 4px;
        background: {base};
        color: {text};
        font-weight: 500;
    }}
    QPushButton:hover {{ background: {hover}; border-color: {hover_border}; }}
    QPushButton:pressed {{ background: {pressed}; border-color: {accent}; }}
    QPushButton:focus {{ border-color: {accent}; }}
    QPushButton:disabled {{
        background: {disabled_bg};
        border-color: {disabled_border};
        color: {disabled_text};
    }}
    QPushButton[primary="true"] {{
        background: {accent}; border-color: {accent}; color: #FFFFFF;
    }}
    QPushButton[primary="true"]:hover {{
        background: {accent_hover}; border-color: {accent_hover}; color: #FFFFFF;
    }}
    QPushButton[primary="true"]:pressed {{
        background: {accent_pressed}; border-color: {accent_pressed}; color: #FFFFFF;
    }}
    QLineEdit {{
        min-height: 25px;
        padding: 3px 7px;
        border: 1px solid {border};
        border-radius: 4px;
        background: {input_bg};
        color: {text};
        selection-background-color: {accent};
    }}
    QLineEdit:hover {{ border-color: {hover_border}; }}
    QLineEdit:focus {{ border-color: {accent}; }}
    QTreeWidget::item:selected, QTableWidget::item:selected,
    QTreeView::item:selected,   QTableView::item:selected {{
        background: transparent;
        color: inherit;
    }}
    """


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────

def _item(text: str, show_tooltip: bool = False) -> QTableWidgetItem:
    value = str(text)
    it = QTableWidgetItem(value)
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if show_tooltip and value:
        it.setToolTip(value)
    return it


def _setup(table: QTableWidget, headers: list[str], mono: bool = False) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(mono)
    hh.setMinimumSectionSize(40)
    if mono:
        # hex views: set fixed initial widths for Offset / Hex / ASCII columns
        hh.resizeSection(0, 90)
        hh.resizeSection(1, 340)
        if len(headers) > 2:
            hh.resizeSection(2, 140)
    table.verticalHeader().setDefaultSectionSize(22)
    table.setAlternatingRowColors(False)   # we manage colours ourselves
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    if mono:
        table.setFont(QFont(HEX_MONO, 9))
    else:
        table.setFont(QFont())


def _color_row(table: QTableWidget, row: int, color: Optional[QColor]) -> None:
    for c in range(table.columnCount()):
        it = table.item(row, c)
        if it is None:
            it = QTableWidgetItem("")
            table.setItem(row, c, it)
        if color is not None:
            it.setBackground(color)


def _hex_bytes_from_row(row: Optional[tuple]) -> bytes:
    """Parse the hex string (column 1) of a hex-view row into raw bytes."""
    if row is None or len(row) < 2:
        return b""
    try:
        return bytes(int(h, 16) for h in row[1].split() if h)
    except (ValueError, AttributeError):
        return b""


class ByteHexDelegate(OutlineSelectionDelegate):
    """Paints hex/ASCII table cells with per-byte diff highlights.

    Items that carry _ROLE_DIFF_MASK (a List[bool]) and _ROLE_COL_TYPE
    ('hex' or 'ascii') are painted byte-by-byte so that only the bytes
    that differ are highlighted in COL_BYTE_DIFF.  All other items fall
    back to the default QStyledItemDelegate rendering.
    """

    def paint(self, painter: QPainter, option, index):
        diff_mask = index.data(_ROLE_DIFF_MASK)
        col_type  = index.data(_ROLE_COL_TYPE)
        row_bg    = index.data(_ROLE_ROW_BG)

        if diff_mask is None or col_type not in ('hex', 'ascii'):
            super().paint(painter, option, index)
            return

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""

        painter.save()

        # Always paint the diff row background — never let selection colour cover it
        bg = row_bg if row_bg is not None else option.palette.color(
            option.palette.ColorRole.Base)
        painter.fillRect(option.rect, bg)

        fm = QFontMetrics(option.font)
        painter.setFont(option.font)
        char_w   = fm.horizontalAdvance("F")
        rect_y   = option.rect.y()
        rect_h   = option.rect.height()
        baseline = rect_y + (rect_h - fm.height()) // 2 + fm.ascent()
        x        = option.rect.x() + 2

        text_color = option.palette.text().color()
        painter.setPen(text_color)

        if col_type == 'hex':
            parts = text.split(' ')
            for i, part in enumerate(parts):
                tok_w = char_w * len(part)
                is_diff = i < len(diff_mask) and diff_mask[i]
                if is_diff:
                    painter.fillRect(QRect(x, rect_y + 1, tok_w, rect_h - 2), COL_BYTE_DIFF)
                    painter.setPen(Qt.GlobalColor.black)
                painter.drawText(x, baseline, part)
                if is_diff:
                    painter.setPen(text_color)
                x += tok_w + char_w

        else:  # 'ascii'
            for i, ch in enumerate(text):
                is_diff = i < len(diff_mask) and diff_mask[i]
                if is_diff:
                    painter.fillRect(QRect(x, rect_y + 1, char_w, rect_h - 2), COL_BYTE_DIFF)
                    painter.setPen(Qt.GlobalColor.black)
                painter.drawText(x, baseline, ch)
                if is_diff:
                    painter.setPen(text_color)
                x += char_w

        painter.restore()
        paint_selection_outline(painter, option)

    # ------------------------------------------------------------------

# ─────────────────────────────────────────────────────────────────────
# Row-data builders  (return list of str per row, column order matches headers)
# ─────────────────────────────────────────────────────────────────────

def _general_rows(parser: Optional[UAssetParser]) -> List[Tuple[str, str]]:
    """Returns list of (key, value) pairs in canonical order."""
    if parser is None:
        return []
    s = parser.summary
    return [
        ("Magic",                       "0x9E2A83C1"),
        ("LegacyFileVersion",           str(s.legacy_file_version)),
        ("LegacyUE3Version",            str(s.legacy_ue3_version)),
        ("FileVersionUE4",              str(s.file_version_ue4)),
        ("FileVersionUE5",              str(s.file_version_ue5)),
        ("FileVersionLicenseeUE4",      str(s.file_version_licensee_ue4)),
        ("TotalHeaderSize",             str(s.total_header_size)),
        ("FolderName",                  s.folder_name),
        ("PackageFlags",                f"0x{s.package_flags:08X}"),
        ("NameCount",                   str(s.name_count)),
        ("NameOffset",                  str(s.name_offset)),
        ("ExportCount",                 str(s.export_count)),
        ("ExportOffset",                str(s.export_offset)),
        ("ImportCount",                 str(s.import_count)),
        ("ImportOffset",                str(s.import_offset)),
        ("DependsOffset",               str(s.depends_offset)),
        ("GUID",                        s.guid),
        ("BulkDataStartOffset",         str(s.bulk_data_start_offset)),
        ("SavedByEngineVersion",        s.saved_by_engine_version),
        ("CompatibleWithEngineVersion", s.compatible_with_engine_version),
        ("AssetRegistryDataOffset",     str(s.asset_registry_data_offset)),
        ("ThumbnailTableOffset",        str(s.thumbnail_table_offset)),
        ("Generations",                 str(len(s.generations))),
    ]


def _namemap_rows(parser: Optional[UAssetParser]) -> List[Tuple[str, str, str, str]]:
    if parser is None:
        return []
    return [
        (str(i), e.name, f"0x{e.case_preserving_hash:04X}", f"0x{e.non_case_preserving_hash:04X}")
        for i, e in enumerate(parser.name_map)
    ]


def _build_namemap_ref_index(parser: Optional[UAssetParser]) -> dict:
    """Build a reverse index: name_map index → list[str] of human-readable refs.

    Covers:
      - ImportMap  object_name / class_name / class_package  (FName with .index)
      - ExportMap  object_name                               (FName with .index)
      - Per-export properties  (property.name is str — matched by string lookup)
    """
    if parser is None:
        return {}

    from collections import defaultdict
    refs: dict = defaultdict(list)

    # ImportMap FName fields
    for i, imp in enumerate(parser.import_map):
        for attr, label in (
            ('object_name', 'object_name'),
            ('class_name',  'class_name'),
            ('class_package', 'class_package'),
        ):
            fn = getattr(imp, attr, None)
            if fn is not None and hasattr(fn, 'index'):
                refs[fn.index].append(f'Import[{i}].{label}')

    # ExportMap object_name
    for i, exp in enumerate(parser.export_map):
        fn = getattr(exp, 'object_name', None)
        if fn is not None and hasattr(fn, 'index'):
            refs[fn.index].append(f'Export[{i}] object_name')

    # Per-export properties (name is a plain str — reverse-lookup via name_map)
    name_to_idx = {e.name: idx for idx, e in enumerate(parser.name_map)}
    for ei, exp in enumerate(parser.export_map):
        exp_label = str(exp.object_name)
        seen_in_exp: set = set()
        for p in getattr(exp, 'properties', []):
            ni = name_to_idx.get(p.name)
            if ni is not None and ni not in seen_in_exp:
                seen_in_exp.add(ni)
                refs[ni].append(f'Export[{ei}] {exp_label} → prop "{p.name}"')

    return dict(refs)


def _namemap_tooltip(name: str, refs: list) -> str:
    """Build an HTML tooltip for a NameMap entry given its reference list."""
    if not refs:
        return f'<b>{name}</b><br><i>（无引用）</i>'

    MAX_SHOW = 12
    shown = refs[:MAX_SHOW]
    extra = len(refs) - MAX_SHOW

    # Group by type
    imports, exports, props = [], [], []
    for r in shown:
        if r.startswith('Import'):
            imports.append(r)
        elif 'prop' in r:
            props.append(r)
        else:
            exports.append(r)

    lines = [f'<b>{name}</b>  <small>（{len(refs)} 处引用）</small>']
    if imports:
        lines.append('<br><i>ImportMap:</i>')
        lines += [f'&nbsp;&nbsp;{r}' for r in imports]
    if exports:
        lines.append('<br><i>ExportMap:</i>')
        lines += [f'&nbsp;&nbsp;{r}' for r in exports]
    if props:
        lines.append('<br><i>Properties:</i>')
        lines += [f'&nbsp;&nbsp;{r}' for r in props]
    if extra > 0:
        lines.append(f'<br><small>…另 {extra} 处</small>')

    return '<br>'.join(lines)


def _import_rows(parser: Optional[UAssetParser]) -> List[Tuple]:
    if parser is None:
        return []
    return [
        (str(i), str(imp.object_name), str(imp.class_name),
         str(imp.class_package), parser.resolve_package_index(imp.outer_index))
        for i, imp in enumerate(parser.import_map)
    ]


def _export_info_rows(parser: Optional[UAssetParser]) -> List[Tuple]:
    if parser is None:
        return []
    rows = []
    for i, exp in enumerate(parser.export_map):
        class_str = parser.resolve_package_index(exp.class_index)
        super_str = parser.resolve_package_index(exp.super_index)
        rows.append((
            str(i), str(exp.object_name), class_str, super_str,
            str(exp.serial_offset), str(exp.serial_size),
            "Yes" if exp.is_asset else "No",
        ))
    return rows


def _prop_key(p) -> Tuple:
    return (p.name, p.array_index)


def _prop_row(p) -> Tuple[str, ...]:
    return (p.name, p.prop_type, p.variant,
            p.value, p.value2, p.value3, p.value4, p.value5,
            str(p.array_index), f"0x{p.serial_offset:X}",
            "Yes" if p.is_zero else "No", "")


def _hex_rows(data: bytes) -> List[Tuple[str, str, str]]:
    if not data:
        return []
    rows = []
    for off in range(0, len(data), HEX_BPR):
        chunk = data[off: off + HEX_BPR]
        hex_s   = " ".join(f"{b:02X}" for b in chunk)
        ascii_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
        rows.append((f"0x{off:08X}", hex_s, ascii_s))
    return rows


def _hex_rows_with_region(data: bytes, regions: list) -> List[Tuple[str, str, str, str]]:
    """Like _hex_rows but adds a Region label column from ParsedRegion list."""
    if not data:
        return []

    def _label(offset: int) -> str:
        for reg in regions:
            if reg.start <= offset < reg.start + reg.length:
                return reg.name
        return ""

    rows = []
    for off in range(0, len(data), HEX_BPR):
        chunk   = data[off: off + HEX_BPR]
        hex_s   = " ".join(f"{b:02X}" for b in chunk)
        ascii_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
        rows.append((f"0x{off:08X}", hex_s, ascii_s, _label(off)))
    return rows


def _hex_rows_whole(parser: Optional[UAssetParser]) -> List[Tuple[str, str, str, str]]:
    """Hex rows for the entire file binary with Export/Header region labels."""
    if parser is None:
        return []
    raw  = parser._raw
    uexp = parser._uexp
    full = raw + uexp if uexp else raw
    if not full:
        return []

    header_size = parser.summary.total_header_size if parser.summary.total_header_size > 0 else len(raw)
    exp_ranges = []
    for i, exp in enumerate(parser.export_map):
        if exp.serial_size > 0:
            name = str(exp.object_name) or f"Export {i}"
            exp_ranges.append((exp.serial_offset, exp.serial_offset + exp.serial_size,
                                f"Export #{i}: {name}"))

    def _label(offset: int) -> str:
        for start, end, name in exp_ranges:
            if start <= offset < end:
                return name
        return "Header" if offset < header_size else ""

    rows = []
    for off in range(0, len(full), HEX_BPR):
        chunk   = full[off: off + HEX_BPR]
        hex_s   = " ".join(f"{b:02X}" for b in chunk)
        ascii_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
        rows.append((f"0x{off:08X}", hex_s, ascii_s, _label(off)))
    return rows


# ─────────────────────────────────────────────────────────────────────
# Diff / alignment
# ─────────────────────────────────────────────────────────────────────

Status = str   # 'same' | 'diff' | 'only_a' | 'only_b'

DiffRow = Tuple[Optional[tuple], Optional[tuple], Status]


def _align_by_index(rows_a: List[tuple], rows_b: List[tuple]) -> List[DiffRow]:
    """Align two row-lists that are index-keyed (same length expected).
    Pad the shorter side with None rows."""
    n = max(len(rows_a), len(rows_b))
    result: List[DiffRow] = []
    for i in range(n):
        ra = rows_a[i] if i < len(rows_a) else None
        rb = rows_b[i] if i < len(rows_b) else None
        if ra is None:
            result.append((None, rb, 'only_b'))
        elif rb is None:
            result.append((ra, None, 'only_a'))
        else:
            status = 'same' if ra == rb else 'diff'
            result.append((ra, rb, status))
    return result


def _align_by_key(rows_a: List[tuple], rows_b: List[tuple],
                  key_fn=None) -> List[DiffRow]:
    """Align by key (first element of tuple by default)."""
    if key_fn is None:
        key_fn = lambda r: r[0]
    map_a = {key_fn(r): r for r in rows_a}
    map_b = {key_fn(r): r for r in rows_b}
    all_keys = list(dict.fromkeys([key_fn(r) for r in rows_a] +
                                   [key_fn(r) for r in rows_b]))
    result: List[DiffRow] = []
    for k in all_keys:
        ra = map_a.get(k)
        rb = map_b.get(k)
        if ra is None:
            result.append((None, rb, 'only_b'))
        elif rb is None:
            result.append((ra, None, 'only_a'))
        else:
            status = 'same' if ra == rb else 'diff'
            result.append((ra, rb, status))
    return result


def _diff_general(pa: Optional[UAssetParser], pb: Optional[UAssetParser]) -> List[DiffRow]:
    rows_a = _general_rows(pa)
    rows_b = _general_rows(pb)
    # fixed key order — align by key name
    return _align_by_key(rows_a, rows_b, key_fn=lambda r: r[0])


def _diff_namemap(pa, pb) -> List[DiffRow]:
    import difflib
    rows_a = _namemap_rows(pa)   # (index, name, hash1, hash2)
    rows_b = _namemap_rows(pb)
    names_a = [r[1] for r in rows_a]
    names_b = [r[1] for r in rows_b]

    result: List[DiffRow] = []
    matcher = difflib.SequenceMatcher(None, names_a, names_b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for ra, rb in zip(rows_a[i1:i2], rows_b[j1:j2]):
                # Same name — mark same regardless of positional index shift
                status = 'same' if ra[1:] == rb[1:] else 'diff'
                result.append((ra, rb, status))
        elif tag == 'insert':
            for rb in rows_b[j1:j2]:
                result.append((None, rb, 'only_b'))
        elif tag == 'delete':
            for ra in rows_a[i1:i2]:
                result.append((ra, None, 'only_a'))
        elif tag == 'replace':
            n = min(i2 - i1, j2 - j1)
            for ra, rb in zip(rows_a[i1:i1 + n], rows_b[j1:j1 + n]):
                result.append((ra, rb, 'diff'))
            for ra in rows_a[i1 + n:i2]:
                result.append((ra, None, 'only_a'))
            for rb in rows_b[j1 + n:j2]:
                result.append((None, rb, 'only_b'))
    return result


def _diff_imports(pa, pb) -> List[DiffRow]:
    import re as _re
    rows_a = _import_rows(pa)
    rows_b = _import_rows(pb)

    def _norm(s: str) -> str:
        """Normalise cascade noise: strip trailing _N suffixes and bracket [N] indices."""
        s = _re.sub(r'_\d+$', '_*', s)       # e.g. SP_OW_Main_137 → SP_OW_Main_*
        s = _re.sub(r'\[\d+\]', '[*]', s)     # e.g. Export[64] → Export[*]
        return s

    def _norm_row(r: tuple) -> tuple:
        # cols: (index, object_name, class_name, class_package, outer)
        # normalise cols 1-4 (skip the index col 0)
        return (r[0],) + tuple(_norm(c) for c in r[1:])

    n = max(len(rows_a), len(rows_b))
    result: List[DiffRow] = []
    for i in range(n):
        ra = rows_a[i] if i < len(rows_a) else None
        rb = rows_b[i] if i < len(rows_b) else None
        if ra is None:
            result.append((None, rb, 'only_b'))
        elif rb is None:
            result.append((ra, None, 'only_a'))
        elif ra == rb:
            result.append((ra, rb, 'same'))
        elif _norm_row(ra) == _norm_row(rb):
            result.append((ra, rb, 'offset'))   # index-cascade noise
        else:
            result.append((ra, rb, 'diff'))
    return result



_EXPORT_INFO_OFFSET_COLS = {4}   # col index of serial_offset in _export_info_rows
# Cols 2 (class_str) and 3 (super_str) resolve via resolve_package_index and may contain
# NameMap-index-based suffixes like "_137" that shift by ±1 when a NameMap entry is added
# or removed. Normalize these with _N → _* before comparing.
_EXPORT_INFO_NORM_COLS = {2, 3}


def _norm_export_str(s: str) -> str:
    import re as _re
    s = _re.sub(r'_\d+\b', '_*', s)      # e.g. SP_OW_Main_137 → SP_OW_Main_*
    s = _re.sub(r'\[\d+\]', '[*]', s)    # e.g. Export[64] → Export[*]
    return s


def _diff_export_info(pa, pb) -> List[DiffRow]:
    rows_a = _export_info_rows(pa)
    rows_b = _export_info_rows(pb)
    result: List[DiffRow] = []
    n = max(len(rows_a), len(rows_b))
    for i in range(n):
        ra = rows_a[i] if i < len(rows_a) else None
        rb = rows_b[i] if i < len(rows_b) else None
        if ra is None:
            result.append((None, rb, 'only_b'))
        elif rb is None:
            result.append((ra, None, 'only_a'))
        else:
            if ra == rb:
                result.append((ra, rb, 'same'))
            else:
                # Check if only offset/cascade columns differ
                real_diff = False
                for c in range(len(ra)):
                    if ra[c] == rb[c]:
                        continue
                    if c in _EXPORT_INFO_OFFSET_COLS:
                        continue
                    if c in _EXPORT_INFO_NORM_COLS:
                        # Normalize _N numeric suffixes — cascade noise from NameMap shifts
                        if _norm_export_str(ra[c]) == _norm_export_str(rb[c]):
                            continue
                    real_diff = True
                    break
                result.append((ra, rb, 'diff' if real_diff else 'offset'))
    return result


_PROP_OFFSET_COLS = {9}   # col index of serial_offset in _prop_row


def _diff_props(pa: Optional[UAssetParser], pb: Optional[UAssetParser],
                idx: int) -> List[DiffRow]:
    props_a = pa.export_map[idx].properties if (pa and idx < len(pa.export_map)) else []
    props_b = pb.export_map[idx].properties if (pb and idx < len(pb.export_map)) else []
    rows_a  = [_prop_row(p) for p in props_a]
    rows_b  = [_prop_row(p) for p in props_b]
    # key = (name, array_index)  which is columns 0 and 8
    aligned = _align_by_key(rows_a, rows_b, key_fn=lambda r: (r[0], r[8]))
    result: List[DiffRow] = []
    for ra, rb, status in aligned:
        if status == 'diff':
            # Re-classify: if only serial_offset (offset cols) differ → 'offset'
            real_diff = any(ra[c] != rb[c] for c in range(len(ra))
                            if c not in _PROP_OFFSET_COLS)
            result.append((ra, rb, 'diff' if real_diff else 'offset'))
        else:
            result.append((ra, rb, status))
    return result


def _diff_hex(pa: Optional[UAssetParser], pb: Optional[UAssetParser],
              idx: int) -> List[DiffRow]:
    """LCS-based hex diff for export extras bytes.

    Uses byte-level SequenceMatcher with merge/split post-processing to
    produce BeyondCompare-style alignment: deleted rows show a blank on
    the B side, inserted rows show a blank on the A side, changed rows
    appear side-by-side with per-byte diff highlighting.
    """
    import difflib

    data_a = pa.export_map[idx].extras if (pa and idx < len(pa.export_map)) else b""
    data_b = pb.export_map[idx].extras if (pb and idx < len(pb.export_map)) else b""

    if not data_a and not data_b:
        return []
    if not data_a:
        return [(None, r, 'only_b') for r in _hex_rows(data_b)]
    if not data_b:
        return [(r, None, 'only_a') for r in _hex_rows(data_a)]
    if data_a == data_b:
        return [(r, r, 'same') for r in _hex_rows(data_a)]

    MIN_MERGE = 8  # equal block smaller than this gets absorbed into neighbour replace

    def _merge_small_equals(ops):
        result = list(ops)
        changed = True
        while changed:
            changed = False
            new = []
            i = 0
            while i < len(result):
                if (i + 2 < len(result)
                        and result[i][0] in ('delete', 'replace')
                        and result[i + 1][0] == 'equal'
                        and (result[i + 1][2] - result[i + 1][1]) < MIN_MERGE
                        and result[i + 2][0] in ('delete', 'replace')):
                    _, a1, a2, b1, b2 = result[i]
                    _, ea1, ea2, eb1, eb2 = result[i + 1]
                    _, a3, a4, b3, b4 = result[i + 2]
                    new.append(('replace', a1, a4, b1, b4))
                    changed = True
                    i += 3
                else:
                    new.append(result[i])
                    i += 1
            result = new
        return result

    def _split_lopsided(ops):
        out = []
        for tag, a1, a2, b1, b2 in ops:
            al, bl = a2 - a1, b2 - b1
            if tag == 'replace' and al > bl > 0:
                out.append(('replace', a1, a1 + bl, b1, b2))
                out.append(('delete',  a1 + bl, a2, b2, b2))
            elif tag == 'replace' and bl > al > 0:
                out.append(('replace', a1, a2, b1, b1 + al))
                out.append(('insert',  a2, a2, b1 + al, b2))
            else:
                out.append((tag, a1, a2, b1, b2))
        return out

    def _make_row(data: bytes, base_off: int) -> tuple:
        hex_s   = " ".join(f"{b:02X}" for b in data)
        ascii_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in data)
        return (f"0x{base_off:08X}", hex_s, ascii_s)

    sm   = difflib.SequenceMatcher(None, data_a, data_b, autojunk=False)
    ops  = _split_lopsided(_merge_small_equals(sm.get_opcodes()))

    result: List[DiffRow] = []

    for tag, a1, a2, b1, b2 in ops:
        al, bl = a2 - a1, b2 - b1
        if tag == 'equal':
            seg = data_a[a1:a2]
            for i in range(0, len(seg), HEX_BPR):
                chunk = seg[i:i + HEX_BPR]
                r = _make_row(chunk, a1 + i)
                result.append((r, r, 'same'))
        elif tag == 'delete':
            seg = data_a[a1:a2]
            for i in range(0, len(seg), HEX_BPR):
                chunk = seg[i:i + HEX_BPR]
                r = _make_row(chunk, a1 + i)
                result.append((r, None, 'only_a'))
        elif tag == 'insert':
            seg = data_b[b1:b2]
            for i in range(0, len(seg), HEX_BPR):
                chunk = seg[i:i + HEX_BPR]
                r = _make_row(chunk, b1 + i)
                result.append((None, r, 'only_b'))
        else:  # replace
            seg_a = data_a[a1:a2]
            seg_b = data_b[b1:b2]
            rows_a = [_make_row(seg_a[i:i + HEX_BPR], a1 + i)
                      for i in range(0, len(seg_a), HEX_BPR)]
            rows_b = [_make_row(seg_b[i:i + HEX_BPR], b1 + i)
                      for i in range(0, len(seg_b), HEX_BPR)]
            n = max(len(rows_a), len(rows_b))
            for k in range(n):
                ra = rows_a[k] if k < len(rows_a) else None
                rb = rows_b[k] if k < len(rows_b) else None
                if ra is None:
                    status: Status = 'only_b'
                elif rb is None:
                    status = 'only_a'
                else:
                    status = 'diff'
                result.append((ra, rb, status))

    return result


def _diff_raw_binary(pa: Optional[UAssetParser], pb: Optional[UAssetParser],
                     idx: int) -> List[DiffRow]:
    """Diff full exp.data for a single export using region-level alignment.

    If both sides have parsed regions (ParsedRegion list), align by region
    name via LCS so that matching regions (e.g. PreHeader ↔ PreHeader) sit
    on the same rows.  Inserted/deleted regions get blank rows on the other
    side.  Within each matched region pair, bytes are compared positionally
    and per-byte differences are highlighted.

    Falls back to byte-level LCS alignment when regions are absent, and to
    positional alignment when one side is empty.
    """
    import difflib

    exp_a  = pa.export_map[idx] if (pa and idx < len(pa.export_map)) else None
    exp_b  = pb.export_map[idx] if (pb and idx < len(pb.export_map)) else None
    da     = (exp_a.data or b"") if exp_a else b""
    db     = (exp_b.data or b"") if exp_b else b""
    regs_a = getattr(exp_a, "regions", []) if exp_a else []
    regs_b = getattr(exp_b, "regions", []) if exp_b else []

    if not da or not db:
        rows_a = _hex_rows_with_region(da, regs_a)
        rows_b = _hex_rows_with_region(db, regs_b)
        return _align_by_index(rows_a, rows_b)

    # ── helpers ───────────────────────────────────────────────────────
    def _region_label(regions, offset: int) -> str:
        for reg in regions:
            if reg.start <= offset < reg.start + reg.length:
                return reg.name
        return ""

    def _make_hex_rows(data: bytes, base_off: int, regions) -> List[tuple]:
        """Build hex rows for a contiguous byte range, starting at base_off."""
        rows = []
        for off in range(0, len(data), HEX_BPR):
            chunk   = data[off: off + HEX_BPR]
            hex_s   = " ".join(f"{b:02X}" for b in chunk)
            ascii_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
            label   = _region_label(regions, base_off + off)
            rows.append((f"0x{base_off + off:08X}", hex_s, ascii_s, label))
        return rows

    def _blank_rows(n_rows: int, base_off: int) -> List[tuple]:
        """Return n_rows placeholder rows for the side that has no data."""
        return [(f"0x{base_off + i * HEX_BPR:08X}", "", "", "") for i in range(n_rows)]

    # ── region-level LCS alignment ────────────────────────────────────
    if regs_a and regs_b:
        names_a = [r.name for r in regs_a]
        names_b = [r.name for r in regs_b]
        matcher = difflib.SequenceMatcher(None, names_a, names_b, autojunk=False)
        result: List[DiffRow] = []

        def _lcs_region_pair(seg_a: bytes, base_a: int,
                             seg_b: bytes, base_b: int) -> List[DiffRow]:
            """Byte-level LCS diff between two same-named region segments."""
            if not seg_a and not seg_b:
                return []
            if not seg_a:
                return [(None, _make_hex_rows(seg_b[i:i+HEX_BPR], base_b+i, regs_b)[0], 'only_b')
                        for i in range(0, len(seg_b), HEX_BPR)]
            if not seg_b:
                return [(_make_hex_rows(seg_a[i:i+HEX_BPR], base_a+i, regs_a)[0], None, 'only_a')
                        for i in range(0, len(seg_a), HEX_BPR)]
            if seg_a == seg_b:
                return [(_make_hex_rows(seg_a[i:i+HEX_BPR], base_a+i, regs_a)[0],
                         _make_hex_rows(seg_b[i:i+HEX_BPR], base_b+i, regs_b)[0], 'same')
                        for i in range(0, len(seg_a), HEX_BPR)]

            MIN_M = 8

            def _mrg(ops):
                res = list(ops)
                chg = True
                while chg:
                    chg = False
                    nw = []
                    j = 0
                    while j < len(res):
                        if (j + 2 < len(res)
                                and res[j][0] in ('delete', 'replace')
                                and res[j+1][0] == 'equal'
                                and res[j+1][2] - res[j+1][1] < MIN_M
                                and res[j+2][0] in ('delete', 'replace')):
                            _, _a1, _, _b1, _ = res[j]
                            _, _, _, _, _ = res[j+1]
                            _, _, _a4, _, _b4 = res[j+2]
                            nw.append(('replace', _a1, _a4, _b1, _b4))
                            chg = True
                            j += 3
                        else:
                            nw.append(res[j])
                            j += 1
                    res = nw
                return res

            def _spl(ops):
                out2 = []
                for tg, _a1, _a2, _b1, _b2 in ops:
                    _al, _bl = _a2-_a1, _b2-_b1
                    if tg == 'replace' and _al > _bl > 0:
                        out2.append(('replace', _a1, _a1+_bl, _b1, _b2))
                        out2.append(('delete',  _a1+_bl, _a2, _b2, _b2))
                    elif tg == 'replace' and _bl > _al > 0:
                        out2.append(('replace', _a1, _a2, _b1, _b1+_al))
                        out2.append(('insert',  _a2, _a2, _b1+_al, _b2))
                    else:
                        out2.append((tg, _a1, _a2, _b1, _b2))
                return out2

            sm = difflib.SequenceMatcher(None, seg_a, seg_b, autojunk=False)
            rows_out: List[DiffRow] = []
            for tg, a1, a2, b1, b2 in _spl(_mrg(sm.get_opcodes())):
                if tg == 'equal':
                    s = seg_a[a1:a2]
                    for i in range(0, len(s), HEX_BPR):
                        c = s[i:i+HEX_BPR]
                        rows_out.append((
                            _make_hex_rows(c, base_a+a1+i, regs_a)[0],
                            _make_hex_rows(c, base_b+b1+i, regs_b)[0],
                            'same'))
                elif tg == 'delete':
                    s = seg_a[a1:a2]
                    for i in range(0, len(s), HEX_BPR):
                        rows_out.append((
                            _make_hex_rows(s[i:i+HEX_BPR], base_a+a1+i, regs_a)[0],
                            (f"0x{base_b+b1:08X}", "", "", ""), 'only_a'))
                elif tg == 'insert':
                    s = seg_b[b1:b2]
                    for i in range(0, len(s), HEX_BPR):
                        rows_out.append((
                            (f"0x{base_a+a2:08X}", "", "", ""),
                            _make_hex_rows(s[i:i+HEX_BPR], base_b+b1+i, regs_b)[0],
                            'only_b'))
                else:  # replace
                    sa, sb2 = seg_a[a1:a2], seg_b[b1:b2]
                    ra_list = [_make_hex_rows(sa[i:i+HEX_BPR], base_a+a1+i, regs_a)[0]
                               for i in range(0, len(sa), HEX_BPR)]
                    rb_list = [_make_hex_rows(sb2[i:i+HEX_BPR], base_b+b1+i, regs_b)[0]
                               for i in range(0, len(sb2), HEX_BPR)]
                    for k in range(max(len(ra_list), len(rb_list))):
                        _ra = ra_list[k] if k < len(ra_list) else None
                        _rb = rb_list[k] if k < len(rb_list) else None
                        if _ra is None:
                            rows_out.append(((f"0x{base_a+a2:08X}", "", "", ""), _rb, 'only_b'))
                        elif _rb is None:
                            rows_out.append((_ra, (f"0x{base_b+b2:08X}", "", "", ""), 'only_a'))
                        else:
                            rows_out.append((_ra, _rb,
                                             'same' if _ra[1] == _rb[1] else 'diff'))
            return rows_out

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == 'equal':
                for ra_reg, rb_reg in zip(regs_a[i1:i2], regs_b[j1:j2]):
                    seg_a = da[ra_reg.start: ra_reg.start + ra_reg.length]
                    seg_b = db[rb_reg.start: rb_reg.start + rb_reg.length]
                    result.extend(_lcs_region_pair(seg_a, ra_reg.start,
                                                   seg_b, rb_reg.start))

            elif tag == 'insert':
                for rb_reg in regs_b[j1:j2]:
                    seg_b = db[rb_reg.start: rb_reg.start + rb_reg.length]
                    for rb in _make_hex_rows(seg_b, rb_reg.start, regs_b):
                        result.append((("0x00000000", "", "", ""), rb, 'only_b'))

            elif tag == 'delete':
                for ra_reg in regs_a[i1:i2]:
                    seg_a = da[ra_reg.start: ra_reg.start + ra_reg.length]
                    for ra in _make_hex_rows(seg_a, ra_reg.start, regs_a):
                        result.append((ra, ("0x00000000", "", "", ""), 'only_a'))

            else:  # replace — pair up what we can, treat rest as delete/insert
                n = min(i2 - i1, j2 - j1)
                for ra_reg, rb_reg in zip(regs_a[i1:i1+n], regs_b[j1:j1+n]):
                    seg_a = da[ra_reg.start: ra_reg.start + ra_reg.length]
                    seg_b = db[rb_reg.start: rb_reg.start + rb_reg.length]
                    result.extend(_lcs_region_pair(seg_a, ra_reg.start,
                                                   seg_b, rb_reg.start))
                for ra_reg in regs_a[i1+n:i2]:
                    seg_a = da[ra_reg.start: ra_reg.start + ra_reg.length]
                    for ra in _make_hex_rows(seg_a, ra_reg.start, regs_a):
                        result.append((ra, ("0x00000000", "", "", ""), 'only_a'))
                for rb_reg in regs_b[j1+n:j2]:
                    seg_b = db[rb_reg.start: rb_reg.start + rb_reg.length]
                    for rb in _make_hex_rows(seg_b, rb_reg.start, regs_b):
                        result.append((("0x00000000", "", "", ""), rb, 'only_b'))

        return result

    # ── byte-level LCS fallback (no regions) ─────────────────────────
    # LCS on large byte arrays is O(n²) — skip it beyond the threshold and
    # fall back to simple offset alignment, which is O(n) and always fast.
    _LCS_BYTE_LIMIT = 96 * 1024  # 96 KB combined

    MIN_MERGE = 8

    def _merge_small_equals_rb(ops):
        result = list(ops)
        changed = True
        while changed:
            changed = False
            new = []
            i = 0
            while i < len(result):
                if (i + 2 < len(result)
                        and result[i][0] in ('delete', 'replace')
                        and result[i + 1][0] == 'equal'
                        and (result[i + 1][2] - result[i + 1][1]) < MIN_MERGE
                        and result[i + 2][0] in ('delete', 'replace')):
                    _, a1, a2, b1, b2 = result[i]
                    _, ea1, ea2, eb1, eb2 = result[i + 1]
                    _, a3, a4, b3, b4 = result[i + 2]
                    new.append(('replace', a1, a4, b1, b4))
                    changed = True
                    i += 3
                else:
                    new.append(result[i])
                    i += 1
            result = new
        return result

    def _split_lopsided_rb(ops):
        out = []
        for tag, a1, a2, b1, b2 in ops:
            al, bl = a2 - a1, b2 - b1
            if tag == 'replace' and al > bl > 0:
                out.append(('replace', a1, a1 + bl, b1, b2))
                out.append(('delete',  a1 + bl, a2, b2, b2))
            elif tag == 'replace' and bl > al > 0:
                out.append(('replace', a1, a2, b1, b1 + al))
                out.append(('insert',  a2, a2, b1 + al, b2))
            else:
                out.append((tag, a1, a2, b1, b2))
        return out

    if len(da) + len(db) > _LCS_BYTE_LIMIT:
        # Offset alignment: pair rows positionally, no LCS
        warn = ("0x--------",
                f"[LCS 跳过: 数据过大 ({len(da)}+{len(db)} B > {_LCS_BYTE_LIMIT} B), 使用偏移对齐]",
                "", "")
        result2: List[DiffRow] = [(warn, (warn[0], "", "", ""), 'diff')]
        rows_a3 = [_make_hex_rows(da[i:i + HEX_BPR], i, regs_a)[0]
                   for i in range(0, len(da), HEX_BPR)]
        rows_b3 = [_make_hex_rows(db[i:i + HEX_BPR], i, regs_b)[0]
                   for i in range(0, len(db), HEX_BPR)]
        for k in range(max(len(rows_a3), len(rows_b3))):
            r_a3 = rows_a3[k] if k < len(rows_a3) else None
            r_b3 = rows_b3[k] if k < len(rows_b3) else None
            if r_a3 is None:
                result2.append(((rows_a3[-1][0], "", "", ""), r_b3, 'only_b'))
            elif r_b3 is None:
                result2.append((r_a3, (rows_b3[-1][0], "", "", ""), 'only_a'))
            else:
                result2.append((r_a3, r_b3, 'same' if r_a3[1] == r_b3[1] else 'diff'))
        return result2

    matcher2 = difflib.SequenceMatcher(None, da, db, autojunk=False)
    ops2 = _split_lopsided_rb(_merge_small_equals_rb(matcher2.get_opcodes()))
    result2: List[DiffRow] = []
    for tag, a1, a2, b1, b2 in ops2:
        if tag == 'equal':
            seg = da[a1:a2]
            for i in range(0, len(seg), HEX_BPR):
                chunk = seg[i:i + HEX_BPR]
                r_a = _make_hex_rows(chunk, a1 + i, regs_a)[0]
                r_b = _make_hex_rows(chunk, b1 + i, regs_b)[0]
                result2.append((r_a, r_b, 'same'))
        elif tag == 'delete':
            seg = da[a1:a2]
            for i in range(0, len(seg), HEX_BPR):
                chunk = seg[i:i + HEX_BPR]
                r_a = _make_hex_rows(chunk, a1 + i, regs_a)[0]
                result2.append((r_a, (f"0x{b1:08X}", "", "", ""), 'only_a'))
        elif tag == 'insert':
            seg = db[b1:b2]
            for i in range(0, len(seg), HEX_BPR):
                chunk = seg[i:i + HEX_BPR]
                r_b = _make_hex_rows(chunk, b1 + i, regs_b)[0]
                result2.append(((f"0x{a1:08X}", "", "", ""), r_b, 'only_b'))
        else:  # replace
            seg_a = da[a1:a2]
            seg_b = db[b1:b2]
            rows_a2 = [_make_hex_rows(seg_a[i:i + HEX_BPR], a1 + i, regs_a)[0]
                       for i in range(0, len(seg_a), HEX_BPR)]
            rows_b2 = [_make_hex_rows(seg_b[i:i + HEX_BPR], b1 + i, regs_b)[0]
                       for i in range(0, len(seg_b), HEX_BPR)]
            n = max(len(rows_a2), len(rows_b2))
            for k in range(n):
                ra2 = rows_a2[k] if k < len(rows_a2) else None
                rb2 = rows_b2[k] if k < len(rows_b2) else None
                if ra2 is None:
                    result2.append(((f"0x{a2:08X}", "", "", ""), rb2, 'only_b'))
                elif rb2 is None:
                    result2.append((ra2, (f"0x{b2:08X}", "", "", ""), 'only_a'))
                else:
                    status = 'same' if ra2[1] == rb2[1] else 'diff'
                    result2.append((ra2, rb2, status))

    return result2


def _diff_raw_binary_all(pa: Optional[UAssetParser],
                         pb: Optional[UAssetParser]) -> List[DiffRow]:
    """Diff entire file binary (with Export/Header region labels)."""
    rows_a = _hex_rows_whole(pa)
    rows_b = _hex_rows_whole(pb)
    return _align_by_index(rows_a, rows_b)


def _toggle_hex_tooltips(
    table: QTableWidget,
    show: bool,
    regions: list,
    props: list,
    base_offset: int = 0,
) -> None:
    """Set or clear ToolTipRole on all rows of a hex table without rebuilding.

    Each row's offset is read from col-0.  The tooltip is built from
    *regions*/*props* using *base_offset* as the origin (0 for a single
    export; serial_offset for the RawBinaryAll case handled separately).
    """
    row_tip: dict[int, str] = {}
    if show and regions:
        tip_cache: dict[int, str] = {}
        for reg in regions:
            tip = _build_hex_tooltip(reg.start, regions, props)
            if tip:
                tip_cache[reg.start] = tip
        for reg in regions:
            row_start = (reg.start // HEX_BPR) * HEX_BPR
            row_end   = ((reg.start + reg.length - 1) // HEX_BPR + 1) * HEX_BPR
            tip = tip_cache.get(reg.start, "")
            if tip:
                for roff in range(row_start, row_end, HEX_BPR):
                    if roff not in row_tip:
                        row_tip[roff] = tip

    table.setUpdatesEnabled(False)
    try:
        for row in range(table.rowCount()):
            it0 = table.item(row, 0)
            if it0 is None:
                continue
            try:
                abs_off = int(it0.text(), 16)
            except ValueError:
                continue
            local_off = abs_off - base_offset
            tip = row_tip.get(local_off, "") if show else ""
            for col in range(table.columnCount()):
                it = table.item(row, col)
                if it is not None:
                    it.setData(Qt.ItemDataRole.ToolTipRole, tip if tip else None)
    finally:
        table.setUpdatesEnabled(True)


def _toggle_hex_tooltips_fn(
    table: QTableWidget,
    show: bool,
    tip_fn,
) -> None:
    """Set or clear ToolTipRole using an arbitrary tip_fn(abs_offset) -> str."""
    table.setUpdatesEnabled(False)
    try:
        for row in range(table.rowCount()):
            it0 = table.item(row, 0)
            if it0 is None:
                continue
            try:
                abs_off = int(it0.text(), 16)
            except ValueError:
                continue
            tip = tip_fn(abs_off) if show else ""
            for col in range(table.columnCount()):
                it = table.item(row, col)
                if it is not None:
                    it.setData(Qt.ItemDataRole.ToolTipRole, tip if tip else None)
    finally:
        table.setUpdatesEnabled(True)


def _build_whole_meta(parser: UAssetParser) -> dict:
    """Build meta dict for the RawBinaryAll hex view.

    Returns a meta dict with a 'tip_fn' callable that accepts an absolute
    file offset and returns an HTML tooltip string by translating the offset
    into the containing export's local coordinate space, then delegating to
    _build_hex_tooltip with that export's regions/properties.
    """
    exp_ranges = []
    for exp in parser.export_map:
        if exp.serial_size > 0:
            exp_ranges.append((
                exp.serial_offset,
                exp.serial_offset + exp.serial_size,
                exp,
            ))

    def tip_fn(abs_offset: int) -> str:
        for start, end, exp in exp_ranges:
            if start <= abs_offset < end:
                local_off = abs_offset - start
                return _build_hex_tooltip(
                    local_off,
                    getattr(exp, "regions", []),
                    getattr(exp, "properties", []),
                )
        return ""

    return {"regions": [], "props": [], "tip_fn": tip_fn}


# ── Fast diff-presence checks (no row materialisation) ────────────────

def _any_diff(diff_rows: List[DiffRow]) -> bool:
    return any(r[2] not in ('same', 'offset') for r in diff_rows)


def _files_differ(pa: Optional[UAssetParser],
                  pb: Optional[UAssetParser]) -> bool:
    """True if the combined binary content of the two assets differs."""
    if pa is None or pb is None:
        return pa is not pb
    return pa._raw != pb._raw or (pa._uexp or b"") != (pb._uexp or b"")


def _extras_differ(pa: Optional[UAssetParser],
                    pb: Optional[UAssetParser], idx: int) -> bool:
    """True if the untyped extra data of export[idx] differs."""
    data_a = pa.export_map[idx].extras if (pa and idx < len(pa.export_map)) else b""
    data_b = pb.export_map[idx].extras if (pb and idx < len(pb.export_map)) else b""
    return data_a != data_b


def _extras_fnames_cascade_only(pa: Optional[UAssetParser],
                                 pb: Optional[UAssetParser],
                                 idx: int) -> bool:
    """Return True if the extras difference is purely a FName index cascade.

    When NameMap entries are inserted or deleted, FName integer indices stored
    in export bodies shift to account for the renumbering.  These changes are
    semantically equivalent — the referenced name strings are unchanged.

    We detect this pattern by checking that:
      1. Both sides have the same extras length (no bytes added/removed).
      2. Every changed byte differs by an integer in the range
         [min_shift, max_shift] where the shift bounds are derived from the
         NameMap changes — specifically, the number of entries removed/added
         before any given index.  A removed entry at position P causes all
         stored indices > P to decrement by 1; an added entry at position P
         causes all stored indices >= P to increment by 1.  We conservatively
         accept any delta in [-removals, +additions].
      3. No changed byte has delta == 0 (trivially satisfied by the loop).

    False positives are theoretically possible but extremely unlikely in
    practice: a coincidental single-byte value change of ±1 that happens
    to match the cascade range would need to appear in what is otherwise
    a stable binary region.
    """
    if pa is None or pb is None:
        return False
    data_a = pa.export_map[idx].extras if idx < len(pa.export_map) else b""
    data_b = pb.export_map[idx].extras if idx < len(pb.export_map) else b""
    if data_a == data_b:
        return False
    if len(data_a) != len(data_b):
        return False

    nm_a = len(pa.name_map)
    nm_b = len(pb.name_map)
    if nm_a == nm_b:
        return False

    # Compute the allowed shift range based on NameMap size changes.
    # If entries were removed the cascade shifts are negative (indices shrink).
    # If entries were added the cascade shifts are positive (indices grow).
    # Mixed add/remove: shifts can range from -(#removed) to +(#added).
    # We build this conservatively without knowing exact insertion positions.
    removals = sum(1 for e in pa.name_map if not any(
        eb.name == e.name for eb in pb.name_map)) if hasattr(pa.name_map[0], 'name') else max(0, nm_a - nm_b)
    additions = sum(1 for e in pb.name_map if not any(
        ea.name == e.name for ea in pa.name_map)) if hasattr(pb.name_map[0], 'name') else max(0, nm_b - nm_a)

    if removals == 0 and additions == 0:
        return False

    min_delta = -removals
    max_delta = additions

    return all(min_delta <= (data_b[i] - data_a[i]) <= max_delta
               for i in range(len(data_a)) if data_a[i] != data_b[i])


def _export_data_differs(pa: Optional[UAssetParser],
                         pb: Optional[UAssetParser],
                         idx: int) -> bool:
    """True if the full serialised data of export[idx] differs."""
    data_a = pa.export_map[idx].data if (pa and idx < len(pa.export_map)) else b""
    data_b = pb.export_map[idx].data if (pb and idx < len(pb.export_map)) else b""
    return data_a != data_b


# ── High-level diff summary ───────────────────────────────────────────

def asset_diff_summary(pa: UAssetParser,
                       pb: UAssetParser) -> List[Tuple[str, int, str]]:
    """Return a concise summary of differences between two parsed assets.

    Each element is (section, diff_count, detail) where *detail* is a
    human-readable string that fits comfortably in a table cell, e.g.:
        ("Properties [Export #1]", 3, "Health, MaxHealth, +1 added")

    Sections are checked in order:
        Header fields → NameMap → Imports → ExportInfo →
        per-export Properties / ExtraData → (raw binary skipped — too noisy)
    """
    result: List[Tuple[str, int, str]] = []

    # ── Header ───────────────────────────────────────────────────────
    # Only report fields that are NOT pure offset/count cascades.
    _HEADER_OFFSET_KEYS = {
        "TotalHeaderSize", "NameOffset", "ExportOffset", "ImportOffset",
        "DependsOffset", "BulkDataStartOffset", "AssetRegistryDataOffset",
        "ThumbnailTableOffset",
    }
    gen_rows = _diff_general(pa, pb)
    gen_diffs_real = [
        (ra[0] if ra else rb[0])
        for ra, rb, s in gen_rows
        if s != 'same' and (ra[0] if ra else rb[0]) not in _HEADER_OFFSET_KEYS
    ]
    gen_diffs_offset = [
        (ra[0] if ra else rb[0])
        for ra, rb, s in gen_rows
        if s != 'same' and (ra[0] if ra else rb[0]) in _HEADER_OFFSET_KEYS
    ]
    if gen_diffs_real:
        result.append(("Header", len(gen_diffs_real),
                        ", ".join(gen_diffs_real[:5]) + (" …" if len(gen_diffs_real) > 5 else "")))

    # ── NameMap ──────────────────────────────────────────────────────
    nm_rows = _diff_namemap(pa, pb)
    nm_diff = sum(1 for _, _, s in nm_rows if s not in ('same', 'offset'))
    if nm_diff:
        added   = [rb[1] for _, rb, s in nm_rows if s == 'only_b' and rb]
        removed = [ra[1] for ra, _, s in nm_rows if s == 'only_a' and ra]
        changed = sum(1 for _, _, s in nm_rows if s == 'diff')
        parts = []
        if added:   parts.append(f"+{len(added)}: {', '.join(added[:3])}")
        if removed: parts.append(f"-{len(removed)}: {', '.join(removed[:3])}")
        if changed: parts.append(f"~{changed} hash changed")
        result.append(("NameMap", nm_diff, "  ".join(parts)))

    # ── Imports ──────────────────────────────────────────────────────
    imp_rows = _diff_imports(pa, pb)
    imp_diff = sum(1 for _, _, s in imp_rows if s not in ('same', 'offset'))
    if imp_diff:
        result.append(("Imports", imp_diff, f"{imp_diff} import{'s' if imp_diff!=1 else ''} differ"))

    # ── ExportInfo ───────────────────────────────────────────────────
    ei_rows = _diff_export_info(pa, pb)
    ei_diff = sum(1 for _, _, s in ei_rows if s not in ('same', 'offset'))
    if ei_diff:
        # Build a readable detail: list which fields changed per differing export
        # col indices: 0=idx, 1=name, 2=class_str, 3=super_str, 4=serial_offset, 5=serial_size, 6=is_asset
        _EI_COL_NAMES = {2: "class", 3: "super", 5: "SerialSize", 6: "is_asset"}
        parts = []
        serial_size_only = True   # track whether ALL real diffs are SerialSize-only
        for ra, rb, s in ei_rows:
            if s in ('same', 'offset'):
                continue
            name = (ra[1] if ra else None) or (rb[1] if rb else None) or "?"
            changed_cols = []
            if ra and rb:
                for c in range(len(ra)):
                    if ra[c] == rb[c]:
                        continue
                    if c == 4:   # serial_offset — always offset
                        continue
                    if c in {2, 3} and _norm_export_str(ra[c]) == _norm_export_str(rb[c]):
                        continue
                    if c != 5:
                        serial_size_only = False
                    col_label = _EI_COL_NAMES.get(c, f"col{c}")
                    if c == 5:   # SerialSize — show delta
                        try:
                            delta = int(rb[c]) - int(ra[c])
                            changed_cols.append(f"SerialSize {delta:+d}B")
                        except ValueError:
                            changed_cols.append(f"SerialSize {ra[c]}→{rb[c]}")
                    else:
                        changed_cols.append(f"{col_label}({ra[c]}→{rb[c]})")
            elif ra is None:
                changed_cols.append("added")
                serial_size_only = False
            else:
                changed_cols.append("removed")
                serial_size_only = False
            if changed_cols:
                parts.append(f"{name}: {', '.join(changed_cols)}")

        # When ALL diffs are SerialSize-only and NameMap has deletions, the body
        # shrinkage is a pure consequence of those NameMap entries being removed
        # (they were serialised as property names inside the export body).
        # Per-export Props sections already report this as "PrimitiveCustomTag(值变化)"
        # etc., so suppress the ExportInfo section to avoid double-counting noise.
        removed_nm = [ra[1] for ra, _, s in nm_rows if s == 'only_a' and ra]
        if serial_size_only and removed_nm:
            pass   # suppressed — Props sections carry the attribution
        else:
            detail = "  ".join(parts[:4])
            if len(parts) > 4:
                detail += f" …(+{len(parts)-4})"
            result.append(("ExportInfo", ei_diff, detail))

    # ── Per-export properties + extra data ───────────────────────────
    n_exports = max(len(pa.export_map), len(pb.export_map))
    for i in range(n_exports):
        exp_name_a = str(pa.export_map[i].object_name) if i < len(pa.export_map) else ""
        exp_name_b = str(pb.export_map[i].object_name) if i < len(pb.export_map) else ""
        exp_name   = exp_name_a or exp_name_b or f"Export #{i}"
        label      = f"#{i} {exp_name}"

        # Fast path: if the raw serialised data for this export is byte-for-byte
        # identical there is nothing to report — skip the heavier property / extra
        # data diffing entirely.
        if not _export_data_differs(pa, pb, i):
            continue

        # Properties
        prop_rows = _diff_props(pa, pb, i)
        prop_diff_rows = [(ra, rb) for ra, rb, s in prop_rows if s not in ('same', 'offset')]
        if prop_diff_rows:
            parts = []
            for ra, rb in prop_diff_rows[:6]:
                name  = ra[0] if ra else rb[0]
                val_a = ra[3] if ra else ""
                val_b = rb[3] if rb else ""
                if val_a != val_b and (val_a or val_b):
                    parts.append(f"{name}(值变化)")
                else:
                    parts.append(str(name))
            detail = ", ".join(parts)
            if len(prop_diff_rows) > 6:
                detail += f" … (+{len(prop_diff_rows)-6})"
            result.append((f"Props {label}", len(prop_diff_rows), detail))

        # Extra (untyped binary after properties)
        if _extras_differ(pa, pb, i):
            if _extras_fnames_cascade_only(pa, pb, i):
                pass  # FName index cascade — semantically equivalent, skip
            else:
                extra_a = len(pa.export_map[i].extras) if i < len(pa.export_map) else 0
                extra_b = len(pb.export_map[i].extras) if i < len(pb.export_map) else 0
                detail  = f"{extra_a} B → {extra_b} B" if extra_a != extra_b else f"{extra_a} B (content changed)"
                result.append((f"ExtraData {label}", 1, detail))

    return result


# ─────────────────────────────────────────────────────────────────────
# Fill both tables from diff rows
# ─────────────────────────────────────────────────────────────────────

def _build_hex_tooltip(row_offset: int, regions: list, props: list) -> str:
    """Build an HTML tooltip string for a hex row at *row_offset*.

    Finds all ParsedRegion entries that overlap the 16-byte window
    [row_offset, row_offset+HEX_BPR) and formats each one with its
    field name, type, value and byte-range.  Returns '' if no regions hit.
    """
    row_end  = row_offset + HEX_BPR
    hits     = [r for r in regions
                if r.start < row_end and r.start + r.length > row_offset]
    if not hits:
        return ""

    prop_map = {p.serial_offset: p for p in props}
    lines    = []

    for reg in hits:
        span = f"[{reg.start:#x} – {reg.start + reg.length - 1:#x}]  {reg.length} B"

        if reg.kind == "property":
            p = prop_map.get(reg.start)
            if p:
                val_parts = [v for v in (p.value, p.value2, p.value3,
                                         p.value4, p.value5) if v]
                val_str = ",  ".join(val_parts) if val_parts else "—"
                type_str = p.prop_type + (f" ({p.variant})" if p.variant else "")
                lines.append(
                    f"<b>{reg.name}</b>&nbsp;&nbsp;<i>{type_str}</i><br>"
                    f"&nbsp;&nbsp;值:&nbsp;<tt>{val_str}</tt><br>"
                    f"&nbsp;&nbsp;<small>{span}</small>"
                )
            else:
                lines.append(
                    f"<b>{reg.name}</b>&nbsp;&nbsp;<i>property</i><br>"
                    f"&nbsp;&nbsp;<small>{span}</small>"
                )
        elif reg.kind == "none":
            lines.append(
                f"<b>None</b>&nbsp;&nbsp;<i>属性流终止符</i><br>"
                f"&nbsp;&nbsp;<small>{span}</small>"
            )
        elif reg.kind == "preheader":
            lines.append(
                f"<b>PreHeader</b>&nbsp;&nbsp;<i>序列化头</i><br>"
                f"&nbsp;&nbsp;<small>{span}</small>"
            )
        elif reg.kind == "objectguid":
            lines.append(
                f"<b>ObjectGuid</b>&nbsp;&nbsp;<i>对象 GUID</i><br>"
                f"&nbsp;&nbsp;<small>{span}</small>"
            )
        elif reg.kind == "extras":
            lines.append(
                f"<b>Extras</b>&nbsp;&nbsp;<i>未解析的额外数据</i><br>"
                f"&nbsp;&nbsp;<small>{span}</small>"
            )
        else:
            lines.append(
                f"<b>{reg.name}</b><br>"
                f"&nbsp;&nbsp;<small>{span}</small>"
            )

    return "<hr style='margin:3px 0'/>".join(lines)


def _resize_plain_pair_columns(ta: QTableWidget, tb: QTableWidget) -> None:
    """Sync column widths on both diff tables.

    Instead of Qt's resizeColumnsToContents() which scans every cell (O(rows×cols)),
    we measure only the header text + the first 200 rows in Python to estimate widths.
    This keeps switching tree nodes fast even on large tables like NameMap (10 k+ rows).
    """
    n_cols  = ta.columnCount()
    sample  = min(ta.rowCount(), 200)
    fm      = ta.fontMetrics()
    minimum = max(ta.horizontalHeader().minimumSectionSize(),
                  tb.horizontalHeader().minimumSectionSize())

    widths: List[int] = []
    for c in range(n_cols):
        # Start from header width
        hdr_a = ta.horizontalHeaderItem(c)
        hdr_b = tb.horizontalHeaderItem(c)
        w = max(
            fm.horizontalAdvance(hdr_a.text()) + 16 if hdr_a else minimum,
            fm.horizontalAdvance(hdr_b.text()) + 16 if hdr_b else minimum,
            minimum,
        )
        # Sample up to 200 rows
        for row in range(sample):
            for tbl in (ta, tb):
                it = tbl.item(row, c)
                if it:
                    tw = fm.horizontalAdvance(it.text()) + 16
                    if tw > w:
                        w = tw
        widths.append(min(w, PLAIN_COLUMN_MAX_WIDTH))

    for c, w in enumerate(widths):
        ta.setColumnWidth(c, w)
        tb.setColumnWidth(c, w)


@timeit(tag="perf")
def _fill_pair(ta: QTableWidget, tb: QTableWidget,
               headers_a: List[str], headers_b: List[str],
               diff_rows: List[DiffRow],
               diff_only: bool,
               mono: bool = False,
               meta_a: Optional[dict] = None,
               meta_b: Optional[dict] = None,
               show_tooltips: bool = False) -> Tuple[int, List[int]]:
    """Populate both tables with aligned diff rows.

    meta_a / meta_b — for hex views, dicts with keys:
        'regions'  : List[ParsedRegion]   (exp.regions)
        'props'    : List[PropertyEntry]  (exp.properties)
        'tip_fn'   : Optional[Callable[[int], str]]  overrides tooltip building;
                     called with the absolute row offset, returns HTML string.
    These are stored per-row in _ROLE_HEX_META so ByteHexDelegate
    can build hover tooltips.

    Returns (diff_count, diff_row_indices) where diff_row_indices is the
    list of *visible* row numbers that contain a difference — used by
    the navigation buttons.
    """
    _setup(ta, headers_a, mono)
    _setup(tb, headers_b, mono)

    def make_item(value: str) -> QTableWidgetItem:
        return _item(value, show_tooltip=not mono)

    visible = [dr for dr in diff_rows if not (diff_only and dr[2] == 'same')]

    ta.setRowCount(len(visible))
    tb.setRowCount(len(visible))

    diff_count   = 0
    diff_indices: List[int] = []

    ta.setUpdatesEnabled(False)
    tb.setUpdatesEnabled(False)
    for row, (ra, rb, status) in enumerate(visible):

        if status == 'diff':
            diff_count += 1
            diff_indices.append(row)

            n_cols = max(len(ra) if ra else 0, len(rb) if rb else 0)

            # Per-byte diff mask for hex rows (mono=True, hex col=1, ascii col=2)
            byte_mask: Optional[List[bool]] = None
            if mono and ra is not None and rb is not None:
                ba = _hex_bytes_from_row(ra)
                bb = _hex_bytes_from_row(rb)
                n  = max(len(ba), len(bb))
                byte_mask = [
                    (ba[i] if i < len(ba) else -1) != (bb[i] if i < len(bb) else -1)
                    for i in range(n)
                ]

            for c in range(n_cols):
                va = ra[c] if (ra and c < len(ra)) else ""
                vb = rb[c] if (rb and c < len(rb)) else ""
                cell_diff = (va != vb)
                it_a = make_item(va)
                it_b = make_item(vb)

                if mono and byte_mask is not None and c in (1, 2):
                    col_type = 'hex' if c == 1 else 'ascii'
                    it_a.setData(_ROLE_DIFF_MASK, byte_mask)
                    it_a.setData(_ROLE_COL_TYPE,  col_type)
                    it_a.setData(_ROLE_ROW_BG,     COL_DIFF)
                    it_b.setData(_ROLE_DIFF_MASK, byte_mask)
                    it_b.setData(_ROLE_COL_TYPE,  col_type)
                    it_b.setData(_ROLE_ROW_BG,     COL_DIFF)
                elif cell_diff:
                    it_a.setBackground(COL_DIFF)
                    it_b.setBackground(COL_DIFF)

                ta.setItem(row, c, it_a)
                tb.setItem(row, c, it_b)

            # Colour non-hex/ascii cells (offset, region) with the row bg
            if mono and byte_mask is not None:
                for c in [0] + ([3] if n_cols > 3 else []):
                    for tbl, r in ((ta, ra), (tb, rb)):
                        it = tbl.item(row, c)
                        if it is None:
                            it = make_item("")
                            tbl.setItem(row, c, it)
                        it.setBackground(COL_DIFF)

        elif status == 'offset':
            # Offset-only change: highlight only the cells that differ (amber),
            # leave matching cells unstyled — row stays in its natural position.
            n_cols = max(len(ra) if ra else 0, len(rb) if rb else 0)
            for c in range(n_cols):
                va = ra[c] if (ra and c < len(ra)) else ""
                vb = rb[c] if (rb and c < len(rb)) else ""
                it_a = make_item(va)
                it_b = make_item(vb)
                if va != vb:
                    it_a.setBackground(COL_OFFSET)
                    it_b.setBackground(COL_OFFSET)
                ta.setItem(row, c, it_a)
                tb.setItem(row, c, it_b)

        elif status == 'only_a':
            diff_count += 1
            diff_indices.append(row)
            if ra is not None:
                for c, v in enumerate(ra):
                    it = make_item(v)
                    it.setBackground(COL_ONLY_A)
                    ta.setItem(row, c, it)
            for c in range(ta.columnCount()):
                it = make_item("")
                it.setBackground(COL_ONLY_B)
                tb.setItem(row, c, it)

        elif status == 'only_b':
            diff_count += 1
            diff_indices.append(row)
            for c in range(tb.columnCount()):
                it = make_item("")
                it.setBackground(COL_ONLY_A)
                ta.setItem(row, c, it)
            if rb is not None:
                for c, v in enumerate(rb):
                    it = make_item(v)
                    it.setBackground(COL_ONLY_B)
                    tb.setItem(row, c, it)

        else:  # 'same'
            if ra is not None:
                for c, v in enumerate(ra):
                    ta.setItem(row, c, make_item(v))
            if rb is not None:
                for c, v in enumerate(rb):
                    tb.setItem(row, c, make_item(v))

        # ── Attach comparison metadata only; tooltips are disabled ────
        if mono and (meta_a or meta_b):
            # Offset string is in col 0, e.g. "0x000000A0"
            row_data = ra or rb
            if row_data:
                try:
                    row_off = int(row_data[0], 16)
                except (ValueError, IndexError):
                    row_off = row * HEX_BPR

                if meta_a:
                    m = {"offset": row_off,
                         "regions": meta_a.get("regions", []),
                         "props":   meta_a.get("props",   [])}
                    if show_tooltips:
                        tip_fn = meta_a.get("tip_fn")
                        tip = tip_fn(row_off) if tip_fn else _build_hex_tooltip(
                            row_off, meta_a.get("regions", []), meta_a.get("props", []))
                    else:
                        tip = ""
                    for c in range(ta.columnCount()):
                        it = ta.item(row, c)
                        if it:
                            it.setData(_ROLE_HEX_META, m)
                            if tip:
                                it.setData(Qt.ItemDataRole.ToolTipRole, tip)

                if meta_b:
                    m = {"offset": row_off,
                         "regions": meta_b.get("regions", []),
                         "props":   meta_b.get("props",   [])}
                    if show_tooltips:
                        tip_fn = meta_b.get("tip_fn")
                        tip = tip_fn(row_off) if tip_fn else _build_hex_tooltip(
                            row_off, meta_b.get("regions", []), meta_b.get("props", []))
                    else:
                        tip = ""
                    for c in range(tb.columnCount()):
                        it = tb.item(row, c)
                        if it:
                            it.setData(_ROLE_HEX_META, m)
                            if tip:
                                it.setData(Qt.ItemDataRole.ToolTipRole, tip)

    ta.setUpdatesEnabled(True)
    tb.setUpdatesEnabled(True)

    if not mono:
        _resize_plain_pair_columns(ta, tb)

    return diff_count, diff_indices


# ─────────────────────────────────────────────────────────────────────
# CompareDialog
# ─────────────────────────────────────────────────────────────────────

class ComparePage(QWidget):
    close_ready = pyqtSignal()

    def __init__(self, parent=None, initial_parser: Optional[UAssetParser] = None,
                 initial_path: Optional[str] = None):
        super().__init__(parent)

        self._parser_a: Optional[UAssetParser] = None
        self._parser_b: Optional[UAssetParser] = None
        self._path_a: Optional[str] = None
        self._path_b: Optional[str] = None
        self._load_generation = {'a': 0, 'b': 0}
        self._pair_generation = 0
        self._pending_pair = None
        self._load_workers = set()
        self._active_loads = set()
        self._close_pending = False
        self._closing_after_workers = False
        self._diff_cache = {}

        # binary diff worker state
        self._diff_worker: Optional[BinaryDiffWorker] = None
        self._diff_req: int = 0   # generation counter; stale results are ignored

        # diff-navigation state
        self._diff_indices: List[int] = []   # visible row indices with diffs
        self._nav_pos: int = -1              # current position in _diff_indices
        self._syncing_scroll = False         # guard for scroll sync

        self._build_ui()

        if initial_parser is not None and initial_path is not None:
            self._parser_a = initial_parser
            self._path_a   = initial_path
            self._edit_a.setCurrentText(initial_path)
            self._refresh_tree()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)
        self.setStyleSheet(dialog_control_qss(self))

        # ── Top toolbar ──────────────────────────────────────────────
        top_grid = QGridLayout()
        top_grid.setColumnStretch(1, 1)
        top_grid.setSpacing(6)

        self._btn_open_a = QPushButton("打开左侧…")
        self._edit_a = QComboBox()
        self._edit_a.setEditable(True)
        self._edit_a.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._edit_a.setDuplicatesEnabled(False)
        self._edit_a.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._edit_a.lineEdit().setPlaceholderText("左侧资产路径…")

        self._btn_open_b = QPushButton("打开右侧…")
        self._edit_b = QComboBox()
        self._edit_b.setEditable(True)
        self._edit_b.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._edit_b.setDuplicatesEnabled(False)
        self._edit_b.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._edit_b.lineEdit().setPlaceholderText("右侧资产路径…")

        top_grid.addWidget(QLabel("左侧:"),    0, 0)
        top_grid.addWidget(self._edit_a,       0, 1)
        top_grid.addWidget(self._btn_open_a,   0, 2)
        top_grid.addWidget(QLabel("右侧:"),    1, 0)
        top_grid.addWidget(self._edit_b,       1, 1)
        top_grid.addWidget(self._btn_open_b,   1, 2)
        root.addLayout(top_grid)

        # ── Options + nav row ────────────────────────────────────────
        top = QHBoxLayout()

        self._diff_only_cb  = QCheckBox("仅显示差异")
        self._diff_only_cb.setToolTip("只显示存在差异的行")
        self._diff_lbl      = QLabel("差异: —")

        top.addWidget(self._diff_only_cb)
        top.addSpacing(8)
        top.addWidget(self._diff_lbl)
        top.addStretch()

        # ── Navigation buttons ────────────────────────────────────────
        self._btn_first = QPushButton("首项")
        self._btn_first.setToolTip("跳到第一个差异位置")
        self._btn_prev  = QPushButton("上一个")
        self._btn_prev.setToolTip("跳到上一个差异位置")
        self._nav_lbl   = QLabel("—")
        self._nav_lbl.setMinimumWidth(80)
        self._nav_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._btn_next  = QPushButton("下一个")
        self._btn_next.setToolTip("跳到下一个差异位置")
        self._btn_last  = QPushButton("末项")
        self._btn_last.setToolTip("跳到最后一个差异位置")
        for btn in (self._btn_first, self._btn_prev, self._btn_next, self._btn_last):
            btn.setMinimumWidth(64)
            btn.setEnabled(False)

        self._btn_export_fields = QPushButton("导出字段频率")
        self._btn_export_fields.setToolTip("将当前选中行的字段名、Export、文件路径导出为 CSV")
        self._btn_export_fields.setEnabled(False)

        top.addWidget(self._btn_first)
        top.addWidget(self._btn_prev)
        top.addWidget(self._nav_lbl)
        top.addWidget(self._btn_next)
        top.addWidget(self._btn_last)
        top.addSpacing(12)
        top.addWidget(self._btn_export_fields)
        root.addLayout(top)

        # ── Main splitter ─────────────────────────────────────────────
        main_split = QSplitter(Qt.Orientation.Horizontal)

        # Left: tree
        self._tree = QTreeWidget()
        self._tree.setHeaderLabel("内容")
        self._tree.setMinimumWidth(200)
        self._tree.setMaximumWidth(300)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._tree.header().setSectionResizeMode(0, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setStretchLastSection(False)
        self._tree.setItemDelegate(OutlineSelectionDelegate(self._tree))
        main_split.addWidget(self._tree)

        # Right: two tables side-by-side
        right_split = QSplitter(Qt.Orientation.Horizontal)

        self._table_a = QTableWidget()
        self._table_a.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table_a.setMouseTracking(False)
        self._table_a.viewport().setMouseTracking(False)
        self._table_a.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table_a.customContextMenuRequested.connect(
            lambda pos: self._show_table_context_menu(self._table_a, pos)
        )
        self._table_b = QTableWidget()
        self._table_b.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table_b.setMouseTracking(False)
        self._table_b.viewport().setMouseTracking(False)
        self._table_b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table_b.customContextMenuRequested.connect(
            lambda pos: self._show_table_context_menu(self._table_b, pos)
        )

        # Install per-byte-diff delegates on both tables.
        self._table_a.setItemDelegate(ByteHexDelegate(self._table_a))
        self._table_b.setItemDelegate(ByteHexDelegate(self._table_b))

        right_split.addWidget(self._table_a)
        right_split.addWidget(self._table_b)
        right_split.setStretchFactor(0, 1)
        right_split.setStretchFactor(1, 1)
        right_split.setSizes([600, 600])
        main_split.addWidget(right_split)
        main_split.setStretchFactor(0, 0)
        main_split.setStretchFactor(1, 1)
        main_split.setSizes([200, 1200])

        root.addWidget(main_split, 1)

        # ── Status bar ────────────────────────────────────────────────
        self._status = QStatusBar()
        self._status.setSizeGripEnabled(False)
        self._load_progress = QProgressBar()
        self._load_progress.setRange(0, 2)
        self._load_progress.setValue(0)
        self._load_progress.setMinimumWidth(150)
        self._load_progress.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._load_progress.setTextVisible(True)
        self._load_progress.setFormat("正在加载 %v / %m")
        self._load_progress.setVisible(False)
        self._status.addPermanentWidget(self._load_progress)
        root.addWidget(self._status)

        # ── Signals ──────────────────────────────────────────────────
        self._btn_open_a.clicked.connect(lambda: self._open_side('a'))
        self._btn_open_b.clicked.connect(lambda: self._open_side('b'))
        self._edit_a.lineEdit().returnPressed.connect(lambda: self._load_from_edit('a'))
        self._edit_b.lineEdit().returnPressed.connect(lambda: self._load_from_edit('b'))
        self._diff_only_cb.toggled.connect(self._refresh_tables)
        self._tree.itemSelectionChanged.connect(self._on_tree_selection)

        self._btn_first.clicked.connect(self._nav_first)
        self._btn_prev.clicked.connect(self._nav_prev)
        self._btn_next.clicked.connect(self._nav_next)
        self._btn_last.clicked.connect(self._nav_last)
        self._btn_export_fields.clicked.connect(self._on_export_field_freq)

        # Synchronized vertical scrolling
        self._table_a.verticalScrollBar().valueChanged.connect(self._sync_a_to_b)
        self._table_b.verticalScrollBar().valueChanged.connect(self._sync_b_to_a)

        # Synchronized row selection — clicking a row in one table selects the same row in the other
        self._table_a.itemSelectionChanged.connect(self._sync_selection_a_to_b)
        self._table_b.itemSelectionChanged.connect(self._sync_selection_b_to_a)

        self._load_history()

    # ------------------------------------------------------------------
    # History helpers
    # ------------------------------------------------------------------

    _ASSET_HISTORY_MAX = 12

    def _load_history(self):
        s = QSettings("SilverPalace", "AssetGUI")
        for combo, key in [
            (self._edit_a, "asset_compare/history_a"),
            (self._edit_b, "asset_compare/history_b"),
        ]:
            hist = s.value(key, [])
            if isinstance(hist, str):
                hist = [hist]
            combo.addItems(hist)
            combo.setCurrentIndex(-1)
            combo.lineEdit().clear()

    def _save_history(self, side: str, path: str):
        key = f"asset_compare/history_{'a' if side == 'a' else 'b'}"
        combo = self._edit_a if side == 'a' else self._edit_b
        s = QSettings("SilverPalace", "AssetGUI")
        hist = s.value(key, [])
        if isinstance(hist, str):
            hist = [hist]
        hist = [p for p in hist if p != path]
        hist.insert(0, path)
        hist = hist[:self._ASSET_HISTORY_MAX]
        s.setValue(key, hist)
        combo.blockSignals(True)
        current = combo.currentText()
        combo.clear()
        combo.addItems(hist)
        combo.setCurrentText(current)
        combo.blockSignals(False)

    def _show_table_context_menu(self, table: QTableWidget, pos) -> None:
        item = table.itemAt(pos)
        if item is None:
            return

        menu = QMenu(table)
        copy_action = menu.addAction("复制单元格内容")
        selected_action = menu.exec(table.viewport().mapToGlobal(pos))
        if selected_action == copy_action:
            QApplication.clipboard().setText(item.text())

    # ------------------------------------------------------------------
    # File loading
    # ------------------------------------------------------------------

    def _load_from_edit(self, side: str):
        """Load a file from the path currently typed in the edit box."""
        edit = self._edit_a if side == 'a' else self._edit_b
        path = edit.currentText().strip()
        if not path:
            return
        # Already loaded — don't reload unless path changed
        current = self._path_a if side == 'a' else self._path_b
        if path == current:
            return
        if not os.path.isfile(path):
            self._status.showMessage(f"路径不存在: {path}")
            return
        self._load_path(side, path)

    def _load_path(self, side: str, path: str):
        self._pair_generation += 1
        if self._pending_pair:
            other = 'b' if side == 'a' else 'a'
            self._load_generation[other] += 1
            self._cancel_side_workers(other)
        self._pending_pair = None
        self._load_generation[side] += 1
        self._cancel_side_workers(side)
        generation = self._load_generation[side]
        self._set_loading((side,))
        self._start_load_worker(path, generation, side)
        label = "左侧" if side == 'a' else "右侧"
        self._status.showMessage(f"正在加载{label}: {os.path.basename(path)}…")

    def _set_loading(self, slots) -> None:
        self._active_loads = set(slots)
        total = len(self._active_loads)
        self._load_progress.setRange(0, total)
        self._load_progress.setValue(0)
        self._load_progress.setVisible(total > 0)
        self._btn_open_a.setEnabled('a' not in self._active_loads)
        self._btn_open_b.setEnabled('b' not in self._active_loads)
        self._edit_a.setEnabled('a' not in self._active_loads)
        self._edit_b.setEnabled('b' not in self._active_loads)

    def _finish_loading_slot(self, slot: str) -> None:
        if slot not in self._active_loads:
            return
        self._active_loads.discard(slot)
        total = self._load_progress.maximum()
        self._load_progress.setValue(total - len(self._active_loads))
        if not self._active_loads:
            self._load_progress.setVisible(False)
        self._btn_open_a.setEnabled('a' not in self._active_loads)
        self._btn_open_b.setEnabled('b' not in self._active_loads)
        self._edit_a.setEnabled('a' not in self._active_loads)
        self._edit_b.setEnabled('b' not in self._active_loads)

    def _start_load_worker(self, path: str, generation: int, slot: str) -> None:
        worker = AssetLoadWorker(generation, slot, path, parent=self)
        worker.loaded.connect(self._on_asset_loaded)
        worker.load_failed.connect(self._on_asset_load_failed)
        worker.finished.connect(lambda w=worker: self._on_load_thread_finished(w))
        self._load_workers.add(worker)
        worker.start()

    def _cancel_side_workers(self, side: str) -> None:
        for worker in tuple(self._load_workers):
            if worker.slot == side:
                worker.cancel()

    def _on_asset_loaded(self, generation: int, slot: str,
                         path: str, parser: UAssetParser) -> None:
        if self._close_pending or generation != self._load_generation.get(slot):
            return

        self._finish_loading_slot(slot)
        pending = self._pending_pair
        if pending and pending['generations'].get(slot) == generation:
            pending['results'][slot] = (path, parser)
            if len(pending['results']) == 2:
                left_path, left_parser = pending['results']['a']
                right_path, right_parser = pending['results']['b']
                self._pending_pair = None
                self._commit_pair(left_path, left_parser, right_path, right_parser)
            return

        self._pending_pair = None
        if slot == 'a':
            self._parser_a, self._path_a = parser, path
            self._edit_a.setCurrentText(path)
        else:
            self._parser_b, self._path_b = parser, path
            self._edit_b.setCurrentText(path)
        self._save_history(slot, path)
        self._diff_cache.clear()
        self._cancel_diff_worker()
        self._refresh_tree()

    def _on_asset_load_failed(self, generation: int, slot: str,
                              path: str, message: str) -> None:
        if self._close_pending or generation != self._load_generation.get(slot):
            return
        self._finish_loading_slot(slot)
        label = "左侧" if slot == 'a' else "右侧"
        if self._pending_pair:
            self._pair_generation += 1
            self._pending_pair = None
            other = 'b' if slot == 'a' else 'a'
            self._load_generation[other] += 1
            self._cancel_side_workers(other)
            self._finish_loading_slot(other)
        QMessageBox.critical(self, f"打开{label}失败", f"{path}\n\n{message}")
        self._status.showMessage(f"{label}加载失败: {os.path.basename(path)}")

    def _on_load_thread_finished(self, worker: AssetLoadWorker) -> None:
        self._load_workers.discard(worker)
        worker.deleteLater()
        if self._closing_after_workers and not self._load_workers:
            self._closing_after_workers = False
            self.close_ready.emit()

    def load_paths(self, path_a: str, path_b: str, navigate_to: str = "") -> None:
        self._navigate_to_after_load = navigate_to
        self._pair_generation += 1
        for side in ('a', 'b'):
            self._load_generation[side] += 1
            self._cancel_side_workers(side)
        generations = dict(self._load_generation)
        self._pending_pair = {
            'generations': generations,
            'results': {},
        }
        self._set_loading(('a', 'b'))
        self._status.showMessage("正在并发加载左右资产…")
        self._start_load_worker(path_a, generations['a'], 'a')
        self._start_load_worker(path_b, generations['b'], 'b')

    def _commit_pair(self, path_a: str, parser_a: UAssetParser,
                     path_b: str, parser_b: UAssetParser) -> None:
        self._parser_a, self._path_a = parser_a, path_a
        self._parser_b, self._path_b = parser_b, path_b
        self._edit_a.setCurrentText(path_a)
        self._edit_b.setCurrentText(path_b)
        self._save_history('a', path_a)
        self._save_history('b', path_b)
        self._diff_cache.clear()
        self._cancel_diff_worker()
        self._refresh_tree()
        self._status.showMessage("左右资产加载完成。")
        if getattr(self, '_navigate_to_after_load', ''):
            self.navigate_to_section(self._navigate_to_after_load)
            self._navigate_to_after_load = ""

    def navigate_to_section(self, section: str) -> None:
        """定位树节点到指定 section，如 'Props #3 SomeMesh' 或 'NameMap'。"""
        if not section:
            return
        import re as _re

        # 解析 section 名，判断是顶层节点还是 Export 子节点
        # Props #3 SomeMesh → Export index 2, Properties 节点
        # ExtraData #3 SomeMesh → Export index 2, Extra Data 节点
        # NameMap / Imports / Header / ExportInfo → 顶层节点
        m = _re.match(r'^(Props|ExtraData)\s+#(\d+)', section, _re.IGNORECASE)
        if m:
            kind      = m.group(1).lower()   # "props" or "extradata"
            exp_idx   = int(m.group(2))       # 0-based (display is now 0-based)
            target    = self._find_export_subnode(exp_idx, kind)
        else:
            sec_lower = section.lower()
            mode_map  = {
                'namemap':     'Name Map',
                'name map':    'Name Map',
                'imports':     'Imports',
                'header':      'General Information',
                'exportinfo':  'Export Information',
                'export information': 'Export Information',
            }
            label = next((v for k, v in mode_map.items() if k in sec_lower), None)
            target = self._find_toplevel_node(label) if label else None

        if target:
            # 展开父节点链
            parent = target.parent()
            while parent:
                parent.setExpanded(True)
                parent = parent.parent()
            self._tree.setCurrentItem(target)
            self._tree.scrollToItem(target)

    def _find_toplevel_node(self, label: str):
        for i in range(self._tree.topLevelItemCount()):
            item = self._tree.topLevelItem(i)
            if item.text(0) == label:
                return item
        return None

    def _find_export_subnode(self, exp_idx: int, kind: str):
        """kind: 'props' | 'extradata'"""
        exp_root = None
        for i in range(self._tree.topLevelItemCount()):
            if self._tree.topLevelItem(i).text(0) == "Export Data":
                exp_root = self._tree.topLevelItem(i)
                break
        if exp_root is None:
            return None
        # Export Data 下按顺序有 n_exports 个子节点
        if exp_idx < 0 or exp_idx >= exp_root.childCount():
            return None
        cat = exp_root.child(exp_idx)
        # cat 下：0=Properties, 1=Extra Data, 2=Raw Binary
        if kind == 'props' and cat.childCount() > 0:
            return cat.child(0)
        if kind == 'extradata' and cat.childCount() > 1:
            return cat.child(1)
        return cat

    def _open_side(self, side: str):
        path, _ = QFileDialog.getOpenFileName(
            self, f"打开{'左侧' if side == 'a' else '右侧'}资产",
            self._path_a if side == 'a' else (self._path_b or ""), SUPPORTED,
        )
        if not path:
            return
        self._load_path(side, path)

    # ------------------------------------------------------------------
    # Tree
    # ------------------------------------------------------------------

    def _cached_diff(self, key: tuple, builder):
        if key not in self._diff_cache:
            self._diff_cache[key] = builder()
        return self._diff_cache[key]

    def _refresh_tree(self):
        with profile_block("ComparePage._refresh_tree", tag="perf"):
            self._refresh_tree_impl()

    def _refresh_tree_impl(self):
        self._tree.blockSignals(True)
        self._tree.clear()

        pa, pb = self._parser_a, self._parser_b
        both   = pa is not None and pb is not None

        _strong_brush = QBrush(COL_TREE_DIFF)       # real group node
        _weak_brush   = QBrush(COL_TREE_DIFF_WEAK)  # leaf / sub-node

        def _mark(item: QTreeWidgetItem, has: bool, strong: bool = False) -> None:
            """Paint the tree item's background when it contains diffs."""
            if both and has:
                item.setBackground(0, _strong_brush if strong else _weak_brush)

        def _root(label: str, mode: TableHandlerMode):
            it = QTreeWidgetItem(self._tree, [label])
            it.setData(0, _ROLE_MODE, mode)
            it.setData(0, _ROLE_EXPIDX, -1)
            return it

        gen_node     = _root("General Information", TableHandlerMode.GeneralInformation)
        name_node    = _root("Name Map",            TableHandlerMode.NameMap)
        imp_node     = _root("Imports",             TableHandlerMode.Imports)
        expinfo_node = _root("Export Information",  TableHandlerMode.ExportInformation)

        if both:
            _mark(gen_node, _any_diff(self._cached_diff(
                ('general',), lambda: _diff_general(pa, pb))), strong=True)
            _mark(name_node, _any_diff(self._cached_diff(
                ('namemap',), lambda: _diff_namemap(pa, pb))), strong=True)
            _mark(imp_node, _any_diff(self._cached_diff(
                ('imports',), lambda: _diff_imports(pa, pb))), strong=True)
            _mark(expinfo_node, _any_diff(self._cached_diff(
                ('export_info',), lambda: _diff_export_info(pa, pb))), strong=True)

        # Export Data — union of both parsers' exports
        n_exports = max(
            len(pa.export_map) if pa else 0,
            len(pb.export_map) if pb else 0,
        )

        if n_exports > 0:
            exp_root = QTreeWidgetItem(self._tree, ["Export Data"])
            exp_root.setData(0, _ROLE_MODE, None)
            exp_root.setData(0, _ROLE_EXPIDX, -1)
            exp_root_has_diff = False

            for i in range(n_exports):
                # Pick name from whichever side has the export
                name_a = str(pa.export_map[i].object_name) if (pa and i < len(pa.export_map)) else ""
                name_b = str(pb.export_map[i].object_name) if (pb and i < len(pb.export_map)) else ""
                name   = name_a or name_b or f"[Export {i}]"

                # Class label
                if pa and i < len(pa.export_map):
                    cl = pa.resolve_package_index(pa.export_map[i].class_index)
                    if " " in cl:
                        cl = cl.split(" ", 1)[1]
                    n_props = len(pa.export_map[i].properties)
                elif pb and i < len(pb.export_map):
                    cl = pb.resolve_package_index(pb.export_map[i].class_index)
                    if " " in cl:
                        cl = cl.split(" ", 1)[1]
                    n_props = len(pb.export_map[i].properties)
                else:
                    cl, n_props = "", 0

                cat = QTreeWidgetItem(exp_root, [f"Export #{i}: {name}"])
                cat.setData(0, _ROLE_MODE, None)
                cat.setData(0, _ROLE_EXPIDX, i)

                props_node = QTreeWidgetItem(cat, [f"{cl} ({n_props})"])
                props_node.setData(0, _ROLE_MODE, TableHandlerMode.ExportProperties)
                props_node.setData(0, _ROLE_EXPIDX, i)

                extra_a = len(pa.export_map[i].extras) if (pa and i < len(pa.export_map)) else 0
                extra_b = len(pb.export_map[i].extras) if (pb and i < len(pb.export_map)) else 0
                extra_lbl = max(extra_a, extra_b)
                extra_node = QTreeWidgetItem(cat, [f"Extra Data ({extra_lbl} bytes)"])
                extra_node.setData(0, _ROLE_MODE, TableHandlerMode.ExportData)
                extra_node.setData(0, _ROLE_EXPIDX, i)

                raw_node = QTreeWidgetItem(cat, ["Raw Binary"])
                raw_node.setData(0, _ROLE_MODE, TableHandlerMode.RawBinary)
                raw_node.setData(0, _ROLE_EXPIDX, i)

                if both:
                    props_diff = _any_diff(self._cached_diff(
                        ('props', i), lambda idx=i: _diff_props(pa, pb, idx)))
                    extra_diff = _extras_differ(pa, pb, i) and not _extras_fnames_cascade_only(pa, pb, i)
                    # Use fast byte-compare for raw binary to avoid large row lists
                    raw_diff   = _export_data_differs(pa, pb, i)
                    cat_diff   = props_diff or extra_diff or raw_diff
                    exp_root_has_diff = exp_root_has_diff or cat_diff
                    _mark(props_node, props_diff)            # leaf → weak
                    _mark(extra_node, extra_diff)            # leaf → weak
                    _mark(raw_node,   raw_diff)              # leaf → weak
                    _mark(cat,        cat_diff, strong=True) # Export #i → strong

            _mark(exp_root, exp_root_has_diff, strong=True)
            exp_root.setExpanded(False)

        # Global Raw Binary (entire file)
        raw_all_node = _root("Raw Binary (All)", TableHandlerMode.RawBinaryAll)
        if both:
            _mark(raw_all_node, _files_differ(pa, pb), strong=True)

        self._tree.blockSignals(False)

        # Auto-select first node
        first = self._tree.topLevelItem(0)
        if first:
            self._tree.setCurrentItem(first)
        else:
            self._refresh_tables()

    # ------------------------------------------------------------------
    # Table refresh
    # ------------------------------------------------------------------

    def _on_tree_selection(self):
        self._refresh_tables()

    def _on_tooltip_toggled(self, checked: bool) -> None:
        """Toggle tooltips on existing hex items without rebuilding the table."""
        items = self._tree.selectedItems()
        if not items:
            return
        mode    = items[0].data(0, _ROLE_MODE)
        exp_idx = items[0].data(0, _ROLE_EXPIDX)
        if mode not in (TableHandlerMode.RawBinary, TableHandlerMode.RawBinaryAll,
                        TableHandlerMode.ExportData):
            return
        pa, pb = self._parser_a, self._parser_b
        for side, table, parser in (('a', self._table_a, pa), ('b', self._table_b, pb)):
            if parser is None:
                continue
            if mode == TableHandlerMode.RawBinary and exp_idx is not None and exp_idx >= 0:
                exp = parser.export_map[exp_idx] if exp_idx < len(parser.export_map) else None
                if exp is None:
                    continue
                regions = getattr(exp, "regions", [])
                props   = getattr(exp, "properties", [])
                _toggle_hex_tooltips(table, checked, regions, props, base_offset=0)
            elif mode == TableHandlerMode.RawBinaryAll:
                meta = _build_whole_meta(parser)
                _toggle_hex_tooltips_fn(table, checked, meta["tip_fn"])
            elif mode == TableHandlerMode.ExportData:
                if exp_idx is None or exp_idx < 0:
                    continue
                exp = parser.export_map[exp_idx] if exp_idx < len(parser.export_map) else None
                if exp is None:
                    continue
                regions = getattr(exp, "regions", [])
                props   = getattr(exp, "properties", [])
                _toggle_hex_tooltips(table, checked, regions, props, base_offset=0)

    def _refresh_tables(self):
        items = self._tree.selectedItems()
        if not items:
            self._clear_tables()
            return

        item    = items[0]
        mode    = item.data(0, _ROLE_MODE)
        exp_idx = item.data(0, _ROLE_EXPIDX)
        label   = mode.name if mode else "None"
        with profile_block(f"ComparePage._refresh_tables/{label}", tag="perf"):
            self._refresh_tables_impl(mode, exp_idx)

    def _refresh_tables_impl(self, mode, exp_idx):
        diff_only     = self._diff_only_cb.isChecked()
        show_tooltips = False
        pa, pb        = self._parser_a, self._parser_b

        diff_count = 0

        if mode == TableHandlerMode.GeneralInformation:
            diff_rows = self._cached_diff(
                ('general',), lambda: _diff_general(pa, pb))
            headers = ["Key", "Value"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.NameMap:
            diff_rows = self._cached_diff(
                ('namemap',), lambda: _diff_namemap(pa, pb))
            headers = ["Index", "Name", "CaseHash", "NonCaseHash"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)
            # ── NameMap reference tooltips (skipped for large tables) ──
            # Building a tooltip for every row is O(n) and freezes the UI
            # for NameMaps with thousands of entries. Only do it when the
            # visible row count is small enough to stay responsive.
            visible = [dr for dr in diff_rows if not (diff_only and dr[2] == 'same')]
            if len(visible) <= 500:
                ref_a = self._cached_diff(('nm_refs_a',),
                                          lambda: _build_namemap_ref_index(pa))
                ref_b = self._cached_diff(('nm_refs_b',),
                                          lambda: _build_namemap_ref_index(pb))
                for row, (ra, rb, _status) in enumerate(visible):
                    if ra is not None:
                        name_idx = int(ra[0]) if ra[0].isdigit() else -1
                        tip = _namemap_tooltip(ra[1], ref_a.get(name_idx, []))
                        it = self._table_a.item(row, 1)
                        if it:
                            it.setToolTip(tip)
                    if rb is not None:
                        name_idx = int(rb[0]) if rb[0].isdigit() else -1
                        tip = _namemap_tooltip(rb[1], ref_b.get(name_idx, []))
                        it = self._table_b.item(row, 1)
                        if it:
                            it.setToolTip(tip)

        elif mode == TableHandlerMode.Imports:
            diff_rows = self._cached_diff(
                ('imports',), lambda: _diff_imports(pa, pb))
            headers = ["Index", "ObjectName", "ClassName", "ClassPackage", "OuterIndex"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.ExportInformation:
            diff_rows = self._cached_diff(
                ('export_info',), lambda: _diff_export_info(pa, pb))
            headers = ["Index", "ObjectName", "ClassName", "SuperIndex",
                       "SerialOffset", "SerialSize", "IsAsset"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.ExportProperties:
            if exp_idx is None or exp_idx < 0:
                self._clear_tables()
                return
            diff_rows = self._cached_diff(
                ('props', exp_idx), lambda: _diff_props(pa, pb, exp_idx))
            headers = ["Name", "Type", "Variant",
                       "Value", "Value2", "Value3", "Value4", "Value5",
                       "ArrayIndex", "SerialOffset", "IsZero", ""]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.ExportData:
            if exp_idx is None or exp_idx < 0:
                self._clear_tables()
                return
            cache_key = ('hex', exp_idx)
            if cache_key in self._diff_cache:
                self._fill_hex_results(mode, exp_idx, self._diff_cache[cache_key])
            else:
                self._start_hex_diff(mode, exp_idx)
            return

        elif mode == TableHandlerMode.RawBinary:
            if exp_idx is None or exp_idx < 0:
                self._clear_tables()
                return
            cache_key = ('rawbin', exp_idx)
            if cache_key in self._diff_cache:
                self._fill_hex_results(mode, exp_idx, self._diff_cache[cache_key])
            else:
                self._start_hex_diff(mode, exp_idx)
            return

        elif mode == TableHandlerMode.RawBinaryAll:
            cache_key = ('rawbinall',)
            if cache_key in self._diff_cache:
                self._fill_hex_results(mode, exp_idx, self._diff_cache[cache_key])
            else:
                self._start_hex_diff(mode, exp_idx)
            return

        else:
            self._clear_tables()
            return

        self._nav_pos = -1
        self._update_nav_buttons(diff_count)
        self._diff_lbl.setText(f"差异: {diff_count}")
        self._status.showMessage(
            f"行数: {self._table_a.rowCount()}  |  差异: {diff_count}"
        )
        self._btn_export_fields.setEnabled(self._table_a.rowCount() > 0)

    def _clear_tables(self):
        for t in (self._table_a, self._table_b):
            t.clearContents()
            t.setRowCount(0)
            t.setColumnCount(0)
        self._diff_indices = []
        self._nav_pos = -1
        self._update_nav_buttons(0)
        self._btn_export_fields.setEnabled(False)

    def _cancel_diff_worker(self) -> None:
        if self._diff_worker is not None:
            self._diff_worker.requestInterruption()
            self._diff_worker.diff_ready.disconnect()
            self._diff_worker = None
        self._diff_req += 1  # invalidate any in-flight result

    def _start_hex_diff(self, mode, exp_idx):
        """Cancel any running binary diff worker and start a new one."""
        self._cancel_diff_worker()
        req = self._diff_req
        pa, pb = self._parser_a, self._parser_b

        self._clear_tables()
        self._status.showMessage("正在计算二进制差异…")

        worker = BinaryDiffWorker(req, mode, exp_idx if exp_idx is not None else -1,
                                  pa, pb, self)
        worker.diff_ready.connect(self._on_hex_diff_ready)
        worker.finished.connect(lambda w=worker: w.deleteLater())
        self._diff_worker = worker
        worker.start()

    def _on_hex_diff_ready(self, req: int, mode, exp_idx: int,
                           diff_rows: list) -> None:
        """Slot — called on main thread when BinaryDiffWorker finishes."""
        if req != self._diff_req:
            return  # stale; user already switched to something else

        self._diff_worker = None

        # Verify the current selection still matches what we computed
        items = self._tree.selectedItems()
        if not items:
            return
        item = items[0]
        if item.data(0, _ROLE_MODE) != mode:
            return
        cur_idx = item.data(0, _ROLE_EXPIDX)
        if mode != TableHandlerMode.RawBinaryAll and cur_idx != exp_idx:
            return

        # Cache so switching back is instant
        if mode == TableHandlerMode.ExportData:
            self._diff_cache[('hex', exp_idx)] = diff_rows
        elif mode == TableHandlerMode.RawBinary:
            self._diff_cache[('rawbin', exp_idx)] = diff_rows
        elif mode == TableHandlerMode.RawBinaryAll:
            self._diff_cache[('rawbinall',)] = diff_rows

        self._fill_hex_results(mode, exp_idx, diff_rows)

    def _fill_hex_results(self, mode, exp_idx, diff_rows: list) -> None:
        """Fill tables from pre-computed diff_rows for the three hex modes."""
        diff_only = self._diff_only_cb.isChecked()
        pa, pb    = self._parser_a, self._parser_b

        # Row cap: prevent extreme freezes when filling very large tables
        _MAX_ROWS = 12_000
        if len(diff_rows) > _MAX_ROWS:
            cap_msg = (f"0x--------",
                       f"[显示上限 {_MAX_ROWS} 行 / 共 {len(diff_rows)} 行 — 仅显示前 {_MAX_ROWS} 行]",
                       "", "")
            diff_rows = diff_rows[:_MAX_ROWS] + [(cap_msg, (cap_msg[0], "", "", ""), 'diff')]

        if mode == TableHandlerMode.ExportData:
            headers = ["Offset", "Hex", "ASCII"]
            ma = {"regions": getattr(pa.export_map[exp_idx], "regions", []) if (pa and exp_idx < len(pa.export_map)) else [],
                  "props":   getattr(pa.export_map[exp_idx], "properties", []) if (pa and exp_idx < len(pa.export_map)) else []}
            mb = {"regions": getattr(pb.export_map[exp_idx], "regions", []) if (pb and exp_idx < len(pb.export_map)) else [],
                  "props":   getattr(pb.export_map[exp_idx], "properties", []) if (pb and exp_idx < len(pb.export_map)) else []}
        elif mode == TableHandlerMode.RawBinary:
            headers = ["Offset", "Hex", "ASCII", "Region"]
            ma = {"regions": getattr(pa.export_map[exp_idx], "regions", []) if (pa and exp_idx < len(pa.export_map)) else [],
                  "props":   getattr(pa.export_map[exp_idx], "properties", []) if (pa and exp_idx < len(pa.export_map)) else []}
            mb = {"regions": getattr(pb.export_map[exp_idx], "regions", []) if (pb and exp_idx < len(pb.export_map)) else [],
                  "props":   getattr(pb.export_map[exp_idx], "properties", []) if (pb and exp_idx < len(pb.export_map)) else []}
        else:  # RawBinaryAll
            headers = ["Offset", "Hex", "ASCII", "Region"]
            ma = _build_whole_meta(pa) if pa else None
            mb = _build_whole_meta(pb) if pb else None

        diff_count, self._diff_indices = _fill_pair(
            self._table_a, self._table_b,
            headers, headers, diff_rows, diff_only, mono=True,
            meta_a=ma, meta_b=mb, show_tooltips=False)

        self._nav_pos = -1
        self._update_nav_buttons(diff_count)
        self._diff_lbl.setText(f"差异: {diff_count}")
        self._status.showMessage(
            f"行数: {self._table_a.rowCount()}  |  差异: {diff_count}"
        )
        self._btn_export_fields.setEnabled(self._table_a.rowCount() > 0)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _update_nav_buttons(self, diff_count: int) -> None:
        has = diff_count > 0
        self._btn_first.setEnabled(has)
        self._btn_prev.setEnabled(has)
        self._btn_next.setEnabled(has)
        self._btn_last.setEnabled(has)
        if diff_count == 0:
            self._nav_lbl.setText("—")
        elif self._nav_pos >= 0:
            self._nav_lbl.setText(f"{self._nav_pos + 1} / {diff_count}")
        else:
            self._nav_lbl.setText(f"0 / {diff_count}")

    def _jump_to_row(self, row: int) -> None:
        self._syncing_scroll = True
        try:
            for tbl in (self._table_a, self._table_b):
                tbl.scrollTo(tbl.model().index(row, 0),
                             QTableWidget.ScrollHint.PositionAtCenter)
                tbl.selectRow(row)
        finally:
            self._syncing_scroll = False

    def _nav_first(self) -> None:
        if not self._diff_indices:
            return
        self._nav_pos = 0
        self._jump_to_row(self._diff_indices[0])
        self._update_nav_buttons(len(self._diff_indices))

    def _nav_last(self) -> None:
        if not self._diff_indices:
            return
        self._nav_pos = len(self._diff_indices) - 1
        self._jump_to_row(self._diff_indices[-1])
        self._update_nav_buttons(len(self._diff_indices))

    def _nav_next(self) -> None:
        if not self._diff_indices:
            return
        self._nav_pos = min(self._nav_pos + 1, len(self._diff_indices) - 1)
        self._jump_to_row(self._diff_indices[self._nav_pos])
        self._update_nav_buttons(len(self._diff_indices))

    def _nav_prev(self) -> None:
        if not self._diff_indices:
            return
        if self._nav_pos <= 0:
            self._nav_pos = 0
        else:
            self._nav_pos -= 1
        self._jump_to_row(self._diff_indices[self._nav_pos])
        self._update_nav_buttons(len(self._diff_indices))

    # ------------------------------------------------------------------
    # Scroll synchronization
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # 字段频率导出
    # ------------------------------------------------------------------

    def _on_export_field_freq(self) -> None:
        """导出选中行（或全部行）的字段名、Export 信息、左右文件路径到 CSV。"""
        import csv

        items = self._tree.selectedItems()
        mode    = items[0].data(0, _ROLE_MODE) if items else None
        exp_idx = items[0].data(0, _ROLE_EXPIDX) if items else -1

        # 确定 export 标签
        if exp_idx is not None and exp_idx >= 0:
            name_a = str(self._parser_a.export_map[exp_idx].object_name) if (
                self._parser_a and exp_idx < len(self._parser_a.export_map)) else ""
            name_b = str(self._parser_b.export_map[exp_idx].object_name) if (
                self._parser_b and exp_idx < len(self._parser_b.export_map)) else ""
            exp_label = f"Export #{exp_idx}: {name_a or name_b}"
        else:
            # 根节点模式 — 用节点文本
            exp_label = items[0].text(0) if items else ""

        # 收集行数据：优先用选中行，否则全部行
        table = self._table_a
        selected_rows = sorted({idx.row() for idx in table.selectedIndexes()})
        if not selected_rows:
            selected_rows = list(range(table.rowCount()))

        if not selected_rows:
            QMessageBox.information(self, "导出字段频率", "当前没有可导出的行。")
            return

        # 判断字段名在哪一列
        # ExportProperties: col 0 = Name
        # 其他模式: col 0 通常也是 Key/Index/Name — 都用 col 0
        # 同时附带 Value 列 (col 3 for ExportProperties, col 1 for others)
        is_props = (mode == TableHandlerMode.ExportProperties)
        name_col  = 0
        val_col_a = 3 if is_props else 1
        val_col_b = 3 if is_props else 1

        path_a = self._path_a or ""
        path_b = self._path_b or ""

        rows_out = []
        for r in selected_rows:
            field_item = table.item(r, name_col)
            field_name = field_item.text() if field_item else ""

            val_item_a = self._table_a.item(r, val_col_a)
            val_a = val_item_a.text() if val_item_a else ""

            val_item_b = self._table_b.item(r, val_col_b)
            val_b = val_item_b.text() if val_item_b else ""

            rows_out.append({
                "字段名":     field_name,
                "Export":    exp_label,
                "左侧路径":   path_a,
                "左侧值":     val_a,
                "右侧路径":   path_b,
                "右侧值":     val_b,
            })

        # 弹出保存对话框
        default_dir = os.path.dirname(path_a) if path_a else ""
        save_path, _ = QFileDialog.getSaveFileName(
            self, "导出字段频率", os.path.join(default_dir, "field_freq.csv"),
            "CSV 文件 (*.csv);;所有文件 (*)"
        )
        if not save_path:
            return

        try:
            with open(save_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(
                    f, fieldnames=["字段名", "Export", "左侧路径", "左侧值", "右侧路径", "右侧值"]
                )
                writer.writeheader()
                writer.writerows(rows_out)
            self._status.showMessage(f"已导出 {len(rows_out)} 行到: {os.path.basename(save_path)}")
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))

    def _sync_a_to_b(self, val: int) -> None:
        if not self._syncing_scroll:
            self._syncing_scroll = True
            self._table_b.verticalScrollBar().setValue(val)
            self._syncing_scroll = False

    def _sync_b_to_a(self, val: int) -> None:
        if not self._syncing_scroll:
            self._syncing_scroll = True
            self._table_a.verticalScrollBar().setValue(val)
            self._syncing_scroll = False

    def _sync_selection_a_to_b(self) -> None:
        if self._syncing_scroll:
            return
        rows = {idx.row() for idx in self._table_a.selectedIndexes()}
        if not rows:
            return
        self._syncing_scroll = True
        self._table_b.clearSelection()
        for row in rows:
            self._table_b.selectRow(row)
        self._syncing_scroll = False

    def _sync_selection_b_to_a(self) -> None:
        if self._syncing_scroll:
            return
        rows = {idx.row() for idx in self._table_b.selectedIndexes()}
        if not rows:
            return
        self._syncing_scroll = True
        self._table_a.clearSelection()
        for row in rows:
            self._table_a.selectRow(row)
        self._syncing_scroll = False

    # ------------------------------------------------------------------
    # Accessors (for future FindDialog integration)
    # ------------------------------------------------------------------

    def active_table(self) -> QTableWidget:
        return self._table_a

    def load_pair(self,
                  path_a: str,   parser_a: UAssetParser,
                  path_b: str,   parser_b: UAssetParser) -> None:
        """Pre-load both sides when parsers are already available."""
        self._pair_generation += 1
        self._pending_pair = None
        for side in ('a', 'b'):
            self._load_generation[side] += 1
            self._cancel_side_workers(side)
        self._commit_pair(path_a, parser_a, path_b, parser_b)

    def begin_close(self) -> bool:
        if not self._close_pending:
            self._close_pending = True
            self._pair_generation += 1
            self._pending_pair = None
            for side in ('a', 'b'):
                self._load_generation[side] += 1
            for worker in tuple(self._load_workers):
                worker.cancel()
            self._cancel_diff_worker()  # stop any in-flight binary diff

        if self._load_workers:
            self._closing_after_workers = True
            self.setEnabled(False)
            self._status.showMessage("正在等待后台加载结束…")
            return False
        return True


class CompareDialog(QDialog):
    """Compatibility wrapper for callers that still need a top-level dialog."""

    def __init__(self, parent=None, initial_parser=None, initial_path=None):
        super().__init__(parent)
        self.setWindowTitle("对比资产")
        self.resize(1400, 820)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.page = ComparePage(
            self, initial_parser=initial_parser, initial_path=initial_path
        )
        self.page.close_ready.connect(self.close)
        layout.addWidget(self.page)

    def load_paths(self, path_a: str, path_b: str) -> None:
        self.page.load_paths(path_a, path_b)

    def active_table(self) -> QTableWidget:
        return self.page.active_table()

    def closeEvent(self, event):
        if self.page.begin_close():
            event.accept()
        else:
            event.ignore()
