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

Diff colours use the application theme's semantic diff tokens at runtime.
"""

from __future__ import annotations

import os
from typing import Optional, List, Tuple

from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QSplitter, QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QPushButton, QLabel, QCheckBox, QLineEdit, QFileDialog,
    QStatusBar, QStyledItemDelegate,
)
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QBrush
from PyQt6.QtCore import Qt, QRect

from app.uasset.uasset_parser import UAssetParser
from app.uasset.table_handler import TableHandlerMode
from app.theme import theme

# ── roles ────────────────────────────────────────────────────────────
_ROLE_MODE      = Qt.ItemDataRole.UserRole
_ROLE_EXPIDX    = Qt.ItemDataRole.UserRole + 1
_ROLE_DIFF_MASK = Qt.ItemDataRole.UserRole + 2  # List[bool] per-byte diff mask
_ROLE_COL_TYPE  = Qt.ItemDataRole.UserRole + 3  # 'hex' | 'ascii'

# ── diff colours ─────────────────────────────────────────────────────
def diff_color(status: str) -> Optional[QColor]:
    token = {
        "diff": "diff_changed",
        "only_a": "diff_left_only",
        "only_b": "diff_right_only",
        "byte": "diff_byte",
        "tree": "diff_tree",
        "tree_weak": "diff_tree_weak",
    }.get(status)
    return theme.qcolor(token) if token else None

SUPPORTED = "虚幻资产 (*.uasset *.umap);;所有文件 (*)"
HEX_MONO  = "Consolas"
HEX_BPR   = 16   # bytes per hex row


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────

def _item(text: str) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return it


def _setup(table: QTableWidget, headers: list[str], mono: bool = False) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(True)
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


class ByteHexDelegate(QStyledItemDelegate):
    """Paints hex/ASCII table cells with per-byte diff highlights.

    Items that carry _ROLE_DIFF_MASK (a List[bool]) and _ROLE_COL_TYPE
    ('hex' or 'ascii') are painted byte-by-byte so that only the bytes
    that differ are highlighted in theme.qcolor("diff_changed_bg").  All other items fall
    back to the default QStyledItemDelegate rendering.
    """

    def paint(self, painter: QPainter, option, index):
        diff_mask = index.data(_ROLE_DIFF_MASK)
        col_type  = index.data(_ROLE_COL_TYPE)

        if diff_mask is None or col_type not in ('hex', 'ascii'):
            super().paint(painter, option, index)
            return

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""

        painter.save()

        painter.fillRect(option.rect, theme.qcolor("diff_same_bg"))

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
                    painter.fillRect(QRect(x, rect_y + 1, tok_w, rect_h - 2), theme.qcolor("diff_changed_bg"))
                    painter.setPen(theme.qcolor("diff_changed_text"))
                painter.drawText(x, baseline, part)
                if is_diff:
                    painter.setPen(text_color)
                x += tok_w + char_w

        else:  # 'ascii'
            for i, ch in enumerate(text):
                is_diff = i < len(diff_mask) and diff_mask[i]
                if is_diff:
                    painter.fillRect(QRect(x, rect_y + 1, char_w, rect_h - 2), theme.qcolor("diff_changed_bg"))
                    painter.setPen(theme.qcolor("diff_changed_text"))
                painter.drawText(x, baseline, ch)
                if is_diff:
                    painter.setPen(text_color)
                x += char_w

        painter.restore()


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
                                f"Export #{i + 1}: {name}"))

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
    return _align_by_index(_namemap_rows(pa), _namemap_rows(pb))


def _diff_imports(pa, pb) -> List[DiffRow]:
    return _align_by_index(_import_rows(pa), _import_rows(pb))


def _diff_export_info(pa, pb) -> List[DiffRow]:
    return _align_by_index(_export_info_rows(pa), _export_info_rows(pb))


def _diff_props(pa: Optional[UAssetParser], pb: Optional[UAssetParser],
                idx: int) -> List[DiffRow]:
    props_a = pa.export_map[idx].properties if (pa and idx < len(pa.export_map)) else []
    props_b = pb.export_map[idx].properties if (pb and idx < len(pb.export_map)) else []
    rows_a  = [_prop_row(p) for p in props_a]
    rows_b  = [_prop_row(p) for p in props_b]
    # key = (name, array_index)  which is columns 0 and 8
    return _align_by_key(rows_a, rows_b, key_fn=lambda r: (r[0], r[8]))


def _diff_hex(pa: Optional[UAssetParser], pb: Optional[UAssetParser],
              idx: int) -> List[DiffRow]:
    data_a = pa.export_map[idx].extras if (pa and idx < len(pa.export_map)) else b""
    data_b = pb.export_map[idx].extras if (pb and idx < len(pb.export_map)) else b""
    rows_a = _hex_rows(data_a)
    rows_b = _hex_rows(data_b)
    return _align_by_index(rows_a, rows_b)


def _diff_raw_binary(pa: Optional[UAssetParser], pb: Optional[UAssetParser],
                     idx: int) -> List[DiffRow]:
    """Diff full exp.data (with region labels) for a single export."""
    if pa and idx < len(pa.export_map):
        exp_a = pa.export_map[idx]
        rows_a = _hex_rows_with_region(exp_a.data or b"", getattr(exp_a, "regions", []))
    else:
        rows_a = []
    if pb and idx < len(pb.export_map):
        exp_b = pb.export_map[idx]
        rows_b = _hex_rows_with_region(exp_b.data or b"", getattr(exp_b, "regions", []))
    else:
        rows_b = []
    return _align_by_index(rows_a, rows_b)


def _diff_raw_binary_all(pa: Optional[UAssetParser],
                         pb: Optional[UAssetParser]) -> List[DiffRow]:
    """Diff entire file binary (with Export/Header region labels)."""
    rows_a = _hex_rows_whole(pa)
    rows_b = _hex_rows_whole(pb)
    return _align_by_index(rows_a, rows_b)


# ── Fast diff-presence checks (no row materialisation) ────────────────

def _any_diff(diff_rows: List[DiffRow]) -> bool:
    return any(r[2] != 'same' for r in diff_rows)


def _files_differ(pa: Optional[UAssetParser],
                  pb: Optional[UAssetParser]) -> bool:
    """True if the combined binary content of the two assets differs."""
    if pa is None or pb is None:
        return pa is not pb
    raw_a = pa._raw  + (pa._uexp  or b"")
    raw_b = pb._raw  + (pb._uexp  or b"")
    return raw_a != raw_b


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
    gen_rows = _diff_general(pa, pb)
    gen_diffs = [(ra[0] if ra else rb[0]) for ra, rb, s in gen_rows if s != 'same']
    if gen_diffs:
        result.append(("Header", len(gen_diffs),
                        ", ".join(gen_diffs[:5]) + (" …" if len(gen_diffs) > 5 else "")))

    # ── NameMap ──────────────────────────────────────────────────────
    nm_rows = _diff_namemap(pa, pb)
    nm_diff = sum(1 for _, _, s in nm_rows if s != 'same')
    if nm_diff:
        result.append(("NameMap", nm_diff, f"{nm_diff} entr{'y' if nm_diff==1 else 'ies'} differ"))

    # ── Imports ──────────────────────────────────────────────────────
    imp_rows = _diff_imports(pa, pb)
    imp_diff = sum(1 for _, _, s in imp_rows if s != 'same')
    if imp_diff:
        result.append(("Imports", imp_diff, f"{imp_diff} import{'s' if imp_diff!=1 else ''} differ"))

    # ── ExportInfo ───────────────────────────────────────────────────
    ei_rows = _diff_export_info(pa, pb)
    ei_diff = sum(1 for _, _, s in ei_rows if s != 'same')
    if ei_diff:
        result.append(("ExportInfo", ei_diff, f"{ei_diff} export header{'s' if ei_diff!=1 else ''} differ"))

    # ── Per-export properties + extra data ───────────────────────────
    n_exports = max(len(pa.export_map), len(pb.export_map))
    for i in range(n_exports):
        exp_name_a = str(pa.export_map[i].object_name) if i < len(pa.export_map) else ""
        exp_name_b = str(pb.export_map[i].object_name) if i < len(pb.export_map) else ""
        exp_name   = exp_name_a or exp_name_b or f"Export #{i+1}"
        label      = f"#{i+1} {exp_name}"

        # Properties
        prop_rows = _diff_props(pa, pb, i)
        prop_diff = [(ra[0] if ra else rb[0]) for ra, rb, s in prop_rows if s != 'same']
        if prop_diff:
            detail = ", ".join(str(n) for n in prop_diff[:6])
            if len(prop_diff) > 6:
                detail += f" … (+{len(prop_diff)-6})"
            result.append((f"Props {label}", len(prop_diff), detail))

        # Extra (untyped binary after properties)
        if _any_diff(_diff_hex(pa, pb, i)):
            extra_a = len(pa.export_map[i].extras) if i < len(pa.export_map) else 0
            extra_b = len(pb.export_map[i].extras) if i < len(pb.export_map) else 0
            detail  = f"{extra_a} B → {extra_b} B" if extra_a != extra_b else f"{extra_a} B (content changed)"
            result.append((f"ExtraData {label}", 1, detail))

    return result


# ─────────────────────────────────────────────────────────────────────
# Fill both tables from diff rows
# ─────────────────────────────────────────────────────────────────────

def _fill_pair(ta: QTableWidget, tb: QTableWidget,
               headers_a: List[str], headers_b: List[str],
               diff_rows: List[DiffRow],
               diff_only: bool,
               mono: bool = False) -> Tuple[int, List[int]]:
    """Populate both tables with aligned diff rows.

    Returns (diff_count, diff_row_indices) where diff_row_indices is the
    list of *visible* row numbers that contain a difference — used by
    the navigation buttons.
    """
    _setup(ta, headers_a, mono)
    _setup(tb, headers_b, mono)

    visible = [dr for dr in diff_rows if not (diff_only and dr[2] == 'same')]

    ta.setRowCount(len(visible))
    tb.setRowCount(len(visible))

    diff_count   = 0
    diff_indices: List[int] = []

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
                it_a = _item(va)
                it_b = _item(vb)

                if mono and byte_mask is not None and c in (1, 2):
                    col_type = 'hex' if c == 1 else 'ascii'
                    it_a.setData(_ROLE_DIFF_MASK, byte_mask)
                    it_a.setData(_ROLE_COL_TYPE,  col_type)
                    it_b.setData(_ROLE_DIFF_MASK, byte_mask)
                    it_b.setData(_ROLE_COL_TYPE,  col_type)
                elif cell_diff:
                    it_a.setBackground(diff_color("diff"))
                    it_b.setBackground(diff_color("diff"))

                ta.setItem(row, c, it_a)
                tb.setItem(row, c, it_b)

            # Colour non-hex/ascii cells (offset, region) with the row bg
            if mono and byte_mask is not None:
                for c in [0] + ([3] if n_cols > 3 else []):
                    for tbl, r in ((ta, ra), (tb, rb)):
                        it = tbl.item(row, c)
                        if it is None:
                            it = _item("")
                            tbl.setItem(row, c, it)
                        it.setBackground(diff_color("diff"))

        elif status == 'only_a':
            diff_count += 1
            diff_indices.append(row)
            if ra is not None:
                for c, v in enumerate(ra):
                    it = _item(v)
                    it.setBackground(diff_color("only_a"))
                    ta.setItem(row, c, it)
            for c in range(ta.columnCount()):
                it = _item("")
                it.setBackground(diff_color("only_b"))
                tb.setItem(row, c, it)

        elif status == 'only_b':
            diff_count += 1
            diff_indices.append(row)
            for c in range(tb.columnCount()):
                it = _item("")
                it.setBackground(diff_color("only_a"))
                ta.setItem(row, c, it)
            if rb is not None:
                for c, v in enumerate(rb):
                    it = _item(v)
                    it.setBackground(diff_color("only_b"))
                    tb.setItem(row, c, it)

        else:  # 'same'
            if ra is not None:
                for c, v in enumerate(ra):
                    ta.setItem(row, c, _item(v))
            if rb is not None:
                for c, v in enumerate(rb):
                    tb.setItem(row, c, _item(v))

    return diff_count, diff_indices


# ─────────────────────────────────────────────────────────────────────
# CompareDialog
# ─────────────────────────────────────────────────────────────────────

class CompareDialog(QDialog):
    def __init__(self, parent=None, initial_parser: Optional[UAssetParser] = None,
                 initial_path: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle("对比资产")
        self.resize(1400, 820)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowCloseButtonHint |
            Qt.WindowType.WindowMinMaxButtonsHint
        )

        self._parser_a: Optional[UAssetParser] = None
        self._parser_b: Optional[UAssetParser] = None
        self._path_a: Optional[str] = None
        self._path_b: Optional[str] = None

        # diff-navigation state
        self._diff_indices: List[int] = []   # visible row indices with diffs
        self._nav_pos: int = -1              # current position in _diff_indices
        self._syncing_scroll = False         # guard for scroll sync

        self._build_ui()
        theme.theme_changed.connect(self._retheme)

        if initial_parser is not None and initial_path is not None:
            self._parser_a = initial_parser
            self._path_a   = initial_path
            self._edit_a.setText(initial_path)
            self._refresh_tree()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # ── Top toolbar ──────────────────────────────────────────────
        top_grid = QGridLayout()
        top_grid.setColumnStretch(1, 1)
        top_grid.setSpacing(6)

        self._btn_open_a = QPushButton("打开左侧…")
        self._edit_a = QLineEdit()
        self._edit_a.setPlaceholderText("左侧资产路径…")

        self._btn_open_b = QPushButton("打开右侧…")
        self._edit_b = QLineEdit()
        self._edit_b.setPlaceholderText("右侧资产路径…")

        top_grid.addWidget(QLabel("左侧:"),    0, 0)
        top_grid.addWidget(self._edit_a,       0, 1)
        top_grid.addWidget(self._btn_open_a,   0, 2)
        top_grid.addWidget(QLabel("右侧:"),    1, 0)
        top_grid.addWidget(self._edit_b,       1, 1)
        top_grid.addWidget(self._btn_open_b,   1, 2)
        root.addLayout(top_grid)

        # ── Options + nav row ────────────────────────────────────────
        top = QHBoxLayout()

        self._diff_only_cb = QCheckBox("仅显示差异")
        self._diff_lbl = QLabel("差异: —")

        top.addWidget(self._diff_only_cb)
        top.addSpacing(12)
        top.addWidget(self._diff_lbl)
        top.addStretch()

        # ── Navigation buttons ────────────────────────────────────────
        self._btn_first = QPushButton("⏮")
        self._btn_prev  = QPushButton("◀ 上一个")
        self._nav_lbl   = QLabel("—")
        self._nav_lbl.setMinimumWidth(80)
        self._nav_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._btn_next  = QPushButton("下一个 ▶")
        self._btn_last  = QPushButton("⏭")
        for btn in (self._btn_first, self._btn_prev, self._btn_next, self._btn_last):
            btn.setFixedWidth(72)
            btn.setEnabled(False)

        top.addWidget(self._btn_first)
        top.addWidget(self._btn_prev)
        top.addWidget(self._nav_lbl)
        top.addWidget(self._btn_next)
        top.addWidget(self._btn_last)
        root.addLayout(top)

        # ── Main splitter ─────────────────────────────────────────────
        main_split = QSplitter(Qt.Orientation.Horizontal)

        # Left: tree
        self._tree = QTreeWidget()
        self._tree.setHeaderLabel("内容")
        self._tree.setMinimumWidth(200)
        self._tree.setMaximumWidth(340)
        main_split.addWidget(self._tree)

        # Right: two tables side-by-side
        right_split = QSplitter(Qt.Orientation.Horizontal)

        self._table_a = QTableWidget()
        self._table_a.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table_b = QTableWidget()
        self._table_b.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)

        # Install per-byte-diff delegate on both tables
        _delegate = ByteHexDelegate(self)
        self._table_a.setItemDelegate(_delegate)
        self._table_b.setItemDelegate(_delegate)

        right_split.addWidget(self._table_a)
        right_split.addWidget(self._table_b)
        right_split.setSizes([600, 600])
        main_split.addWidget(right_split)
        main_split.setSizes([240, 1160])

        root.addWidget(main_split, 1)

        # ── Status bar ────────────────────────────────────────────────
        self._status = QStatusBar()
        self._status.setSizeGripEnabled(False)
        root.addWidget(self._status)

        # ── Signals ──────────────────────────────────────────────────
        self._btn_open_a.clicked.connect(lambda: self._open_side('a'))
        self._btn_open_b.clicked.connect(lambda: self._open_side('b'))
        self._edit_a.returnPressed.connect(lambda: self._load_from_edit('a'))
        self._edit_b.returnPressed.connect(lambda: self._load_from_edit('b'))
        self._edit_a.editingFinished.connect(lambda: self._load_from_edit('a'))
        self._edit_b.editingFinished.connect(lambda: self._load_from_edit('b'))
        self._diff_only_cb.toggled.connect(self._refresh_tables)
        self._tree.itemSelectionChanged.connect(self._on_tree_selection)

        self._btn_first.clicked.connect(self._nav_first)
        self._btn_prev.clicked.connect(self._nav_prev)
        self._btn_next.clicked.connect(self._nav_next)
        self._btn_last.clicked.connect(self._nav_last)

        # Synchronized vertical scrolling
        self._table_a.verticalScrollBar().valueChanged.connect(self._sync_a_to_b)
        self._table_b.verticalScrollBar().valueChanged.connect(self._sync_b_to_a)

    def _retheme(self, _name: str = ""):
        selected = self._tree.currentItem()
        mode = selected.data(0, _ROLE_MODE) if selected else None
        exp_idx = selected.data(0, _ROLE_EXPIDX) if selected else None
        scroll_a = self._table_a.verticalScrollBar().value()
        scroll_b = self._table_b.verticalScrollBar().value()
        nav_pos = self._nav_pos
        if self._parser_a is not None or self._parser_b is not None:
            self._refresh_tree()
            if mode is not None:
                iterator = QTreeWidgetItemIterator(self._tree)
                while iterator.value():
                    item = iterator.value()
                    if item.data(0, _ROLE_MODE) == mode and item.data(0, _ROLE_EXPIDX) == exp_idx:
                        self._tree.setCurrentItem(item)
                        break
                    iterator += 1
            self._nav_pos = min(nav_pos, len(self._diff_indices) - 1)
            self._update_nav_buttons(len(self._diff_indices))
            self._table_a.verticalScrollBar().setValue(scroll_a)
            self._table_b.verticalScrollBar().setValue(scroll_b)
        else:
            self._tree.viewport().update()
            self._table_a.viewport().update()
            self._table_b.viewport().update()

    # ------------------------------------------------------------------
    # File loading
    # ------------------------------------------------------------------

    def _load_from_edit(self, side: str):
        """Load a file from the path currently typed in the edit box."""
        edit = self._edit_a if side == 'a' else self._edit_b
        path = edit.text().strip()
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
        try:
            parser = UAssetParser(path)
        except Exception as exc:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "打开失败", str(exc))
            return
        if side == 'a':
            self._parser_a = parser
            self._path_a   = path
            self._edit_a.setText(path)
        else:
            self._parser_b = parser
            self._path_b   = path
            self._edit_b.setText(path)
        self._refresh_tree()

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

    def _refresh_tree(self):
        self._tree.blockSignals(True)
        self._tree.clear()

        pa, pb = self._parser_a, self._parser_b
        both   = pa is not None and pb is not None

        _strong_brush = QBrush(diff_color("tree"))       # real group node
        _weak_brush   = QBrush(diff_color("tree_weak"))  # leaf / sub-node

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
            _mark(gen_node,     _any_diff(_diff_general(pa, pb)),     strong=True)
            _mark(name_node,    _any_diff(_diff_namemap(pa, pb)),     strong=True)
            _mark(imp_node,     _any_diff(_diff_imports(pa, pb)),     strong=True)
            _mark(expinfo_node, _any_diff(_diff_export_info(pa, pb)), strong=True)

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

                cat = QTreeWidgetItem(exp_root, [f"Export #{i + 1}: {name}"])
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
                    props_diff = _any_diff(_diff_props(pa, pb, i))
                    extra_diff = _any_diff(_diff_hex(pa, pb, i))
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

    def _refresh_tables(self):
        items = self._tree.selectedItems()
        if not items:
            self._clear_tables()
            return

        item    = items[0]
        mode    = item.data(0, _ROLE_MODE)
        exp_idx = item.data(0, _ROLE_EXPIDX)

        if mode is None:
            self._clear_tables()
            return

        diff_only = self._diff_only_cb.isChecked()
        pa, pb = self._parser_a, self._parser_b

        diff_count = 0

        if mode == TableHandlerMode.GeneralInformation:
            diff_rows = _diff_general(pa, pb)
            headers = ["Key", "Value"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.NameMap:
            diff_rows = _diff_namemap(pa, pb)
            headers = ["Index", "Name", "CaseHash", "NonCaseHash"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.Imports:
            diff_rows = _diff_imports(pa, pb)
            headers = ["Index", "ObjectName", "ClassName", "ClassPackage", "OuterIndex"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.ExportInformation:
            diff_rows = _diff_export_info(pa, pb)
            headers = ["Index", "ObjectName", "ClassName", "SuperIndex",
                       "SerialOffset", "SerialSize", "IsAsset"]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.ExportProperties:
            if exp_idx is None or exp_idx < 0:
                self._clear_tables()
                return
            diff_rows = _diff_props(pa, pb, exp_idx)
            headers = ["Name", "Type", "Variant",
                       "Value", "Value2", "Value3", "Value4", "Value5",
                       "ArrayIndex", "SerialOffset", "IsZero", ""]
            diff_count, self._diff_indices = _fill_pair(self._table_a, self._table_b,
                                    headers, headers, diff_rows, diff_only)

        elif mode == TableHandlerMode.ExportData:
            if exp_idx is None or exp_idx < 0:
                self._clear_tables()
                return
            diff_rows = _diff_hex(pa, pb, exp_idx)
            headers = ["Offset", "Hex", "ASCII"]
            diff_count, self._diff_indices = _fill_pair(
                self._table_a, self._table_b,
                headers, headers, diff_rows, diff_only, mono=True)

        elif mode == TableHandlerMode.RawBinary:
            if exp_idx is None or exp_idx < 0:
                self._clear_tables()
                return
            diff_rows = _diff_raw_binary(pa, pb, exp_idx)
            headers = ["Offset", "Hex", "ASCII", "Region"]
            diff_count, self._diff_indices = _fill_pair(
                self._table_a, self._table_b,
                headers, headers, diff_rows, diff_only, mono=True)

        elif mode == TableHandlerMode.RawBinaryAll:
            diff_rows = _diff_raw_binary_all(pa, pb)
            headers = ["Offset", "Hex", "ASCII", "Region"]
            diff_count, self._diff_indices = _fill_pair(
                self._table_a, self._table_b,
                headers, headers, diff_rows, diff_only, mono=True)

        else:
            self._clear_tables()
            return

        self._nav_pos = -1
        self._update_nav_buttons(diff_count)
        self._diff_lbl.setText(f"差异: {diff_count}")
        self._status.showMessage(
            f"行数: {self._table_a.rowCount()}  |  差异: {diff_count}"
        )

    def _clear_tables(self):
        for t in (self._table_a, self._table_b):
            t.clearContents()
            t.setRowCount(0)
            t.setColumnCount(0)
        self._diff_indices = []
        self._nav_pos = -1
        self._update_nav_buttons(0)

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
        for tbl in (self._table_a, self._table_b):
            tbl.scrollTo(tbl.model().index(row, 0),
                         QTableWidget.ScrollHint.PositionAtCenter)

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

    # ------------------------------------------------------------------
    # Accessors (for future FindDialog integration)
    # ------------------------------------------------------------------

    def active_table(self) -> QTableWidget:
        return self._table_a

    def load_pair(self,
                  path_a: str,   parser_a: UAssetParser,
                  path_b: str,   parser_b: UAssetParser) -> None:
        """Pre-load both sides at once (called from FolderCompareDialog)."""
        self._parser_a = parser_a
        self._path_a   = path_a
        self._edit_a.setText(path_a)
        self._parser_b = parser_b
        self._path_b   = path_b
        self._edit_b.setText(path_b)
        self._refresh_tree()
