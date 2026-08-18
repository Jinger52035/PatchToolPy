"""Aggregation of scan and on-demand structured asset statistics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from app.uasset.models.asset_bundle import AnalysisState, FolderDiffReport
from app.uasset.models.diff_report import AssetDiffReport, DiffLocation


@dataclass
class OverviewRow:
    total: int = 0
    diff: int = 0
    left_only: int = 0
    right_only: int = 0
    same: int = 0
    error: int = 0
    left_size: int = 0
    right_size: int = 0
    file_ids: set[str] = field(default_factory=set)

    @property
    def delta(self) -> int:
        return self.right_size - self.left_size


@dataclass
class ExtensionMetrics:
    diff: int = 0
    left_only: int = 0
    right_only: int = 0
    left_size: int = 0
    right_size: int = 0
    file_ids: set[str] = field(default_factory=set)

    @property
    def delta(self) -> int:
        return self.right_size - self.left_size


@dataclass
class SemanticMetrics:
    file_count: int = 0
    occurrence_count: int = 0
    bytes: int = 0
    file_ids: set[str] = field(default_factory=set)
    locations: list[DiffLocation] = field(default_factory=list)
    file_locations: dict[str, list[DiffLocation]] = field(default_factory=dict)
    _location_sets: dict[str, set[DiffLocation]] = field(default_factory=dict, repr=False)

    def add(self, file_id: str, byte_count: int, location: DiffLocation) -> None:
        self.file_ids.add(file_id)
        self.file_count = len(self.file_ids)
        self.occurrence_count += 1
        self.bytes += byte_count
        seen = self._location_sets.setdefault(file_id, set())
        if location not in seen:
            seen.add(location)
            self.file_locations.setdefault(file_id, []).append(location)
            self.locations.append(location)


@dataclass
class SemanticStatistics:
    by_reason: dict[str, SemanticMetrics] = field(default_factory=dict)
    by_section: dict[str, SemanticMetrics] = field(default_factory=dict)
    by_field: dict[str, SemanticMetrics] = field(default_factory=dict)
    analyzed: int = 0
    skipped: int = 0
    errors: int = 0
    difference_count: int = 0
    changed_bytes: int = 0


@dataclass
class DiffStatistics:
    overview_rows: dict[str, OverviewRow] = field(default_factory=dict)
    extension_rows: dict[str, ExtensionMetrics] = field(default_factory=dict)
    semantic: SemanticStatistics = field(default_factory=SemanticStatistics)


class StatsService:
    def aggregate(self, folder_report: FolderDiffReport) -> DiffStatistics:
        stats = DiffStatistics()
        entries = folder_report.entries
        stats.overview_rows["all"] = self._overview_row(entries)
        stats.overview_rows[".umap"] = self._overview_row(
            entry for entry in entries
            if entry.bundle.primary_extension.lower() == ".umap"
        )
        for entry in entries:
            extension = entry.bundle.primary_extension.lower()
            row = stats.extension_rows.setdefault(extension, ExtensionMetrics())
            row.file_ids.add(entry.file_id)
            row.left_size += entry.bundle.left_size
            row.right_size += entry.bundle.right_size
            if entry.state == AnalysisState.DIFF:
                row.diff += 1
            elif entry.state == AnalysisState.LEFT_ONLY:
                row.left_only += 1
            elif entry.state == AnalysisState.RIGHT_ONLY:
                row.right_only += 1
        return stats

    def aggregate_asset_reports(
        self,
        reports: Iterable[tuple[str, AssetDiffReport]],
        *,
        skipped: int = 0,
        errors: int = 0,
    ) -> SemanticStatistics:
        result = SemanticStatistics(skipped=skipped, errors=errors)
        for file_id, report in reports:
            result.analyzed += 1
            if report.issues:
                result.errors += 1
            for entry in report.iter_entries():
                if not entry.is_difference:
                    continue
                result.difference_count += 1
                result.changed_bytes += entry.byte_count
                reason = entry.reason or entry.kind.value
                section = entry.location.section or "(root)"
                field_name = entry.location.field or "(none)"
                for bucket, key in (
                    (result.by_reason, reason),
                    (result.by_section, section),
                    (result.by_field, field_name),
                ):
                    bucket.setdefault(key, SemanticMetrics()).add(
                        file_id, entry.byte_count, entry.location,
                    )
        return result

    @staticmethod
    def _overview_row(entries) -> OverviewRow:
        row = OverviewRow()
        for entry in entries:
            row.total += 1
            row.file_ids.add(entry.file_id)
            row.left_size += entry.bundle.left_size
            row.right_size += entry.bundle.right_size
            if entry.state == AnalysisState.DIFF:
                row.diff += 1
            elif entry.state == AnalysisState.LEFT_ONLY:
                row.left_only += 1
            elif entry.state == AnalysisState.RIGHT_ONLY:
                row.right_only += 1
            elif entry.state == AnalysisState.SAME:
                row.same += 1
            elif entry.state == AnalysisState.ERROR:
                row.error += 1
        return row
