"""Qt-free parser loader with an explicit legacy adapter boundary."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.uasset.domain import AssetDocument
from app.uasset.domain.adapter import from_legacy_parser
from .backend import UAssetParser, get_backend


class AssetParseError(RuntimeError):
    """Raised when a primary asset cannot be parsed."""


def load_asset(path: str | Path) -> AssetDocument:
    """Read one asset through the current parser and return public models.

    The legacy parser remains behind this boundary temporarily; callers must
    only consume ``AssetDocument`` and must not access parser internals.
    """

    source = str(Path(path))
    try:
        parser = UAssetParser(source)
    except Exception as exc:
        raise AssetParseError(f"Unable to parse asset: {source}: {exc}") from exc
    document = from_legacy_parser(parser)
    return document.__class__(
        **{**document.__dict__, "backend": get_backend()}
    )


__all__ = ["AssetParseError", "load_asset"]
