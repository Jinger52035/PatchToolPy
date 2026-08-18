"""Scan-only Bundle service for the rebuilt UAsset boundary."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

from app.uasset.domain import (
    AssetBundle,
    AssetPartKind,
    BundleDiffReport,
    BundleFile,
)

PRIMARY = {".uasset", ".umap"}
SIDECARS = {".uexp": AssetPartKind.UEXP, ".ubulk": AssetPartKind.UBULK, ".uptnl": AssetPartKind.UPTNL}


def _files(root: Path, recursive: bool) -> dict[str, list[Path]]:
    paths = root.rglob("*") if recursive else root.glob("*")
    result: dict[str, list[Path]] = {}
    for path in paths:
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in PRIMARY and suffix not in SIDECARS:
            continue
        relative = path.relative_to(root).as_posix().lower()
        stem = relative[: -len(suffix)]
        result.setdefault(stem, []).append(path)
    return result


def _digest(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _bundle(root: Path, stem: str, paths: list[Path]) -> AssetBundle:
    primary = next((path for path in paths if path.suffix.lower() in PRIMARY), None)
    files = []
    for path in sorted(paths, key=lambda item: item.suffix.lower()):
        suffix = path.suffix.lower()
        kind = AssetPartKind.PRIMARY if suffix in PRIMARY else SIDECARS[suffix]
        files.append(BundleFile(
            path=str(path), kind=kind, size=path.stat().st_size, digest=_digest(path), exists=True,
        ))
    return AssetBundle(stem + (primary.suffix.lower() if primary else ""), primary.suffix.lower() if primary else None, tuple(files))


def scan(left_root: str, right_root: str, recursive: bool = True, cancelled: Callable[[], bool] | None = None) -> BundleDiffReport:
    """Scan file parts only; no UAsset parsing is performed."""

    left = Path(left_root)
    right = Path(right_root)
    left_map = _files(left, recursive)
    right_map = _files(right, recursive)
    stems = sorted(set(left_map) | set(right_map))
    bundles = []
    for stem in stems:
        if cancelled and cancelled():
            return BundleDiffReport(str(left), str(right), tuple(bundles), cancelled=True)
        paths = left_map.get(stem, []) + right_map.get(stem, [])
        bundles.append(_bundle(left if left_map.get(stem) else right, stem, paths))
    return BundleDiffReport(str(left), str(right), tuple(bundles))


__all__ = ["scan"]
