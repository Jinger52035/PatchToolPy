"""Public facade for the rebuilt, Qt-independent UAsset pipeline."""

from __future__ import annotations

from pathlib import Path

from app.uasset.domain import AssetDocument
from app.uasset.parser import AssetParseError, load_asset
from app.uasset.services.bundle_scan_service_v2 import scan as scan_bundles
from app.uasset.services.diff_service_v2 import AssetDiffReport, compare_documents
from app.uasset.services.stats_service_v2 import DiffStatistics, aggregate


def compare_paths(left: str | Path, right: str | Path) -> AssetDiffReport:
    """Load and compare two assets through the public domain boundary."""

    return compare_documents(load_asset(left), load_asset(right))


def statistics(reports: list[AssetDiffReport]) -> DiffStatistics:
    return aggregate(reports)


__all__ = [
    "AssetDocument", "AssetDiffReport", "AssetParseError", "DiffStatistics",
    "compare_documents", "compare_paths", "load_asset", "scan_bundles", "statistics",
]
