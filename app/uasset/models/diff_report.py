"""Qt-free structured models for asset and folder diff results."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from collections.abc import Iterator
from typing import Any, Optional


class DiffKind(str, Enum):
    SAME = "same"
    CHANGED = "changed"
    ADDED = "added"
    REMOVED = "removed"
    OFFSET_NOISE = "offset_noise"
    HEURISTIC_CASCADE = "heuristic_cascade"
    BINARY = "binary"
    ERROR = "error"


class DiffConfidence(str, Enum):
    EXACT = "exact"
    STRUCTURAL = "structural"
    HEURISTIC = "heuristic"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class DiffLocation:
    section: str
    field: str = ""
    export_index: Optional[int] = None
    row_index: Optional[int] = None
    property_path: tuple[str, ...] = ()
    byte_offset: Optional[int] = None
    file_part: str = ""
    right_export_index: Optional[int] = None

    @property
    def display_path(self) -> str:
        parts = [self.section]
        if self.export_index is not None:
            parts.append(f"Export[{self.export_index}]")
        parts.extend(self.property_path)
        if self.field:
            parts.append(self.field)
        return "/".join(parts)


@dataclass
class AlignedRow:
    left_index: Optional[int]
    right_index: Optional[int]
    left: Any = None
    right: Any = None
    kind: DiffKind = DiffKind.SAME
    key: Any = None


@dataclass
class DiffEntry:
    kind: DiffKind
    location: DiffLocation
    left: Any = None
    right: Any = None
    confidence: DiffConfidence = DiffConfidence.EXACT
    reason: str = ""
    byte_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_difference(self) -> bool:
        return self.kind != DiffKind.SAME


@dataclass
class SectionDiff:
    name: str
    entries: list[DiffEntry] = field(default_factory=list)
    rows: list[AlignedRow] = field(default_factory=list)
    export_index: Optional[int] = None
    right_export_index: Optional[int] = None

    @property
    def difference_count(self) -> int:
        return sum(entry.is_difference for entry in self.entries)


@dataclass
class ParseIssue:
    message: str
    path: str = ""
    operation: str = ""
    side: str = ""
    severity: str = "error"
    exception_type: str = ""
    location: Optional[DiffLocation] = None


@dataclass
class DiffMetrics:
    file_count: int = 0
    occurrence_count: int = 0
    bytes: int = 0
    file_ids: set[str] = field(default_factory=set)
    locations: list[DiffLocation] = field(default_factory=list)
    file_locations: dict[str, list[DiffLocation]] = field(default_factory=dict)
    _location_sets: dict[str, set[DiffLocation]] = field(
        default_factory=dict, repr=False, compare=False,
    )

    def add(self, file_id: str, occurrence_count: int = 1, byte_count: int = 0,
            location: Optional[DiffLocation] = None) -> None:
        self.file_ids.add(file_id)
        self.file_count = len(self.file_ids)
        self.occurrence_count += occurrence_count
        self.bytes += byte_count
        if location is not None:
            seen = self._location_sets.setdefault(file_id, set())
            if location not in seen:
                seen.add(location)
                self.file_locations.setdefault(file_id, []).append(location)
                self.locations.append(location)


@dataclass
class AssetDiffReport:
    left_path: str = ""
    right_path: str = ""
    sections: list[SectionDiff] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    file_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def iter_entries(self) -> Iterator[DiffEntry]:
        for section in self.sections:
            yield from section.entries

    @property
    def entries(self) -> list[DiffEntry]:
        return list(self.iter_entries())

    @property
    def difference_count(self) -> int:
        return sum(section.difference_count for section in self.sections)

    @property
    def has_differences(self) -> bool:
        return bool(self.difference_count)

    def section(self, name: str, export_index: Optional[int] = None) -> Optional[SectionDiff]:
        return next((section for section in self.sections
                     if section.name == name and section.export_index == export_index), None)
