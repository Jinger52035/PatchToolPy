"""Single report-driven diff service for the rebuilt UAsset boundary."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable

from app.uasset.domain import AssetDocument, ExportDocument, PropertyNode
from .raw_diff_service import RawByteDiff, compare_regions


class DiffKind(str, Enum):
    SAME = "same"
    CHANGED = "changed"
    ADDED = "added"
    REMOVED = "removed"
    OFFSET_NOISE = "offset_noise"
    BINARY = "binary"
    ERROR = "error"


@dataclass(frozen=True)
class DiffEntry:
    kind: DiffKind
    section: str
    field: str
    left: Any = None
    right: Any = None
    path: str = ""
    reason: str = ""


@dataclass(frozen=True)
class AssetDiffReport:
    left_path: str
    right_path: str
    entries: tuple[DiffEntry, ...] = ()
    raw_entries: tuple[RawByteDiff, ...] = ()

    @property
    def differences(self) -> tuple[DiffEntry, ...]:
        return tuple(entry for entry in self.entries if entry.kind != DiffKind.SAME)


def _value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool, type(None), bytes)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (tuple, list)):
        return tuple(_value(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted((str(key), _value(item)) for key, item in value.items()))
    if hasattr(value, "__dict__"):
        return tuple(sorted((key, _value(item)) for key, item in vars(value).items() if not key.startswith("_")))
    return str(value)


def _properties(export: ExportDocument) -> dict[tuple[str, int], PropertyNode]:
    return {(prop.name, prop.array_index): prop for prop in export.properties}


def _compare_mapping(section: str, left: dict[Any, Any], right: dict[Any, Any]) -> list[DiffEntry]:
    entries = []
    for key in sorted(set(left) | set(right), key=str):
        if key not in left:
            entries.append(DiffEntry(DiffKind.ADDED, section, str(key), right=right[key]))
        elif key not in right:
            entries.append(DiffEntry(DiffKind.REMOVED, section, str(key), left=left[key]))
        elif _value(left[key]) != _value(right[key]):
            entries.append(DiffEntry(DiffKind.CHANGED, section, str(key), left[key], right[key]))
        else:
            entries.append(DiffEntry(DiffKind.SAME, section, str(key), left[key], right[key]))
    return entries


def _export_key(export: ExportDocument) -> str:
    return export.object_name or f"Export[{export.index}]"


def compare_documents(left: AssetDocument, right: AssetDocument) -> AssetDiffReport:
    entries: list[DiffEntry] = []
    entries.extend(_compare_mapping("Summary", dict(left.summary), dict(right.summary)))
    entries.extend(_compare_mapping("NameMap", {str(i): item for i, item in enumerate(left.names)}, {str(i): item for i, item in enumerate(right.names)}))
    entries.extend(_compare_mapping("ImportMap", {str(i): item for i, item in enumerate(left.imports)}, {str(i): item for i, item in enumerate(right.imports)}))

    left_exports = {_export_key(export): export for export in left.exports}
    right_exports = {_export_key(export): export for export in right.exports}
    for key in sorted(set(left_exports) | set(right_exports)):
        if key not in left_exports:
            entries.append(DiffEntry(DiffKind.ADDED, "ExportMap", key, right=right_exports[key]))
            continue
        if key not in right_exports:
            entries.append(DiffEntry(DiffKind.REMOVED, "ExportMap", key, left=left_exports[key]))
            continue
        a, b = left_exports[key], right_exports[key]
        if (a.serial_size, a.outer_index) != (b.serial_size, b.outer_index):
            entries.append(DiffEntry(DiffKind.CHANGED, "ExportInfo", key, a, b, key))
        else:
            entries.append(DiffEntry(DiffKind.SAME, "ExportInfo", key, a, b, key))
        entries.extend(_compare_mapping(
            "Properties",
            _properties(a),
            _properties(b),
        ))
        if a.extras != b.extras:
            entries.append(DiffEntry(DiffKind.CHANGED, "ExtraData", key, a.extras, b.extras, key))

    raw_entries = compare_regions(left, right)
    entries.extend(
        DiffEntry(DiffKind.BINARY, "RawBinary", diff.section, diff.left_start, diff.right_start, diff.key)
        for diff in raw_entries
    )
    return AssetDiffReport(left.path, right.path, tuple(entries), raw_entries)


__all__ = ["AssetDiffReport", "DiffEntry", "DiffKind", "compare_documents"]
