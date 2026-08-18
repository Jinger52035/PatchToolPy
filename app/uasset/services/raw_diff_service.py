"""Region-aware raw byte comparison for public AssetDocument models."""

from __future__ import annotations

from dataclasses import dataclass

from app.uasset.domain import AssetDocument, AssetPartKind, RawRegion


@dataclass(frozen=True)
class RawByteDiff:
    part: AssetPartKind
    left_start: int | None
    right_start: int | None
    left_size: int
    right_size: int
    section: str = "binary"
    key: str = ""


def _regions(document: AssetDocument, part: AssetPartKind) -> tuple[RawRegion, ...]:
    return tuple(region for region in document.regions if region.part == part)


def compare_regions(left: AssetDocument, right: AssetDocument) -> tuple[RawByteDiff, ...]:
    """Compare regions by semantic key before falling back to physical ranges."""

    differences: list[RawByteDiff] = []
    for part in AssetPartKind:
        left_regions = _regions(left, part)
        right_regions = _regions(right, part)
        right_by_key = {region.key: region for region in right_regions if region.key}
        matched: set[int] = set()

        for left_region in left_regions:
            right_region = right_by_key.get(left_region.key) if left_region.key else None
            if right_region is not None:
                matched.add(id(right_region))
                if left_region.size != right_region.size or (
                    left_region.start != right_region.start
                    and left_region.confidence == "exact"
                ):
                    differences.append(RawByteDiff(
                        part, left_region.start, right_region.start,
                        left_region.size, right_region.size,
                        left_region.section, left_region.key,
                    ))
            elif left_region.size:
                differences.append(RawByteDiff(
                    part, left_region.start, None, left_region.size, 0,
                    left_region.section, left_region.key,
                ))

        for right_region in right_regions:
            if id(right_region) not in matched and right_region.size:
                differences.append(RawByteDiff(
                    part, None, right_region.start, 0, right_region.size,
                    right_region.section, right_region.key,
                ))
    return tuple(differences)


__all__ = ["RawByteDiff", "compare_regions"]
