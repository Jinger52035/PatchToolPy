"""Local cache management for MemReport JSON files.

Stores parsed JSON in a local application cache folder so that
the original memreport directory is not polluted with .json files.
"""

import hashlib
import os
import sys


def get_cache_dir() -> str:
    """Return the application cache directory, creating it if needed.

    Uses a ``cache`` folder next to the application entry point so that
    cached data lives alongside the software itself.
    """
    # Determine application root: directory of the main script / frozen exe
    if getattr(sys, "frozen", False):
        app_root = os.path.dirname(sys.executable)
    else:
        app_root = os.path.dirname(os.path.abspath(sys.argv[0]))

    cache_dir = os.path.join(app_root, "cache")
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def _path_hash(filepath: str) -> str:
    """Create a short hash from a file's absolute path."""
    norm = os.path.normpath(os.path.abspath(filepath))
    return hashlib.md5(norm.encode("utf-8")).hexdigest()[:12]


def get_cached_json_path(filepath: str) -> str:
    """Return the cache JSON path for a given memreport file.

    Format: <cache_dir>/<basename>_<pathhash>.json
    This avoids collisions for files with the same name in different folders.
    """
    cache_dir = get_cache_dir()
    basename = os.path.splitext(os.path.basename(filepath))[0]
    path_hash = _path_hash(filepath)
    return os.path.join(cache_dir, f"{basename}_{path_hash}.json")


def is_cache_valid(filepath: str, json_path: str | None = None) -> bool:
    """Check if a cached JSON file exists and is newer than the source file."""
    if json_path is None:
        json_path = get_cached_json_path(filepath)

    if not os.path.isfile(json_path):
        return False

    try:
        src_mtime = os.path.getmtime(filepath)
        json_mtime = os.path.getmtime(json_path)
        return json_mtime >= src_mtime
    except OSError:
        return False
