"""Qt-free public models for parsed Unreal assets."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Mapping, Sequence


class AssetPartKind(str, Enum):
    PRIMARY = "primary"
    UEXP = "uexp"
    UBULK = "ubulk"
    UPTNL = "uptnl"


class ParseIssueKind(str, Enum):
    WARNING = "warning"
    ERROR = "error"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class AssetPart:
    """One physical file belonging to an asset bundle."""

    path: str
    kind: AssetPartKind
    size: int = 0
    exists: bool = True
    digest: str | None = None


@dataclass(frozen=True)
class ParseIssue:
    message: str
    kind: ParseIssueKind = ParseIssueKind.ERROR
    path: str | None = None
    section: str | None = None
    export_index: int | None = None
    offset: int | None = None


@dataclass(frozen=True)
class RawRegion:
    """A half-open byte range with a stable semantic identity."""

    part: AssetPartKind
    start: int
    end: int
    section: str
    key: str = ""
    owner_export: int | None = None
    property_path: str | None = None
    confidence: str = "exact"

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise ValueError("RawRegion must use a valid half-open range")

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class PropertyNode:
    name: str
    value: Any = None
    property_type: str = ""
    array_index: int = 0
    path: str = ""
    offset: int | None = None
    size: int | None = None
    children: tuple["PropertyNode", ...] = ()
    parse_issue: ParseIssue | None = None


@dataclass(frozen=True)
class ExportDocument:
    index: int
    object_name: str = ""
    class_name: str = ""
    outer_index: int = 0
    serial_offset: int = 0
    serial_size: int = 0
    properties: tuple[PropertyNode, ...] = ()
    extras: bytes = b""
    regions: tuple[RawRegion, ...] = ()
    raw_data: bytes = b""


@dataclass(frozen=True)
class AssetDocument:
    """Stable parser output consumed by services, CLI and Qt presentation."""

    path: str
    parts: tuple[AssetPart, ...] = ()
    summary: Mapping[str, Any] = field(default_factory=dict)
    names: tuple[Any, ...] = ()
    imports: tuple[Any, ...] = ()
    exports: tuple[ExportDocument, ...] = ()
    soft_object_paths: tuple[Any, ...] = ()
    depends_map: tuple[Any, ...] = ()
    soft_package_references: tuple[Any, ...] = ()
    data_resources: tuple[Any, ...] = ()
    custom_versions: tuple[Any, ...] = ()
    regions: tuple[RawRegion, ...] = ()
    issues: tuple[ParseIssue, ...] = ()
    backend: str = "python"

    @property
    def primary_path(self) -> Path:
        return Path(self.path)

    @property
    def has_errors(self) -> bool:
        return any(issue.kind == ParseIssueKind.ERROR for issue in self.issues)

    def part(self, kind: AssetPartKind) -> AssetPart | None:
        return next((part for part in self.parts if part.kind == kind), None)


@dataclass(frozen=True)
class LogicalAssetLayout:
    parts: tuple[AssetPart, ...] = ()
    regions: tuple[RawRegion, ...] = ()

    def regions_for(self, part: AssetPartKind) -> tuple[RawRegion, ...]:
        return tuple(region for region in self.regions if region.part == part)


@dataclass(frozen=True)
class BundleFile:
    path: str
    kind: AssetPartKind
    size: int = 0
    digest: str | None = None
    exists: bool = True


@dataclass(frozen=True)
class AssetBundle:
    relative_path: str
    primary_extension: str | None
    files: tuple[BundleFile, ...] = ()

    @property
    def is_orphan_sidecar(self) -> bool:
        return self.primary_extension is None


@dataclass(frozen=True)
class BundleDiffReport:
    left_root: str
    right_root: str
    bundles: tuple[AssetBundle, ...] = ()
    issues: tuple[ParseIssue, ...] = ()
    cancelled: bool = False
    schema_version: int = 1


__all__ = [
    "AssetBundle", "AssetDocument", "AssetPart", "AssetPartKind",
    "BundleDiffReport", "BundleFile", "ExportDocument", "LogicalAssetLayout",
    "ParseIssue", "ParseIssueKind", "PropertyNode", "RawRegion",
]
