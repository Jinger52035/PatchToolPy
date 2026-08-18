"""Parser facade for the rebuilt UAsset domain."""

from .backend import get_backend
from .loader import AssetParseError, load_asset

__all__ = ["AssetParseError", "get_backend", "load_asset"]
