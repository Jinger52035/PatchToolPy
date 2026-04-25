import hashlib
import os
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class FileStatus(Enum):
    ADDED = "added"
    DELETED = "deleted"
    MODIFIED = "modified"
    SAME = "same"


@dataclass
class FileEntry:
    rel_path: str
    status: FileStatus
    size_left: int = 0
    size_right: int = 0
    mtime_left: float = 0.0
    mtime_right: float = 0.0

    @property
    def filename(self) -> str:
        return os.path.basename(self.rel_path)

    @property
    def directory(self) -> str:
        return os.path.dirname(self.rel_path)

    @property
    def mtime_left_str(self) -> str:
        if self.mtime_left == 0:
            return ""
        return datetime.fromtimestamp(self.mtime_left).strftime("%Y-%m-%d %H:%M:%S")

    @property
    def mtime_right_str(self) -> str:
        if self.mtime_right == 0:
            return ""
        return datetime.fromtimestamp(self.mtime_right).strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class CompareResult:
    left_root: str
    right_root: str
    entries: list[FileEntry] = field(default_factory=list)

    @property
    def added(self) -> list[FileEntry]:
        return [e for e in self.entries if e.status == FileStatus.ADDED]

    @property
    def deleted(self) -> list[FileEntry]:
        return [e for e in self.entries if e.status == FileStatus.DELETED]

    @property
    def modified(self) -> list[FileEntry]:
        return [e for e in self.entries if e.status == FileStatus.MODIFIED]

    @property
    def same(self) -> list[FileEntry]:
        return [e for e in self.entries if e.status == FileStatus.SAME]

    @property
    def diff_count(self) -> int:
        return len(self.added) + len(self.deleted) + len(self.modified)


DEFAULT_IGNORE = {
    ".git", ".svn", ".hg",
    "__pycache__", ".pytest_cache",
    "node_modules", ".DS_Store",
    "Thumbs.db", ".vs", ".idea",
}


def _file_hash(filepath: str) -> str:
    h = hashlib.md5()
    try:
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


@dataclass
class _FileInfo:
    size: int
    mtime: float


def _collect_files(root: str, ignore: set[str]) -> dict[str, _FileInfo]:
    result = {}
    root = os.path.normpath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ignore]
        for fname in filenames:
            if fname in ignore:
                continue
            full = os.path.join(dirpath, fname)
            rel = os.path.relpath(full, root).replace("\\", "/")
            try:
                stat = os.stat(full)
                result[rel] = _FileInfo(size=stat.st_size, mtime=stat.st_mtime)
            except OSError:
                result[rel] = _FileInfo(size=0, mtime=0.0)
    return result


def compare_folders(
    left: str,
    right: str,
    ignore: set[str] | None = None,
) -> CompareResult:
    if ignore is None:
        ignore = DEFAULT_IGNORE

    left = os.path.normpath(left)
    right = os.path.normpath(right)

    left_files = _collect_files(left, ignore)
    right_files = _collect_files(right, ignore)

    all_paths = sorted(set(left_files.keys()) | set(right_files.keys()))
    entries = []

    for rel in all_paths:
        in_left = rel in left_files
        in_right = rel in right_files

        if in_left and not in_right:
            info = left_files[rel]
            entries.append(FileEntry(
                rel_path=rel,
                status=FileStatus.DELETED,
                size_left=info.size,
                size_right=0,
                mtime_left=info.mtime,
                mtime_right=0.0,
            ))
        elif not in_left and in_right:
            info = right_files[rel]
            entries.append(FileEntry(
                rel_path=rel,
                status=FileStatus.ADDED,
                size_left=0,
                size_right=info.size,
                mtime_left=0.0,
                mtime_right=info.mtime,
            ))
        else:
            left_info = left_files[rel]
            right_info = right_files[rel]
            left_path = os.path.join(left, rel)
            right_path = os.path.join(right, rel)
            if _file_hash(left_path) == _file_hash(right_path):
                status = FileStatus.SAME
            else:
                status = FileStatus.MODIFIED
            entries.append(FileEntry(
                rel_path=rel,
                status=status,
                size_left=left_info.size,
                size_right=right_info.size,
                mtime_left=left_info.mtime,
                mtime_right=right_info.mtime,
            ))

    return CompareResult(left_root=left, right_root=right, entries=entries)
