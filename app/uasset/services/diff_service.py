"""Pure structured comparison service for parsed Unreal assets."""

from __future__ import annotations

import os
import re
from collections import defaultdict, deque
from dataclasses import fields, is_dataclass
from difflib import SequenceMatcher
from typing import Any, Callable, Optional

from app.uasset.models.diff_report import (
    AlignedRow, AssetDiffReport, DiffConfidence, DiffEntry, DiffKind,
    DiffLocation, ParseIssue, SectionDiff,
)
from app.uasset.uasset_parser import UAssetParser

_INDEX_RE = re.compile(r"(?:(?<=\[)|(?<=<idx:)|(?<=Import\[)|(?<=Export\[))\d+(?=\])|(?<=<idx:)\d+(?=>)")
_GENERATED_SUFFIX_RE = re.compile(r"_\d+\b")
_REFERENCE_FIELDS = {
    "class_index", "super_index", "template_index", "outer_index",
    "class_package", "class_name", "object_name",
}
_OFFSET_FIELDS = {
    "total_header_size", "name_offset", "export_offset", "import_offset",
    "depends_offset", "soft_object_paths_offset", "gatherable_text_data_offset",
    "soft_package_references_offset", "searchable_names_offset",
    "thumbnail_table_offset", "asset_registry_data_offset",
    "bulk_data_start_offset", "world_tile_info_data_offset",
    "preload_dependency_offset", "payload_toc_offset", "data_resource_offset",
    "serial_offset", "duplicate_serial_offset", "first_export_dependency",
}
_PROPERTY_FIELDS = (
    "name", "prop_type", "variant", "value", "value2", "value3", "value4",
    "value5", "array_index", "serial_offset", "is_zero",
)
_EXPORT_FIELDS = (
    "class_index", "super_index", "template_index", "outer_index", "object_name",
    "object_flags", "serial_size", "serial_offset", "forced_export",
    "not_for_client", "not_for_server", "not_always_loaded_for_editor_game",
    "is_asset", "package_flags", "first_export_dependency",
    "create_before_create_deps", "create_before_serial_deps",
    "serial_before_create_deps", "serial_before_serial_deps",
)
_IMPORT_FIELDS = ("class_package", "class_name", "outer_index", "object_name")
_SEQUENCE_MATCHER_LIMIT = 5000
_LOW_UNIQUENESS_RATIO = 0.05


def _value(value: Any) -> Any:
    if isinstance(value, bytes):
        return value
    if is_dataclass(value):
        return tuple((f.name, _value(getattr(value, f.name))) for f in fields(value))
    if isinstance(value, (list, tuple)):
        return tuple(_value(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted((key, _value(item)) for key, item in value.items()))
    return value


def _normalized_index(value: Any, field: str = "") -> Any:
    if isinstance(value, tuple) and field in _REFERENCE_FIELDS:
        values = dict(value)
        if "name" in values:
            value = values["name"]
    if hasattr(value, "name"):
        value = str(value)
    if not isinstance(value, str):
        return value
    normalized = _INDEX_RE.sub("#", value)
    if field in _REFERENCE_FIELDS:
        normalized = _GENERATED_SUFFIX_RE.sub("_#", normalized)
    return normalized


def _classify(field: str, left: Any, right: Any) -> tuple[DiffKind, DiffConfidence, str]:
    if left == right:
        return DiffKind.SAME, DiffConfidence.EXACT, ""
    if field in _OFFSET_FIELDS:
        return DiffKind.OFFSET_NOISE, DiffConfidence.EXACT, "offset_only"
    normalized_left = _normalized_index(left, field)
    normalized_right = _normalized_index(right, field)
    if normalized_left == normalized_right and (isinstance(left, str) or field in _REFERENCE_FIELDS):
        return DiffKind.HEURISTIC_CASCADE, DiffConfidence.HEURISTIC, "normalized_index_cascade"
    return DiffKind.CHANGED, DiffConfidence.EXACT, "value_changed"


def _entry(section: str, field: str, left: Any, right: Any, *,
           export_index: Optional[int] = None,
           right_export_index: Optional[int] = None,
           row_index: Optional[int] = None,
           property_path: tuple[str, ...] = (), byte_count: int = 0,
           kind: Optional[DiffKind] = None, reason: str = "") -> Optional[DiffEntry]:
    classified, confidence, classified_reason = _classify(field, left, right)
    kind = kind or classified
    if kind == DiffKind.SAME:
        return None
    return DiffEntry(
        kind=kind,
        confidence=(
            DiffConfidence.STRUCTURAL if kind in (DiffKind.ADDED, DiffKind.REMOVED)
            else DiffConfidence.HEURISTIC if kind == DiffKind.HEURISTIC_CASCADE
            else confidence
        ),
        location=DiffLocation(
            section, field, export_index, row_index, property_path,
            right_export_index=right_export_index,
        ),
        left=left, right=right, reason=reason or classified_reason,
        byte_count=byte_count,
    )


def _linear_align(left: list[Any], right: list[Any], left_keys: list[Any],
                  right_keys: list[Any]) -> list[AlignedRow]:
    positions: dict[Any, deque[int]] = defaultdict(deque)
    for index, item_key in enumerate(right_keys):
        positions[item_key].append(index)
    rows: list[AlignedRow] = []
    right_index = 0
    for left_index, item_key in enumerate(left_keys):
        queue = positions[item_key]
        while queue and queue[0] < right_index:
            queue.popleft()
        if not queue:
            rows.append(AlignedRow(left_index, None, left[left_index], None,
                                   DiffKind.REMOVED, item_key))
            continue
        match = queue.popleft()
        while right_index < match:
            rows.append(AlignedRow(None, right_index, None, right[right_index],
                                   DiffKind.ADDED, right_keys[right_index]))
            right_index += 1
        kind = DiffKind.SAME if _value(left[left_index]) == _value(right[match]) else DiffKind.CHANGED
        rows.append(AlignedRow(left_index, match, left[left_index], right[match], kind, item_key))
        right_index = match + 1
    while right_index < len(right):
        rows.append(AlignedRow(None, right_index, None, right[right_index],
                               DiffKind.ADDED, right_keys[right_index]))
        right_index += 1
    return rows


def _align_sequence(left: list[Any], right: list[Any], key: Callable[[Any], Any]) -> list[AlignedRow]:
    left_keys = [key(item) for item in left]
    right_keys = [key(item) for item in right]
    maximum = max(len(left_keys), len(right_keys), 1)
    uniqueness = len(set(left_keys) | set(right_keys)) / maximum
    if maximum > _SEQUENCE_MATCHER_LIMIT or uniqueness < _LOW_UNIQUENESS_RATIO:
        return _linear_align(left, right, left_keys, right_keys)
    matcher = SequenceMatcher(None, left_keys, right_keys, autojunk=False)
    rows: list[AlignedRow] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for li, ri in zip(range(i1, i2), range(j1, j2)):
                kind = DiffKind.SAME if _value(left[li]) == _value(right[ri]) else DiffKind.CHANGED
                rows.append(AlignedRow(li, ri, left[li], right[ri], kind, left_keys[li]))
        elif tag == "replace":
            common = min(i2 - i1, j2 - j1)
            for offset in range(common):
                li, ri = i1 + offset, j1 + offset
                rows.append(AlignedRow(li, ri, left[li], right[ri], DiffKind.CHANGED, left_keys[li]))
            for li in range(i1 + common, i2):
                rows.append(AlignedRow(li, None, left[li], None, DiffKind.REMOVED, left_keys[li]))
            for ri in range(j1 + common, j2):
                rows.append(AlignedRow(None, ri, None, right[ri], DiffKind.ADDED, right_keys[ri]))
        elif tag == "delete":
            rows.extend(AlignedRow(li, None, left[li], None, DiffKind.REMOVED, left_keys[li]) for li in range(i1, i2))
        else:
            rows.extend(AlignedRow(None, ri, None, right[ri], DiffKind.ADDED, right_keys[ri]) for ri in range(j1, j2))
    return rows


class AssetDiffService:
    def __init__(self, parser_factory: Callable[[str], UAssetParser] = UAssetParser):
        self.parser_factory = parser_factory

    def compare_paths(self, left_path: str, right_path: str) -> AssetDiffReport:
        issues: list[ParseIssue] = []
        parsers = []
        for side, path in (("left", left_path), ("right", right_path)):
            try:
                parsers.append(self.parser_factory(path))
            except Exception as exc:
                parsers.append(None)
                issues.append(ParseIssue(str(exc), path, "parse", side, exception_type=type(exc).__name__))
        if None in parsers:
            return AssetDiffReport(left_path, right_path, issues=issues,
                                   file_id=os.path.basename(left_path or right_path).lower())
        report = self.compare_parsers(parsers[0], parsers[1], left_path, right_path)
        report.issues.extend(issues)
        return report

    def compare_parsers(self, left: UAssetParser, right: UAssetParser,
                        left_path: str = "", right_path: str = "") -> AssetDiffReport:
        report = AssetDiffReport(left_path or left.path or "", right_path or right.path or "")
        report.file_id = os.path.basename(report.left_path or report.right_path).lower()
        report.sections.append(self._compare_general(left, right))
        name_section = self._compare_names(left, right)
        report.sections.append(name_section)
        report.sections.append(self._compare_objects(
            "Imports", left.import_map, right.import_map, _IMPORT_FIELDS,
        ))
        export_rows = _align_sequence(
            left.export_map, right.export_map, self._export_key,
        )
        report.sections.append(self._compare_objects(
            "ExportInfo", left.export_map, right.export_map, _EXPORT_FIELDS,
            rows=export_rows,
        ))
        name_index_map = {
            row.left_index: row.right_index for row in name_section.rows
            if row.left_index is not None and row.right_index is not None
            and row.left.name == row.right.name
        }
        for export_row in export_rows:
            logical_index = (
                export_row.left_index if export_row.left_index is not None
                else len(left.export_map) + export_row.right_index
            )
            report.sections.extend(self._compare_export(
                logical_index, export_row, name_index_map,
            ))
        for side, parser in (("left", left), ("right", right)):
            for index, export in enumerate(parser.export_map):
                if export.parse_error:
                    report.issues.append(ParseIssue(
                        export.parse_error, parser.path or "", "properties", side,
                        location=DiffLocation("Properties", export_index=index),
                    ))
        report.metadata["export_alignment"] = [
            (row.left_index, row.right_index) for row in export_rows
        ]
        report.metadata["name_map_reverse_references"] = {
            "left": self.name_map_reverse_references(left),
            "right": self.name_map_reverse_references(right),
        }
        return report

    def _compare_general(self, left: UAssetParser, right: UAssetParser) -> SectionDiff:
        section = SectionDiff("General")
        for descriptor in fields(left.summary):
            lv, rv = getattr(left.summary, descriptor.name), getattr(right.summary, descriptor.name)
            entry = _entry("General", descriptor.name, _value(lv), _value(rv))
            if entry:
                section.entries.append(entry)
        return section

    def _compare_names(self, left: UAssetParser, right: UAssetParser) -> SectionDiff:
        section = SectionDiff("NameMap")
        section.rows = _align_sequence(left.name_map, right.name_map, lambda item: item.name)
        for row_index, row in enumerate(section.rows):
            if row.kind in (DiffKind.ADDED, DiffKind.REMOVED):
                section.entries.append(_entry(
                    "NameMap", "entry", _value(row.left), _value(row.right), row_index=row_index,
                    kind=row.kind, reason="sequence_alignment",
                ))
                continue
            for field_name in ("name", "case_preserving_hash", "non_case_preserving_hash"):
                entry = _entry("NameMap", field_name, getattr(row.left, field_name),
                               getattr(row.right, field_name), row_index=row_index)
                if entry:
                    section.entries.append(entry)
        return section

    @staticmethod
    def _export_key(item: Any) -> str:
        return _GENERATED_SUFFIX_RE.sub(
            "_#", str(getattr(item, "object_name", "")),
        )

    def _compare_objects(self, section_name: str, left: list[Any], right: list[Any],
                         field_names: tuple[str, ...],
                         rows: Optional[list[AlignedRow]] = None) -> SectionDiff:
        section = SectionDiff(section_name)
        section.rows = rows or _align_sequence(
            left, right, lambda item: str(getattr(item, "object_name", "")),
        )
        for row_index, row in enumerate(section.rows):
            if row.kind in (DiffKind.ADDED, DiffKind.REMOVED):
                section.entries.append(_entry(
                    section_name, "entry", _value(row.left), _value(row.right),
                    row_index=row_index, kind=row.kind,
                ))
                continue
            for field_name in field_names:
                entry = _entry(
                    section_name, field_name,
                    _value(getattr(row.left, field_name)),
                    _value(getattr(row.right, field_name)), row_index=row_index,
                )
                if entry:
                    section.entries.append(entry)
        return section

    @staticmethod
    def _extras_are_name_index_cascade(
        left_data: bytes, right_data: bytes, name_index_map: dict[int, int],
    ) -> bool:
        if not left_data or left_data == right_data or len(left_data) != len(right_data):
            return False
        changed = False
        offset = 0
        while offset + 4 <= len(left_data):
            left_index = int.from_bytes(left_data[offset:offset + 4], "little", signed=True)
            right_index = int.from_bytes(right_data[offset:offset + 4], "little", signed=True)
            if left_index != right_index:
                if name_index_map.get(left_index) != right_index:
                    return False
                changed = True
            offset += 4
        return changed and left_data[offset:] == right_data[offset:]

    def _compare_export(self, logical_index: int, row: AlignedRow,
                        name_index_map: dict[int, int]) -> list[SectionDiff]:
        left_export = row.left
        right_export = row.right
        left_index = row.left_index
        right_index = row.right_index
        left_props = left_export.properties if left_export else []
        right_props = right_export.properties if right_export else []
        properties = SectionDiff(
            "Properties", export_index=logical_index,
            right_export_index=right_index,
        )
        self._compare_properties(
            left_props, right_props, properties, logical_index,
            right_index, (),
        )
        sections = [properties]
        for name, attribute in (("ExtraData", "extras"), ("ExportRaw", "data")):
            section = SectionDiff(
                name, export_index=logical_index,
                right_export_index=right_index,
            )
            lv = getattr(left_export, attribute, b"") if left_export else b""
            rv = getattr(right_export, attribute, b"") if right_export else b""
            if lv != rv:
                cascade = (
                    name == "ExtraData"
                    and self._extras_are_name_index_cascade(lv, rv, name_index_map)
                )
                section.entries.append(_entry(
                    name, "bytes", lv, rv, export_index=logical_index,
                    right_export_index=right_index,
                    byte_count=max(len(lv), len(rv)),
                    kind=DiffKind.HEURISTIC_CASCADE if cascade else DiffKind.BINARY,
                    reason="fname_index_cascade" if cascade else "binary_content_changed",
                ))
            sections.append(section)
        return sections

    def _compare_properties(self, left: list[Any], right: list[Any], section: SectionDiff,
                            export_index: int, right_export_index: Optional[int],
                            parent_path: tuple[str, ...]) -> None:
        rows = _align_sequence(left, right, lambda item: (item.name, item.array_index))
        base_row_index = len(section.rows)
        section.rows.extend(rows)
        for local_row_index, row in enumerate(rows):
            row_index = base_row_index + local_row_index
            prop = row.left or row.right
            component = f"{prop.name}[{prop.array_index}]"
            path = parent_path + (component,)
            if row.kind in (DiffKind.ADDED, DiffKind.REMOVED):
                section.entries.append(_entry(
                    "Properties", "entry", _value(row.left), _value(row.right),
                    export_index=export_index, right_export_index=right_export_index,
                    row_index=row_index, property_path=path, kind=row.kind,
                ))
                continue
            for field_name in _PROPERTY_FIELDS:
                entry = _entry(
                    "Properties", field_name, getattr(row.left, field_name),
                    getattr(row.right, field_name), export_index=export_index,
                    right_export_index=right_export_index,
                    row_index=row_index, property_path=path,
                )
                if entry:
                    section.entries.append(entry)
            self._compare_properties(
                row.left.children, row.right.children, section,
                export_index, right_export_index, path,
            )

    @staticmethod
    def name_map_reverse_references(parser: UAssetParser) -> dict[int, list[str]]:
        references: dict[int, list[str]] = {i: [] for i in range(len(parser.name_map))}
        name_indices: dict[str, list[int]] = defaultdict(list)
        for index, entry in enumerate(parser.name_map):
            name_indices[entry.name].append(index)

        def add_index(index: int, location: str) -> None:
            if index in references and location not in references[index]:
                references[index].append(location)

        def add(fname: Any, location: str) -> None:
            add_index(getattr(fname, "index", -1), location)

        def add_properties(properties: list[Any], export_index: int,
                           parent: tuple[str, ...] = ()) -> None:
            for prop in properties:
                component = f"{prop.name}[{prop.array_index}]"
                path = parent + (component,)
                location = f"Export[{export_index}].Properties." + ".".join(path)
                for name_index in name_indices.get(prop.name, ()):
                    add_index(name_index, location)
                add_properties(getattr(prop, "children", []), export_index, path)

        for index, imp in enumerate(parser.import_map):
            add(imp.class_package, f"Imports[{index}].class_package")
            add(imp.class_name, f"Imports[{index}].class_name")
            add(imp.object_name, f"Imports[{index}].object_name")
        for index, export in enumerate(parser.export_map):
            add(export.object_name, f"ExportInfo[{index}].object_name")
            add_properties(getattr(export, "properties", []), index)
        return references


class DiffSession:
    """Caches parsed assets and reports while invalidating changed files."""

    def __init__(self, service: Optional[AssetDiffService] = None,
                 signature: Optional[Callable[[str], Any]] = None):
        self.service = service or AssetDiffService()
        self.signature = signature or self._file_signature
        self._parsers: dict[str, tuple[Any, UAssetParser]] = {}
        self._reports: dict[tuple[str, str], tuple[Any, Any, AssetDiffReport]] = {}

    @staticmethod
    def _file_signature(path: str) -> tuple[tuple[str, int, int] | tuple[str, None, None], ...]:
        base, _ = os.path.splitext(path)
        signatures = []
        for candidate in (path, *(base + extension for extension in (".uexp", ".ubulk", ".uptnl"))):
            try:
                stat = os.stat(candidate)
                signatures.append((candidate, stat.st_mtime_ns, stat.st_size))
            except FileNotFoundError:
                signatures.append((candidate, None, None))
        return tuple(signatures)

    def parser(self, path: str) -> UAssetParser:
        signature = self.signature(path)
        cached = self._parsers.get(path)
        if cached is None or cached[0] != signature:
            self._parsers[path] = (signature, self.service.parser_factory(path))
            self._reports = {key: value for key, value in self._reports.items() if path not in key}
        return self._parsers[path][1]

    def compare(self, left_path: str, right_path: str) -> AssetDiffReport:
        left = self.parser(left_path)
        right = self.parser(right_path)
        left_signature = self._parsers[left_path][0]
        right_signature = self._parsers[right_path][0]
        key = (left_path, right_path)
        cached = self._reports.get(key)
        if cached and cached[:2] == (left_signature, right_signature):
            return cached[2]
        report = self.service.compare_parsers(left, right, left_path, right_path)
        self._reports[key] = (left_signature, right_signature, report)
        return report

    def invalidate(self, path: Optional[str] = None) -> None:
        if path is None:
            self._parsers.clear()
            self._reports.clear()
            return
        self._parsers.pop(path, None)
        self._reports = {key: value for key, value in self._reports.items() if path not in key}
