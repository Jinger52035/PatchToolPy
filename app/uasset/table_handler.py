"""
gui/table_handler.py

Populates a single QTableWidget by mode, mirroring UAssetGUI's
TableHandler.cs / TableHandlerMode enum pattern.

Modes:
  GeneralInformation  — file header key/value pairs
  NameMap             — name table
  Imports             — import table
  ExportInformation   — export summary table
  ExportData          — hex dump of a single export
"""

from enum import Enum, auto
from typing import Optional, TYPE_CHECKING

from PyQt6.QtWidgets import (
    QApplication, QTableWidget, QTableWidgetItem, QHeaderView,
    QTableView, QAbstractItemView, QStyledItemDelegate, QStyle,
    QStyleOptionViewItem, QMenu,
)
from PyQt6.QtGui import QFont, QColor, QBrush, QPainter, QPen
from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex, QPoint

from app.theme import theme

if TYPE_CHECKING:
    from app.uasset.uasset_parser import UAssetParser


class TableHandlerMode(Enum):
    GeneralInformation     = auto()
    NameMap                = auto()
    Imports                = auto()
    ExportInformation      = auto()
    ExportData             = auto()   # hex view (ExtraData bytes, single export)
    ExportProperties       = auto()   # 12-col property grid
    CustomVersionContainer = auto()
    DataResources          = auto()
    SoftObjectPaths        = auto()
    DependsMap             = auto()
    SoftPackageReferences  = auto()
    RawBinary              = auto()   # full exp.data hex with region colouring (single export)
    RawBinaryAll           = auto()   # full file hex with per-export region colouring


HEX_BPR  = 16   # bytes per hex row


def _mono_font(point_size: int = 9) -> QFont:
    font = QFont()
    font.setFamilies([
        family.strip().strip("'\"")
        for family in theme.c("font_mono").split(",")
    ])
    font.setPointSize(point_size)
    return font

# Per-item roles for hex region delegate
# Only stored on col-1 (Hex) items to avoid quadrupling memory per row
_ROLE_REGION_IDX   = Qt.ItemDataRole.UserRole + 10  # int — region index for row's first byte
_ROLE_BYTE_REGIONS = Qt.ItemDataRole.UserRole + 11  # bytes — per-byte region index (col 1 only)

# ------------------------------------------------------------------
# Shared table interaction
# ------------------------------------------------------------------

def selection_content_option(option) -> QStyleOptionViewItem:
    content_option = QStyleOptionViewItem(option)
    content_option.state &= ~QStyle.StateFlag.State_Selected
    content_option.state &= ~QStyle.StateFlag.State_HasFocus
    return content_option


def paint_selection_outline(painter: QPainter, option) -> None:
    if not option.state & QStyle.StateFlag.State_Selected:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = option.palette.highlight().color()
    pen = QPen(color, 2)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(option.rect.adjusted(1, 1, -1, -1), 2, 2)
    painter.restore()


class OutlineSelectionDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, selection_content_option(option), index)
        paint_selection_outline(painter, option)


def install_table_copy_menu(view: QTableView) -> None:
    view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def show_menu(pos: QPoint) -> None:
        index = view.indexAt(pos)
        if not index.isValid():
            return
        menu = QMenu(view)
        copy_cell = menu.addAction("复制单元格")
        copy_selection = menu.addAction("复制选择区域")
        selected = menu.exec(view.viewport().mapToGlobal(pos))
        if selected == copy_cell:
            QApplication.clipboard().setText(str(index.data() or ""))
        elif selected == copy_selection:
            indexes = view.selectionModel().selectedIndexes()
            if not indexes:
                indexes = [index]
            rows: dict[int, dict[int, str]] = {}
            for selected_index in indexes:
                rows.setdefault(selected_index.row(), {})[selected_index.column()] = str(
                    selected_index.data() or ""
                )
            text = "\n".join(
                "\t".join(columns[column] for column in sorted(columns))
                for _row, columns in sorted(rows.items())
            )
            QApplication.clipboard().setText(text)

    view.customContextMenuRequested.connect(show_menu)


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _setup_table(table: QTableWidget, headers: list[str]) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(False)
    hh.setMinimumSectionSize(40)
    metrics = table.fontMetrics()
    for column, header in enumerate(headers):
        width = metrics.horizontalAdvance(header) + 28
        for row in range(min(table.rowCount(), 200)):
            item = table.item(row, column)
            if item is not None:
                width = max(width, metrics.horizontalAdvance(item.text()) + 28)
        hh.resizeSection(column, min(max(width, 72), 360))
    table.verticalHeader().setDefaultSectionSize(28)
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setTextElideMode(Qt.TextElideMode.ElideNone)
    table.setWordWrap(False)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.setFont(QFont())
    if not isinstance(table.itemDelegate(), OutlineSelectionDelegate):
        table.setItemDelegate(OutlineSelectionDelegate(table))
    if not table.property("copyMenuInstalled"):
        install_table_copy_menu(table)
        table.setProperty("copyMenuInstalled", True)


def _item(text: str, editable: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(str(text))
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item



def _ensure_hex_delegate(table: QTableWidget) -> None:
    table.setMouseTracking(False)
    table.viewport().setMouseTracking(False)


# ------------------------------------------------------------------
# Public dispatcher
# ------------------------------------------------------------------

def fill_table(
    table: QTableWidget,
    mode: TableHandlerMode,
    parser: Optional["UAssetParser"],
    export_idx: int = -1,
) -> None:
    """
    Repopulate *table* according to *mode*.
    pass export_idx >= 0 when mode == ExportData.
    """
    table.clearContents()
    table.setRowCount(0)

    if parser is None:
        table.setColumnCount(0)
        return

    if mode == TableHandlerMode.GeneralInformation:
        _fill_general(table, parser)
    elif mode == TableHandlerMode.NameMap:
        _fill_name_map(table, parser)
    elif mode == TableHandlerMode.Imports:
        _fill_imports(table, parser)
    elif mode == TableHandlerMode.ExportInformation:
        _fill_exports(table, parser)
    elif mode == TableHandlerMode.ExportProperties:
        if export_idx >= 0:
            _fill_export_properties(table, parser, export_idx)
        else:
            table.setColumnCount(0)
    elif mode == TableHandlerMode.ExportData:
        if export_idx >= 0:
            _fill_hex(table, parser.export_map[export_idx].extras)
        else:
            table.setColumnCount(0)
    elif mode == TableHandlerMode.CustomVersionContainer:
        _fill_custom_versions(table, parser)
    elif mode == TableHandlerMode.DataResources:
        _fill_data_resources(table, parser)
    elif mode == TableHandlerMode.SoftObjectPaths:
        _fill_soft_object_paths(table, parser)
    elif mode == TableHandlerMode.DependsMap:
        _fill_depends_map(table, parser)
    elif mode == TableHandlerMode.SoftPackageReferences:
        _fill_soft_package_references(table, parser)
    elif mode == TableHandlerMode.RawBinary:
        if export_idx >= 0:
            exp = parser.export_map[export_idx]
            _ensure_hex_delegate(table)
            _fill_raw_binary(table, exp)
        else:
            table.setColumnCount(0)
    elif mode == TableHandlerMode.RawBinaryAll:
        _ensure_hex_delegate(table)
        _fill_raw_binary_all(table, parser)

    if table.columnCount() and table.rowCount():
        _resize_populated_columns(table)


def _resize_populated_columns(table: QTableWidget) -> None:
    """Bound content sizing so long metadata remains readable without large scans."""
    header = table.horizontalHeader()
    metrics = table.fontMetrics()
    for column in range(table.columnCount()):
        header_item = table.horizontalHeaderItem(column)
        width = metrics.horizontalAdvance(header_item.text() if header_item else "") + 28
        for row in range(min(table.rowCount(), 200)):
            item = table.item(row, column)
            if item is not None:
                width = max(width, metrics.horizontalAdvance(item.text()) + 28)
        header.resizeSection(column, min(max(width, 72), 360))


# ------------------------------------------------------------------
# Per-mode fill functions
# ------------------------------------------------------------------

def _fill_general(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Name", "Value"])
    s = parser.summary
    rows: list[tuple[str, object]] = [
        ("Magic",                          "0x9E2A83C1"),
        ("LegacyFileVersion",              s.legacy_file_version),
        ("LegacyUE3Version",               s.legacy_ue3_version),
        ("FileVersionUE4",                 s.file_version_ue4),
        ("FileVersionUE5",                 s.file_version_ue5),
        ("FileVersionLicenseeUE4",         s.file_version_licensee_ue4),
        ("TotalHeaderSize",                s.total_header_size),
        ("FolderName",                     s.folder_name),
        ("PackageFlags",                   f"0x{s.package_flags:08X}"),
        ("NameCount",                      s.name_count),
        ("NameOffset",                     s.name_offset),
        ("ExportCount",                    s.export_count),
        ("ExportOffset",                   s.export_offset),
        ("ImportCount",                    s.import_count),
        ("ImportOffset",                   s.import_offset),
        ("DependsOffset",                  s.depends_offset),
        ("GUID",                           s.guid),
        ("BulkDataStartOffset",            s.bulk_data_start_offset),
        ("SavedByEngineVersion",           s.saved_by_engine_version),
        ("CompatibleWithEngineVersion",    s.compatible_with_engine_version),
        ("AssetRegistryDataOffset",        s.asset_registry_data_offset),
        ("ThumbnailTableOffset",           s.thumbnail_table_offset),
        ("Generations",                    len(s.generations)),
    ]
    table.setRowCount(len(rows))
    for row, (key, val) in enumerate(rows):
        table.setItem(row, 0, _item(key))
        table.setItem(row, 1, _item(val))


def _fill_name_map(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Index", "Name", "CaseHash", "NonCaseHash"])
    table.setRowCount(len(parser.name_map))
    table.setUpdatesEnabled(False)
    try:
        for i, entry in enumerate(parser.name_map):
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(entry.name))
            table.setItem(i, 2, _item(f"0x{entry.case_preserving_hash:04X}"))
            table.setItem(i, 3, _item(f"0x{entry.non_case_preserving_hash:04X}"))
    finally:
        table.setUpdatesEnabled(True)


def _fill_imports(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Index", "ObjectName", "ClassName", "ClassPackage", "OuterIndex"])
    table.setRowCount(len(parser.import_map))
    table.setUpdatesEnabled(False)
    try:
        for i, imp in enumerate(parser.import_map):
            outer_str = parser.resolve_package_index(imp.outer_index)
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(str(imp.object_name)))
            table.setItem(i, 2, _item(str(imp.class_name)))
            table.setItem(i, 3, _item(str(imp.class_package)))
            table.setItem(i, 4, _item(outer_str))
    finally:
        table.setUpdatesEnabled(True)


def _fill_exports(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, [
        "Index", "ObjectName", "ClassName", "SuperIndex",
        "SerialOffset", "SerialSize", "IsAsset",
    ])
    table.setRowCount(len(parser.export_map))
    table.setUpdatesEnabled(False)
    try:
        for i, exp in enumerate(parser.export_map):
            class_str = parser.resolve_package_index(exp.class_index)
            super_str = parser.resolve_package_index(exp.super_index)
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(str(exp.object_name)))
            table.setItem(i, 2, _item(class_str))
            table.setItem(i, 3, _item(super_str))
            table.setItem(i, 4, _item(exp.serial_offset))
            table.setItem(i, 5, _item(exp.serial_size))
            table.setItem(i, 6, _item("Yes" if exp.is_asset else "No"))
    finally:
        table.setUpdatesEnabled(True)


def _fill_export_properties(
    table: QTableWidget,
    parser: "UAssetParser",
    export_idx: int,
) -> None:
    """12-column property grid matching UAssetGUI's ExportData DataGridView.
    ArrayProperty/StructProperty children are shown as indented child rows.
    """
    _setup_table(table, [
        "Name", "Type", "Variant",
        "Value", "Value2", "Value3", "Value4", "Value5",
        "ArrayIndex", "SerialOffset", "IsZero", "",
    ])
    exp = parser.export_map[export_idx]
    props = exp.properties

    if not props and exp.parse_error:
        table.setRowCount(1)
        table.setItem(0, 0, _item(f"[Parse error: {exp.parse_error}]"))
        return

    # Flatten nested property tree depth-first
    flat: list = []

    def _flatten(entries):
        for p in entries:
            flat.append(p)
            if p.children:
                _flatten(p.children)

    _flatten(props)

    # For ObjectProperty, value is the raw index — show resolved name in Value2
    table.setRowCount(len(flat))
    table.setUpdatesEnabled(False)
    try:
        for row, p in enumerate(flat):
            # indent name by depth using spaces
            indent = "    " * p.depth
            name_str = indent + p.name

            v2 = p.value2
            pkg_index: Optional[int] = None
            if p.prop_type == "ObjectProperty" and p.value2 == "":
                try:
                    pkg_index = int(p.value)
                    v2 = parser.resolve_package_index(pkg_index)
                except (ValueError, IndexError):
                    v2 = ""

            table.setItem(row, 0,  _item(name_str))
            table.setItem(row, 1,  _item(p.prop_type))
            table.setItem(row, 2,  _item(p.variant))
            # Store raw package index in UserRole on the Value column for jump-to navigation
            val_item = _item(p.value)
            if pkg_index is not None:
                val_item.setData(Qt.ItemDataRole.UserRole, pkg_index)
            table.setItem(row, 3,  val_item)
            table.setItem(row, 4,  _item(v2))
            table.setItem(row, 5,  _item(p.value3))
            table.setItem(row, 6,  _item(p.value4))
            table.setItem(row, 7,  _item(p.value5))
            table.setItem(row, 8,  _item(p.array_index))
            table.setItem(row, 9,  _item(f"0x{p.serial_offset:X}"))
            table.setItem(row, 10, _item("Yes" if p.is_zero else "No"))
            table.setItem(row, 11, _item(""))
    finally:
        table.setUpdatesEnabled(True)


def _fill_custom_versions(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Index", "Key (GUID)", "Version"])
    table.setRowCount(len(parser.custom_versions))
    table.setUpdatesEnabled(False)
    try:
        for i, cv in enumerate(parser.custom_versions):
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(cv.key))
            table.setItem(i, 2, _item(cv.version))
    finally:
        table.setUpdatesEnabled(True)


def _fill_data_resources(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, [
        "Index", "Flags", "SerialOffset", "DuplicateSerialOffset",
        "SerialSize", "RawSize", "OuterIndex", "LegacyBulkDataFlags",
    ])
    table.setRowCount(len(parser.data_resources))
    table.setUpdatesEnabled(False)
    try:
        for i, dr in enumerate(parser.data_resources):
            outer_str = parser.resolve_package_index(dr.outer_index)
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(f"0x{dr.flags:08X}"))
            table.setItem(i, 2, _item(dr.serial_offset))
            table.setItem(i, 3, _item(dr.duplicate_serial_offset))
            table.setItem(i, 4, _item(dr.serial_size))
            table.setItem(i, 5, _item(dr.raw_size))
            table.setItem(i, 6, _item(outer_str))
            table.setItem(i, 7, _item(f"0x{dr.legacy_bulk_data_flags:08X}"))
    finally:
        table.setUpdatesEnabled(True)


def _fill_soft_object_paths(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Index", "PackageName", "AssetName", "SubPathString"])
    table.setRowCount(len(parser.soft_object_paths))
    table.setUpdatesEnabled(False)
    try:
        for i, sop in enumerate(parser.soft_object_paths):
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(sop.package_name))
            table.setItem(i, 2, _item(sop.asset_name))
            table.setItem(i, 3, _item(sop.sub_path_string))
    finally:
        table.setUpdatesEnabled(True)


def _fill_depends_map(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Export Index", "Export Name", "Depends Count", "Depends (Package Indices)"])
    table.setRowCount(len(parser.depends_map))
    table.setUpdatesEnabled(False)
    try:
        for i, deps in enumerate(parser.depends_map):
            name = str(parser.export_map[i].object_name) if i < len(parser.export_map) else ""
            resolved = ", ".join(parser.resolve_package_index(d) for d in deps)
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(name))
            table.setItem(i, 2, _item(len(deps)))
            table.setItem(i, 3, _item(resolved))
    finally:
        table.setUpdatesEnabled(True)


def _fill_soft_package_references(table: QTableWidget, parser: "UAssetParser") -> None:
    _setup_table(table, ["Index", "Package Reference"])
    table.setRowCount(len(parser.soft_package_references))
    table.setUpdatesEnabled(False)
    try:
        for i, ref in enumerate(parser.soft_package_references):
            table.setItem(i, 0, _item(i))
            table.setItem(i, 1, _item(ref))
    finally:
        table.setUpdatesEnabled(True)


def _fill_hex(table: QTableWidget, data: bytes, bytes_per_row: int = 16) -> None:
    _setup_table(table, ["Offset", "Hex", "ASCII"])
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(True)
    hh.resizeSection(0, 90)
    hh.resizeSection(1, 340)
    table.setFont(_mono_font())

    if not data:
        table.setRowCount(0)
        return

    num_rows = (len(data) + bytes_per_row - 1) // bytes_per_row
    table.setRowCount(num_rows)
    table.setUpdatesEnabled(False)
    try:
        for row in range(num_rows):
            chunk  = data[row * bytes_per_row: (row + 1) * bytes_per_row]
            offset = row * bytes_per_row
            hex_str   = chunk.hex(' ').upper()
            ascii_str = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
            table.setItem(row, 0, _item(f"0x{offset:08X}"))
            table.setItem(row, 1, _item(hex_str))
            table.setItem(row, 2, _item(ascii_str))
    finally:
        table.setUpdatesEnabled(True)


# ── Region colours for Raw Binary view ───────────────────────────────
def _region_color(kind: str) -> QColor:
    token = {
        "preheader": "text_3",
        "none": "text_3",
        "objectguid": "orange",
        "extras": "series_7",
    }.get(kind, "hex_default")
    return theme.qcolor(token)


def _property_colors() -> list[QColor]:
    return [theme.qcolor("series_1"), theme.qcolor("series_2")]


def _region_colors(regions: list) -> list[QColor]:
    property_colors = _property_colors()
    property_index = 0
    colors = []
    for region in regions:
        if region.kind == "property":
            colors.append(property_colors[property_index % len(property_colors)])
            property_index += 1
        else:
            colors.append(_region_color(region.kind))
    return colors


_HEX_HEADERS = ["Offset", "Hex", "ASCII", "Region"]


class _HexBinaryModel(QAbstractTableModel):
    """
    Virtual read-only model for hex binary views.

    Row data is computed on demand in data() — no QTableWidgetItems are created.
    This keeps memory usage constant regardless of file size, and makes initial
    display of multi-MB exports effectively instant.

    The model stores pre-built per-byte lookup arrays (ridx_arr, color_arr,
    label_arr) built by _build_hex_arrays() once at construction time, then
    answers each data() call in O(1).
    """

    def __init__(self, data: bytes, ridx_arr, color_arr, label_arr,
                 region_map: dict,
                 bytes_per_row: int = HEX_BPR, parent=None):
        super().__init__(parent)
        self._data        = data
        self._ridx_arr    = ridx_arr
        self._color_arr   = color_arr
        self._label_arr   = label_arr
        self.region_map   = region_map     # {ridx: (first_row, last_row)}
        self._bpr         = bytes_per_row
        self._num_rows    = (len(data) + bytes_per_row - 1) // bytes_per_row

    # ── QAbstractTableModel interface ─────────────────────────────────

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self._num_rows

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else 4

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return _HEX_HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        off = row * self._bpr
        if off >= len(self._data):
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            chunk = self._data[off: off + self._bpr]
            if col == 0:
                return f"0x{off:08X}"
            elif col == 1:
                return chunk.hex(' ').upper()
            elif col == 2:
                return "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
            else:
                return self._label_arr[off] if off < len(self._label_arr) else ""

        elif role == Qt.ItemDataRole.ForegroundRole:
            c = self._color_arr[off] if off < len(self._color_arr) else theme.qcolor("hex_default")
            return QBrush(c)

        elif role == _ROLE_REGION_IDX:
            return int(self._ridx_arr[off]) if off < len(self._ridx_arr) else -1

        elif role == _ROLE_BYTE_REGIONS:
            if col != 1:
                return None
            n = min(self._bpr, len(self._data) - off)
            return list(self._ridx_arr[off: off + n])

        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


def _setup_hex_view(view: QTableView) -> None:
    """Configure column widths, font, and selection on a QTableView for hex display."""
    view.setFont(_mono_font())
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.setAlternatingRowColors(True)
    view.setTextElideMode(Qt.TextElideMode.ElideNone)
    view.setWordWrap(False)
    view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.verticalHeader().setDefaultSectionSize(28)
    view.verticalHeader().hide()

    hh = view.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(False)
    hh.setMinimumSectionSize(40)
    metrics = view.fontMetrics()
    hh.resizeSection(0, metrics.horizontalAdvance("0x00000000") + 24)
    hh.resizeSection(1, metrics.horizontalAdvance("FF " * HEX_BPR) + 24)
    hh.resizeSection(2, metrics.horizontalAdvance("W" * HEX_BPR) + 24)
    hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)


def _ensure_hex_view_delegate(view: QTableView) -> None:
    view.setMouseTracking(False)
    view.viewport().setMouseTracking(False)
    if not isinstance(view.itemDelegate(), OutlineSelectionDelegate):
        view.setItemDelegate(OutlineSelectionDelegate(view))
    if not view.property("copyMenuInstalled"):
        install_table_copy_menu(view)
        view.setProperty("copyMenuInstalled", True)


def _build_hex_arrays(data: bytes, regions: list,
                      reg_colors: list, bytes_per_row: int = HEX_BPR):
    """
    Build per-byte lookup arrays from region metadata.
    Returns (ridx_arr, color_arr, label_arr, region_map).
    """
    import array as _array
    data_len = len(data)
    ridx_arr  = _array.array('h', [-1] * data_len)
    color_arr = [theme.qcolor("hex_default")] * data_len
    label_arr = [""] * data_len

    for ri, reg in enumerate(regions):
        s = reg.start
        e = min(reg.start + reg.length, data_len)
        if s >= e:
            continue
        c   = reg_colors[ri]
        lbl = reg.name
        ridx_arr[s:e]  = _array.array('h', [ri]  * (e - s))
        color_arr[s:e] = [c]   * (e - s)
        label_arr[s:e] = [lbl] * (e - s)

    # region_map: ridx → (first_row, last_row)
    num_rows = (data_len + bytes_per_row - 1) // bytes_per_row
    region_first: dict[int, int] = {}
    region_last:  dict[int, int] = {}
    for row in range(num_rows):
        ridx = int(ridx_arr[row * bytes_per_row])
        if ridx >= 0:
            if ridx not in region_first:
                region_first[ridx] = row
            region_last[ridx] = row
    region_map = {ridx: (region_first[ridx], region_last[ridx]) for ridx in region_first}

    return ridx_arr, color_arr, label_arr, region_map


def fill_raw_binary_virtual(
    view: QTableView,
    exp,
) -> _HexBinaryModel:
    """
    Populate *view* (a QTableView) with a virtual hex model for a single export.
    Returns the installed model.
    """
    data    = exp.data if exp.data else b""
    regions = getattr(exp, "regions", [])

    ridx_arr, color_arr, label_arr, region_map = _build_hex_arrays(
        data, regions, _region_colors(regions), HEX_BPR,
    )

    model = _HexBinaryModel(data, ridx_arr, color_arr, label_arr,
                            region_map, HEX_BPR)
    _setup_hex_view(view)
    _ensure_hex_view_delegate(view)
    view.setModel(model)

    return model


def fill_raw_binary_all_virtual(
    view: QTableView,
    parser,
) -> _HexBinaryModel:
    """
    Populate *view* with a virtual hex model for the full file binary.
    Returns the installed model.
    """
    import array as _array

    raw       = parser._raw
    uexp      = parser._uexp
    full_data = raw + uexp if uexp else raw
    if not full_data:
        view.setModel(None)
        return None

    data_len    = len(full_data)
    header_size = (parser.summary.total_header_size
                   if parser.summary.total_header_size > 0 else len(raw))

    export_colors = _export_colors()
    export_ranges = []
    for i, exp in enumerate(parser.export_map):
        if exp.serial_size <= 0:
            continue
        ridx = len(export_ranges)
        export_ranges.append((
            exp.serial_offset,
            exp.serial_offset + exp.serial_size,
            f"Export #{i}: {str(exp.object_name) or f'Export {i}'}",
            export_colors[i % len(export_colors)],
            exp,
            ridx,
        ))

    ridx_arr  = _array.array('h', [-1] * data_len)
    color_arr = [theme.qcolor("text_3")] * data_len
    label_arr = [""] * data_len

    for abs_start, abs_end, label, color, exp_obj, ridx in export_ranges:
        s = abs_start
        e = min(abs_end, data_len)
        if s >= e:
            continue
        ridx_arr[s:e]  = _array.array('h', [ridx]  * (e - s))
        color_arr[s:e] = [color] * (e - s)
        label_arr[s:e] = [label] * (e - s)

    for bi in range(header_size):
        if bi < data_len and ridx_arr[bi] == -1:
            label_arr[bi] = "Header"

    # region_map
    bytes_per_row = HEX_BPR
    num_rows = (data_len + bytes_per_row - 1) // bytes_per_row
    region_first: dict[int, int] = {}
    region_last:  dict[int, int] = {}
    for row in range(num_rows):
        off  = row * bytes_per_row
        ridx = int(ridx_arr[off])
        if ridx >= 0:
            if ridx not in region_first:
                region_first[ridx] = row
            region_last[ridx] = row
    region_map = {ridx: (region_first[ridx], region_last[ridx]) for ridx in region_first}

    model = _HexBinaryModel(full_data, ridx_arr, color_arr, label_arr,
                            region_map, bytes_per_row)
    _setup_hex_view(view)
    _ensure_hex_view_delegate(view)
    view.setModel(model)

    return model


def _fill_raw_binary(table: QTableWidget, exp, bytes_per_row: int = HEX_BPR) -> None:
    """
    Hex view of the full exp.data with one coloured row per 16-byte chunk.
    Colour is determined by which ParsedRegion the row's first byte falls in.
    Columns: Offset | Hex | ASCII | Region
    """
    data    = exp.data if exp.data else b""
    regions = getattr(exp, "regions", [])

    _setup_table(table, ["Offset", "Hex", "ASCII", "Region"])
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(True)
    hh.resizeSection(0, 90)
    hh.resizeSection(1, 340)
    hh.resizeSection(2, 140)
    table.setFont(_mono_font())

    if not data:
        table.setRowCount(0)
        return

    # ── Pre-build per-byte lookup arrays — O(data_len), one pass ─────────
    reg_colors = _region_colors(regions)

    import array as _array
    data_len  = len(data)
    ridx_arr  = _array.array('h', [-1] * data_len)
    color_arr = [theme.qcolor("hex_default")] * data_len
    label_arr = [""] * data_len

    for ri, reg in enumerate(regions):
        s = reg.start
        e = min(reg.start + reg.length, data_len)
        if s >= e:
            continue
        c   = reg_colors[ri]
        lbl = reg.name
        ridx_arr[s:e] = _array.array('h', [ri] * (e - s))
        color_arr[s:e] = [c]   * (e - s)
        label_arr[s:e] = [lbl] * (e - s)

    # ── Fill table ────────────────────────────────────────────────────────
    num_rows = (data_len + bytes_per_row - 1) // bytes_per_row
    table.setRowCount(num_rows)

    region_first: dict[int, int] = {}
    region_last:  dict[int, int] = {}
    _flags_ro = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    table.setUpdatesEnabled(False)
    try:
        for row in range(num_rows):
            off   = row * bytes_per_row
            chunk = data[off: off + bytes_per_row]
            n     = len(chunk)

            hex_s = chunk.hex(' ').upper()
            asc_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)

            row_ridx  = int(ridx_arr[off])
            row_color = color_arr[off]
            row_label = label_arr[off]
            byte_regions = list(ridx_arr[off: off + n])

            if row_ridx >= 0:
                if row_ridx not in region_first:
                    region_first[row_ridx] = row
                region_last[row_ridx] = row

            it0 = QTableWidgetItem(f"0x{off:08X}")
            it0.setFlags(_flags_ro)
            it0.setForeground(row_color)
            it0.setData(_ROLE_REGION_IDX, row_ridx)
            table.setItem(row, 0, it0)

            it1 = QTableWidgetItem(hex_s)
            it1.setFlags(_flags_ro)
            it1.setForeground(row_color)
            it1.setData(_ROLE_BYTE_REGIONS, byte_regions)
            table.setItem(row, 1, it1)

            it2 = QTableWidgetItem(asc_s)
            it2.setFlags(_flags_ro)
            it2.setForeground(row_color)
            table.setItem(row, 2, it2)

            it3 = QTableWidgetItem(row_label)
            it3.setFlags(_flags_ro)
            it3.setForeground(row_color)
            table.setItem(row, 3, it3)
    finally:
        table.setUpdatesEnabled(True)


# ── Palette for per-export colouring in the global raw binary view ────
def _export_colors() -> list[QColor]:
    return [theme.qcolor(f"series_{i}") for i in range(1, 9)]


def _fill_raw_binary_all(table: QTableWidget, parser: "UAssetParser",
                         bytes_per_row: int = 16) -> None:
    """
    Show the entire file binary (header + all export serial data) in a hex
    table.  Each row is coloured by the export it belongs to; the header
    region is grey.

    Columns: Offset | Hex | ASCII | Region
    """
    _setup_table(table, ["Offset", "Hex", "ASCII", "Region"])
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hh.setStretchLastSection(True)
    hh.resizeSection(0, 90)
    hh.resizeSection(1, 340)
    hh.resizeSection(2, 140)
    table.setFont(_mono_font())

    raw  = parser._raw
    uexp = parser._uexp
    full_data = raw + uexp if uexp else raw
    if not full_data:
        table.setRowCount(0)
        return

    data_len    = len(full_data)
    header_size = (parser.summary.total_header_size
                   if parser.summary.total_header_size > 0 else len(raw))

    # ── Build export range list (ridx = position in this list) ───────────
    export_colors = _export_colors()
    export_ranges = []   # (abs_start, abs_end, label, color, exp_obj, ridx)
    for i, exp in enumerate(parser.export_map):
        if exp.serial_size <= 0:
            continue
        ridx = len(export_ranges)
        export_ranges.append((
            exp.serial_offset,
            exp.serial_offset + exp.serial_size,
            f"Export #{i}: {str(exp.object_name) or f'Export {i}'}",
            export_colors[i % len(export_colors)],
            exp,
            ridx,
        ))

    # ── Pre-build per-byte lookup arrays O(data_len) ─────────────────────
    import array as _array
    ridx_arr  = _array.array('h', [-1] * data_len)
    color_arr = [theme.qcolor("text_3")] * data_len
    label_arr = [""] * data_len

    for abs_start, abs_end, label, color, exp_obj, ridx in export_ranges:
        s = abs_start
        e = min(abs_end, data_len)
        if s >= e:
            continue
        ridx_arr[s:e]  = _array.array('h', [ridx]  * (e - s))
        color_arr[s:e] = [color] * (e - s)
        label_arr[s:e] = [label] * (e - s)

    for bi in range(header_size):
        if ridx_arr[bi] == -1:
            label_arr[bi] = "Header"

    # ── Fill table ────────────────────────────────────────────────────────
    num_rows = (data_len + bytes_per_row - 1) // bytes_per_row
    table.setRowCount(num_rows)

    region_first: dict[int, int] = {}
    region_last:  dict[int, int] = {}
    _flags_ro = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    table.setUpdatesEnabled(False)
    try:
        for row in range(num_rows):
            off   = row * bytes_per_row
            chunk = full_data[off: off + bytes_per_row]
            n     = len(chunk)

            hex_s = chunk.hex(' ').upper()
            asc_s = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)

            row_ridx     = int(ridx_arr[off])
            row_color    = color_arr[off]
            row_label    = label_arr[off]
            byte_regions = list(ridx_arr[off: off + n])

            if row_ridx >= 0:
                if row_ridx not in region_first:
                    region_first[row_ridx] = row
                region_last[row_ridx] = row

            it0 = QTableWidgetItem(f"0x{off:08X}")
            it0.setFlags(_flags_ro)
            it0.setForeground(row_color)
            it0.setData(_ROLE_REGION_IDX, row_ridx)
            table.setItem(row, 0, it0)

            it1 = QTableWidgetItem(hex_s)
            it1.setFlags(_flags_ro)
            it1.setForeground(row_color)
            it1.setData(_ROLE_BYTE_REGIONS, byte_regions)
            table.setItem(row, 1, it1)

            it2 = QTableWidgetItem(asc_s)
            it2.setFlags(_flags_ro)
            it2.setForeground(row_color)
            table.setItem(row, 2, it2)

            it3 = QTableWidgetItem(row_label)
            it3.setFlags(_flags_ro)
            it3.setForeground(row_color)
            table.setItem(row, 3, it3)
    finally:
        table.setUpdatesEnabled(True)
