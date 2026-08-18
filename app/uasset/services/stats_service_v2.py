"""Statistics over the rebuilt immutable diff reports."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .diff_service_v2 import AssetDiffReport


@dataclass(frozen=True)
class Metric:
    occurrences: int
    files: int


@dataclass(frozen=True)
class DiffStatistics:
    reasons: dict[str, Metric]
    sections: dict[str, Metric]
    fields: dict[str, Metric]


def aggregate(reports: list[AssetDiffReport]) -> DiffStatistics:
    counters: dict[str, Counter[str]] = {
        "reasons": Counter(), "sections": Counter(), "fields": Counter(),
    }
    file_ids: dict[str, defaultdict[str, set[str]]] = {
        key: defaultdict(set) for key in counters
    }
    for report in reports:
        file_id = f"{report.left_path}\n{report.right_path}"
        for entry in report.differences:
            values = {
                "reasons": entry.reason or entry.kind.value,
                "sections": entry.section,
                "fields": entry.field,
            }
            for group, value in values.items():
                counters[group][value] += 1
                file_ids[group][value].add(file_id)
    return DiffStatistics(
        **{
            group: {key: Metric(count, len(file_ids[group][key])) for key, count in counts.items()}
            for group, counts in counters.items()
        }
    )


__all__ = ["DiffStatistics", "Metric", "aggregate"]
