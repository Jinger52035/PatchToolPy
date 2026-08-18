"""Select the accelerated Cython parser when it is available."""

from __future__ import annotations

import importlib
import logging as _logging

_SYMBOLS = (
    "UAssetParser", "FName", "FNameEntry", "FObjectImport", "FObjectExport",
    "FPackageFileSummary", "FCustomVersion", "FDataResource", "FSoftObjectPath",
    "FGenerationInfo", "BinaryReader",
)

try:
    _module = importlib.import_module("app.uasset.parser.uasset_parser_cy")
    BACKEND = "cython"
    DESCRIPTION = "app.uasset.parser.uasset_parser_cy (.pyd/.so)"
except ImportError:
    _module = importlib.import_module("app.uasset.uasset_parser")
    BACKEND = "python"
    DESCRIPTION = "app.uasset.uasset_parser (.py)"

for _symbol in _SYMBOLS:
    globals()[_symbol] = getattr(_module, _symbol)

_logging.getLogger(__name__).debug("backend: %s", DESCRIPTION)


def get_backend() -> str:
    return BACKEND


__all__ = [*_SYMBOLS, "DESCRIPTION", "BACKEND", "get_backend"]
