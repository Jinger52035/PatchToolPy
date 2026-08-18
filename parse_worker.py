"""
parse_worker.py — module-level worker for multiprocessing-based asset parsing.

Must be a top-level importable module (not a local closure) so that
multiprocessing can pickle the function on Windows (spawn context).

Called by app/uasset/folder_compare_dialog._analyze_diff_entries via ProcessPoolExecutor.
"""

import os
import sys

# Ensure the project root is on sys.path when this module is loaded in a
# subprocess (the spawn context starts a fresh Python interpreter).
_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _parse_entry_impl(path_a: str, path_b: str) -> str:
    """Core implementation — returns the diff summary string."""
    from app.uasset.parser.backend import UAssetParser
    from app.uasset.compare_dialog import asset_diff_summary
    from app.uasset.folder_compare_dialog import _format_diff_summary
    from gui.property_parser_loader import parse_properties as _parse_props

    # Step 1: lightweight parse — load header + data bytes, skip property_parser
    parser_a = UAssetParser(path_a, parse_properties=False)
    parser_b = UAssetParser(path_b, parse_properties=False)

    # Step 2: parse properties on-demand only for exports whose raw data differs
    s_a = parser_a.summary
    s_b = parser_b.summary
    n = max(len(parser_a.export_map), len(parser_b.export_map))
    for i in range(n):
        exp_a = parser_a.export_map[i] if i < len(parser_a.export_map) else None
        exp_b = parser_b.export_map[i] if i < len(parser_b.export_map) else None
        data_a = exp_a.data if exp_a else b""
        data_b = exp_b.data if exp_b else b""
        if data_a == data_b:
            continue  # identical — skip property parsing entirely
        if exp_a and exp_a.data:
            try:
                exp_a.properties, exp_a.extras, exp_a.regions = _parse_props(
                    exp_a.data, parser_a.name_map,
                    s_a.file_version_ue4, s_a.file_version_ue5,
                    exp_a.object_flags,
                )
            except Exception:
                exp_a.properties = []
                exp_a.extras = exp_a.data
                exp_a.regions = []
        if exp_b and exp_b.data:
            try:
                exp_b.properties, exp_b.extras, exp_b.regions = _parse_props(
                    exp_b.data, parser_b.name_map,
                    s_b.file_version_ue4, s_b.file_version_ue5,
                    exp_b.object_flags,
                )
            except Exception:
                exp_b.properties = []
                exp_b.extras = exp_b.data
                exp_b.regions = []

    return _format_diff_summary(asset_diff_summary(parser_a, parser_b))


def parse_entry(path_a: str, path_b: str) -> tuple:
    """Parse two asset files and return (path_a, diff_summary_string).

    Runs inside a subprocess worker — no Qt, no shared state.
    All imports are deferred so the subprocess doesn't load Qt.
    """
    try:
        summary = _parse_entry_impl(path_a, path_b)
    except Exception as exc:
        summary = f"(parse error: {exc})"
    return path_a, summary
