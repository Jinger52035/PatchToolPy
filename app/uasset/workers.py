"""PyQt6 worker threads for uasset loading and analysis."""

from __future__ import annotations

import os
import threading
from typing import Any, Callable, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from app.uasset.models.asset_bundle import AnalysisState, FolderDiffReport
from app.uasset.models.diff_report import (
    AssetDiffReport, DiffEntry, DiffKind, DiffLocation, SectionDiff,
)
from app.uasset.services.bundle_scan_service import BundleScanService
from app.uasset.services.diff_service import AssetDiffService
from app.uasset.services.stats_service import SemanticStatistics, StatsService
from app.uasset.uasset_parser import UAssetParser


class CancellationError(Exception):
    """Raised when cooperative worker cancellation has been requested."""


class CancellationToken:
    """Small thread-safe cancellation primitive shared with service callbacks."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self.is_cancelled():
            raise CancellationError("operation cancelled")


class _CancellableThread(QThread):
    """Common cooperative cancellation plumbing; no lifecycle signals are replaced."""

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.cancellation_token = CancellationToken()

    def cancel(self) -> None:
        self.cancellation_token.cancel()
        self.requestInterruption()

    def is_cancelled(self) -> bool:
        return (
            self.cancellation_token.is_cancelled()
            or self.isInterruptionRequested()
        )


class AssetLoadWorker(_CancellableThread):
    loaded = pyqtSignal(int, str, str, object)
    load_failed = pyqtSignal(int, str, str, str)
    load_cancelled = pyqtSignal(int, str, str)

    def __init__(
        self,
        generation: int,
        slot: str,
        path: str,
        parser_factory: Callable[[str], Any] = UAssetParser,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.generation = generation
        self.slot = slot
        self.path = path
        self.parser_factory = parser_factory

    def run(self) -> None:
        if self.is_cancelled():
            self.load_cancelled.emit(self.generation, self.slot, self.path)
            return
        try:
            parser = self.parser_factory(self.path)
        except Exception as exc:
            if self.is_cancelled():
                self.load_cancelled.emit(self.generation, self.slot, self.path)
            else:
                self.load_failed.emit(
                    self.generation, self.slot, self.path, str(exc)
                )
            return
        if self.is_cancelled():
            self.load_cancelled.emit(self.generation, self.slot, self.path)
            return
        self.loaded.emit(self.generation, self.slot, self.path, parser)


class FolderScanWorker(_CancellableThread):
    scan_progress = pyqtSignal(int, int, int)
    scan_completed = pyqtSignal(int, object)
    scan_failed = pyqtSignal(int, str)
    scan_cancelled = pyqtSignal(int, object)

    def __init__(
        self,
        generation: int,
        left_root: str,
        right_root: str,
        recursive: bool = True,
        service: Optional[BundleScanService] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.generation = generation
        self.left_root = left_root
        self.right_root = right_root
        self.recursive = recursive
        self.service = service or BundleScanService()

    def _progress(self, done: int, total: int) -> None:
        if not self.is_cancelled():
            self.scan_progress.emit(self.generation, done, total)

    def run(self) -> None:
        if self.is_cancelled():
            report = FolderDiffReport(
                self.left_root, self.right_root, cancelled=True
            )
            self.scan_cancelled.emit(self.generation, report)
            return
        try:
            report = self.service.scan(
                self.left_root,
                self.right_root,
                recursive=self.recursive,
                cancel=self.is_cancelled,
                progress=self._progress,
            )
        except Exception as exc:
            if self.is_cancelled():
                report = FolderDiffReport(
                    self.left_root, self.right_root, cancelled=True
                )
                self.scan_cancelled.emit(self.generation, report)
            else:
                self.scan_failed.emit(self.generation, str(exc))
            return
        if self.is_cancelled() or report.cancelled:
            report.cancelled = True
            self.scan_cancelled.emit(self.generation, report)
            return
        self.scan_completed.emit(self.generation, report)


class SemanticStatsWorker(_CancellableThread):
    """Analyze paired primary assets for on-demand statistics only."""

    progress = pyqtSignal(int, int, int)
    completed = pyqtSignal(int, object)
    failed = pyqtSignal(int, str)
    cancelled = pyqtSignal(int)

    def __init__(
        self,
        generation: int,
        report: FolderDiffReport,
        parser_factory: Callable[[str], Any] = UAssetParser,
        diff_service: Optional[AssetDiffService] = None,
        stats_service: Optional[StatsService] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.generation = generation
        self.report = report
        self.parser_factory = parser_factory or UAssetParser
        self.diff_service = diff_service or AssetDiffService(self.parser_factory)
        self.stats_service = stats_service or StatsService()

    def run(self) -> None:
        candidates = [
            entry for entry in self.report.entries
            if entry.state == AnalysisState.DIFF
            and entry.left_path
            and entry.right_path
        ]
        reports = []
        errors = 0
        for index, entry in enumerate(candidates, 1):
            if self.is_cancelled():
                self.cancelled.emit(self.generation)
                return
            asset_report = None
            try:
                asset_report = self.diff_service.compare_paths(
                    entry.left_path, entry.right_path,
                )
                reports.append((entry.file_id, asset_report))
            except Exception:
                errors += 1
            if asset_report is not None and not asset_report.has_differences:
                primary = entry.bundle.primary
                if primary and primary.state == AnalysisState.DIFF:
                    fallback = AssetDiffReport(
                        left_path=entry.left_path or "",
                        right_path=entry.right_path or "",
                        file_id=entry.file_id,
                        sections=[SectionDiff(
                            "Binary",
                            [DiffEntry(
                                DiffKind.BINARY,
                                DiffLocation("Binary", "bytes", file_part=entry.bundle.primary_extension),
                                byte_count=max(primary.left_size, primary.right_size),
                                reason="binary_content_changed",
                            )],
                        )],
                    )
                    reports.append((entry.file_id, fallback))
            self.progress.emit(self.generation, index, len(candidates))
        if self.is_cancelled():
            self.cancelled.emit(self.generation)
            return
        statistics = self.stats_service.aggregate_asset_reports(
            reports,
            skipped=len(self.report.entries) - len(candidates),
            errors=errors,
        )
        self.completed.emit(self.generation, statistics)


class AssetDiffWorker(_CancellableThread):
    diff_completed = pyqtSignal(int, object)
    diff_failed = pyqtSignal(int, str)
    diff_cancelled = pyqtSignal(int)

    def __init__(self, pair_generation: int, left_parser: UAssetParser,
                 right_parser: UAssetParser, left_path: str, right_path: str,
                 service: Optional[AssetDiffService] = None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.pair_generation = pair_generation
        self.left_parser = left_parser
        self.right_parser = right_parser
        self.left_path = left_path
        self.right_path = right_path
        self.service = service or AssetDiffService()

    def run(self) -> None:
        if self.is_cancelled():
            self.diff_cancelled.emit(self.pair_generation)
            return
        try:
            report = self.service.compare_parsers(
                self.left_parser, self.right_parser,
                self.left_path, self.right_path,
            )
        except Exception as exc:
            if self.is_cancelled():
                self.diff_cancelled.emit(self.pair_generation)
            else:
                self.diff_failed.emit(self.pair_generation, str(exc))
            return
        if self.is_cancelled():
            self.diff_cancelled.emit(self.pair_generation)
        else:
            self.diff_completed.emit(self.pair_generation, report)
