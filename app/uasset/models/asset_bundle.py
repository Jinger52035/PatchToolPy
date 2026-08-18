"""Qt-free models for primary Unreal assets and their sidecar files."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from .diff_report import ParseIssue

PRIMARY_EXTS = (".uasset", ".umap")
SIDECAR_EXTS = (".uexp", ".ubulk", ".uptnl")


class AnalysisState(str, Enum):
    PENDING = "pending"
    SAME = "same"
    DIFF = "diff"
    LEFT_ONLY = "left_only"
    RIGHT_ONLY = "right_only"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class FilePart:
    extension: str
    left_path: Optional[str] = None
    right_path: Optional[str] = None
    left_size: int = 0
    right_size: int = 0
    left_hash: str = ""
    right_hash: str = ""
    state: AnalysisState = AnalysisState.PENDING
    issue: Optional[ParseIssue] = None

    @property
    def path(self) -> Optional[str]:
        return self.left_path or self.right_path

    @property
    def total_size(self) -> int:
        return self.left_size + self.right_size

    @property
    def size_delta(self) -> int:
        return self.right_size - self.left_size


@dataclass
class AssetBundle:
    relative_path: str
    primary_extension: str
    left_root: str = ""
    right_root: str = ""
    parts: dict[str, FilePart] = field(default_factory=dict)

    @property
    def primary(self) -> Optional[FilePart]:
        return self.parts.get(self.primary_extension)

    @property
    def path(self) -> Optional[str]:
        return self.primary.path if self.primary else None

    @property
    def left_path(self) -> Optional[str]:
        return self.primary.left_path if self.primary else None

    @property
    def right_path(self) -> Optional[str]:
        return self.primary.right_path if self.primary else None

    @property
    def total_size(self) -> int:
        return sum(part.total_size for part in self.parts.values())

    @property
    def left_size(self) -> int:
        return sum(part.left_size for part in self.parts.values())

    @property
    def right_size(self) -> int:
        return sum(part.right_size for part in self.parts.values())

    @property
    def file_id(self) -> str:
        return self.relative_path.replace("\\", "/").lower()


@dataclass
class FolderDiffEntry:
    bundle: AssetBundle
    state: AnalysisState
    differing_parts: list[str] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)

    @property
    def file_id(self) -> str:
        return self.bundle.file_id

    @property
    def relative_path(self) -> str:
        return self.bundle.relative_path

    @property
    def left_path(self) -> Optional[str]:
        return self.bundle.left_path

    @property
    def right_path(self) -> Optional[str]:
        return self.bundle.right_path

    @property
    def total_size(self) -> int:
        return self.bundle.total_size


@dataclass
class FolderDiffReport:
    left_root: str
    right_root: str
    entries: list[FolderDiffEntry] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    orphan_sidecars: list[str] = field(default_factory=list)
    cancelled: bool = False

    @property
    def total_size(self) -> int:
        return sum(entry.total_size for entry in self.entries)

    @property
    def path(self) -> Path:
        return Path(self.left_root or self.right_root)
