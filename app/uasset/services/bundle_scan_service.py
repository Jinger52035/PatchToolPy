"""Fast folder scanner that compares asset bundles without parsing assets."""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable, Optional

from app.uasset.models.asset_bundle import (
    PRIMARY_EXTS, SIDECAR_EXTS, AnalysisState, AssetBundle, FilePart,
    FolderDiffEntry, FolderDiffReport,
)
from app.uasset.models.diff_report import ParseIssue

CancelCallback = Optional[Callable[[], bool]]
ProgressCallback = Optional[Callable[[int, int], None]]


class BundleScanService:
    def __init__(self, chunk_size: int = 1 << 20):
        self.chunk_size = chunk_size

    def scan(self, left_root: str, right_root: str, recursive: bool = True,
             cancel: CancelCallback = None,
             progress: ProgressCallback = None) -> FolderDiffReport:
        report = FolderDiffReport(left_root, right_root)
        left, left_orphans, left_issues = self._collect(left_root, recursive, "left")
        right, right_orphans, right_issues = self._collect(right_root, recursive, "right")
        report.issues.extend(left_issues + right_issues)
        report.orphan_sidecars.extend(left_orphans + right_orphans)
        report.issues.extend(ParseIssue("orphan sidecar", path, "scan", severity="warning")
                             for path in report.orphan_sidecars)
        keys = sorted(set(left) | set(right))
        workers = min(os.cpu_count() or 1, 8)
        pending = {}
        results: dict[int, FolderDiffEntry] = {}
        next_key = 0
        done_count = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            while next_key < len(keys) or pending:
                while (next_key < len(keys) and len(pending) < workers * 2
                       and not (cancel and cancel())):
                    key = keys[next_key]
                    bundle = self._merge_bundle(
                        key, left.get(key), right.get(key), left_root, right_root)
                    future = executor.submit(self._compare_bundle, bundle, cancel)
                    pending[future] = next_key
                    next_key += 1
                if cancel and cancel():
                    report.cancelled = True
                    for future in pending:
                        future.cancel()
                    break
                if not pending:
                    break
                completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    index = pending.pop(future)
                    entry = future.result()
                    results[index] = entry
                    done_count += 1
                    if progress:
                        progress(done_count, len(keys))
                    if entry.state == AnalysisState.CANCELLED:
                        report.cancelled = True
                if report.cancelled:
                    for future in pending:
                        future.cancel()
                    break
        report.entries = [results[index] for index in sorted(results)]
        return report

    def _collect(self, root: str, recursive: bool, side: str
                 ) -> tuple[dict[str, AssetBundle], list[str], list[ParseIssue]]:
        bundles: dict[str, AssetBundle] = {}
        sidecars: list[tuple[str, str, str]] = []
        issues: list[ParseIssue] = []
        try:
            iterator = Path(root).rglob("*") if recursive else Path(root).glob("*")
            for path in iterator:
                try:
                    if not path.is_file():
                        continue
                except OSError as exc:
                    issues.append(ParseIssue(str(exc), str(path), "stat", side,
                                             exception_type=type(exc).__name__))
                    continue
                extension = path.suffix.lower()
                relative = path.relative_to(root).as_posix()
                if extension in PRIMARY_EXTS:
                    key = relative.lower()
                    bundle = AssetBundle(relative, extension)
                    kwargs = {f"{side}_path": str(path)}
                    bundle.parts[extension] = FilePart(extension, **kwargs)
                    bundles[key] = bundle
                elif extension in SIDECAR_EXTS:
                    sidecars.append((relative, extension, str(path)))
        except OSError as exc:
            issues.append(ParseIssue(str(exc), root, "scan", side,
                                     exception_type=type(exc).__name__))

        by_stem = {str(Path(bundle.relative_path).with_suffix("")).lower(): bundle
                   for bundle in bundles.values()}
        orphans: list[str] = []
        for relative, extension, absolute in sidecars:
            bundle = by_stem.get(str(Path(relative).with_suffix("")).lower())
            if bundle is None:
                orphans.append(absolute)
                continue
            part = bundle.parts.setdefault(extension, FilePart(extension))
            setattr(part, f"{side}_path", absolute)
        return bundles, orphans, issues

    @staticmethod
    def _merge_bundle(key: str, left: Optional[AssetBundle], right: Optional[AssetBundle],
                      left_root: str, right_root: str) -> AssetBundle:
        source = left or right
        bundle = AssetBundle(source.relative_path, source.primary_extension, left_root, right_root)
        extensions = set(left.parts if left else ()) | set(right.parts if right else ())
        for extension in extensions:
            lp = left.parts.get(extension).left_path if left and extension in left.parts else None
            rp = right.parts.get(extension).right_path if right and extension in right.parts else None
            bundle.parts[extension] = FilePart(extension, lp, rp)
        return bundle

    def _compare_bundle(self, bundle: AssetBundle, cancel: CancelCallback) -> FolderDiffEntry:
        differing: list[str] = []
        issues: list[ParseIssue] = []
        for extension in sorted(bundle.parts):
            part = bundle.parts[extension]
            if cancel and cancel():
                part.state = AnalysisState.CANCELLED
                return FolderDiffEntry(bundle, AnalysisState.CANCELLED, differing, issues)
            if part.left_path is None:
                part.state = AnalysisState.RIGHT_ONLY
                differing.append(extension)
                self._populate_size(part, "right", issues)
            elif part.right_path is None:
                part.state = AnalysisState.LEFT_ONLY
                differing.append(extension)
                self._populate_size(part, "left", issues)
            else:
                self._compare_part(part, issues, cancel)
                if part.state != AnalysisState.SAME:
                    differing.append(extension)
        if issues:
            state = AnalysisState.ERROR
        elif any(part.state == AnalysisState.CANCELLED for part in bundle.parts.values()):
            state = AnalysisState.CANCELLED
        elif not differing:
            state = AnalysisState.SAME
        elif bundle.primary and bundle.primary.state == AnalysisState.LEFT_ONLY:
            state = AnalysisState.LEFT_ONLY
        elif bundle.primary and bundle.primary.state == AnalysisState.RIGHT_ONLY:
            state = AnalysisState.RIGHT_ONLY
        else:
            state = AnalysisState.DIFF
        return FolderDiffEntry(bundle, state, differing, issues)

    def _populate_size(self, part: FilePart, side: str, issues: list[ParseIssue]) -> bool:
        path = getattr(part, f"{side}_path")
        try:
            setattr(part, f"{side}_size", os.path.getsize(path))
            return True
        except OSError as exc:
            issue = ParseIssue(str(exc), path or "", "stat", side,
                               exception_type=type(exc).__name__)
            issues.append(issue)
            part.issue = issue
            part.state = AnalysisState.ERROR
            return False

    def _compare_part(self, part: FilePart, issues: list[ParseIssue], cancel: CancelCallback) -> None:
        if not self._populate_size(part, "left", issues) or not self._populate_size(part, "right", issues):
            return
        if part.left_size != part.right_size:
            part.state = AnalysisState.DIFF
            return
        try:
            left_hash = self._stream_hash(part.left_path, cancel)
            if left_hash is None:
                part.state = AnalysisState.CANCELLED
                return
            part.left_hash = left_hash
            right_hash = self._stream_hash(part.right_path, cancel)
            if right_hash is None:
                part.state = AnalysisState.CANCELLED
                return
            part.right_hash = right_hash
            part.state = AnalysisState.SAME if part.left_hash == part.right_hash else AnalysisState.DIFF
        except OSError as exc:
            side = "left" if not part.left_hash else "right"
            path = part.left_path if side == "left" else part.right_path
            issue = ParseIssue(str(exc), path or "", "read", side,
                               exception_type=type(exc).__name__)
            issues.append(issue)
            part.issue = issue
            part.state = AnalysisState.ERROR

    def _stream_hash(self, path: str, cancel: CancelCallback) -> Optional[str]:
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            while True:
                if cancel and cancel():
                    return None
                chunk = stream.read(self.chunk_size)
                if not chunk:
                    return digest.hexdigest()
                digest.update(chunk)
