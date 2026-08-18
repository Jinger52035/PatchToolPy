"""Pure service layer for uasset analysis."""

from .bundle_scan_service import BundleScanService
from .diff_service import AssetDiffService, DiffSession
from .diff_service_v2 import (
    AssetDiffReport as RebuiltAssetDiffReport,
    DiffEntry as RebuiltDiffEntry,
    DiffKind as RebuiltDiffKind,
    compare_documents,
)
from .raw_diff_service import RawByteDiff, compare_regions
from .stats_service import (
    DiffStatistics, SemanticMetrics, SemanticStatistics, StatsService,
)
from .stats_service_v2 import (
    DiffStatistics as RebuiltDiffStatistics,
    Metric as RebuiltMetric,
    aggregate as aggregate_rebuilt_statistics,
)

__all__ = [
    "AssetDiffService", "BundleScanService", "DiffSession", "DiffStatistics",
    "SemanticMetrics", "SemanticStatistics", "StatsService", "RawByteDiff",
    "compare_documents", "compare_regions", "RebuiltAssetDiffReport",
    "RebuiltDiffEntry", "RebuiltDiffKind", "RebuiltDiffStatistics",
    "RebuiltMetric", "aggregate_rebuilt_statistics",
]
