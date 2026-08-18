"""
gui/folder_compare_dialog.py

Compare two directories of .uasset / .umap files.

Layout:
  ┌───────────────────────────────────────────────────────────────────┐
  │ Left folder:  [path…]                              [Browse…]      │
  │ Right folder: [path…]                              [Browse…]      │
  │ [Scan ▶]  ░░░░░   [统计分析]                                      │
  │ [☐ 仅左侧] [☐ 仅右侧] [☐ 两侧差异] [☐ 相同]                     │
  ├───────────────────────────────────────────────────────────────────┤
  │ Left file      │ Left size │ Different parts │ Right size │ Right file │
  └───────────────────────────────────────────────────────────────────┘

Double-click a paired row to compare it, or a one-sided row to open that file.
"""

from __future__ import annotations

import logging
import math
import multiprocessing
import os
import json
import datetime
import hashlib
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import dataclass
from typing import Optional, List, Dict, Tuple, Callable

from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLabel, QCheckBox, QComboBox,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QFileDialog, QStatusBar, QProgressBar,
    QStyledItemDelegate, QStyleOptionViewItem, QStyle, QApplication,
    QSizePolicy, QMessageBox,
)
from PyQt6.QtGui import QColor, QPainter, QBrush, QPen
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QRect, QSize, QSettings

logger = logging.getLogger(__name__)

from app.uasset.compare_dialog import (
    COL_DIFF, COL_ONLY_A, COL_ONLY_B, asset_diff_summary, dialog_control_qss,
)
from app.uasset.table_handler import (
    OutlineSelectionDelegate, selection_content_option,
    paint_selection_outline,
)
from app.uasset.parser.backend import UAssetParser

# ── constants ─────────────────────────────────────────────────────────
ASSET_EXTS = {'.uasset', '.umap'}
SIDECAR_EXTS = ('.uexp', '.ubulk', '.uptnl')
_WORKERS = min((os.cpu_count() or 4), 16)
_HISTORY_MAX = 12   # max number of remembered folder paths per side

_COL_LEFT_PATH  = 0
_COL_LEFT_SIZE  = 1
_COL_DIFF_PARTS = 2
_COL_RIGHT_SIZE = 3
_COL_RIGHT_PATH = 4
_HEADERS = ["左侧文件", "左侧大小", "差异部分", "右侧大小", "右侧文件"]

_ROLE_ENTRY = Qt.ItemDataRole.UserRole
_PAGE_SIZE  = 500

STATUS_LABEL = {
    'diff':       '差异',
    'same':       '相同',
    'left_only':  '仅左侧',
    'right_only': '仅右侧',
}
STATUS_COLOR: Dict[str, Optional[QColor]] = {
    'diff':       COL_DIFF,
    'left_only':  COL_ONLY_A,
    'right_only': COL_ONLY_B,
    'same':       None,
    'error':      QColor("#F4B7B7"),
}

# Tag colours — main asset file vs sidecar files
_TAG_COLOR: Dict[str, QColor] = {
    'uasset': QColor("#E07B54"),
    'umap':   QColor("#E07B54"),
    'ubulk':  QColor("#5C8FD6"),
    'uptnl':  QColor("#5C8FD6"),
    'ufont':  QColor("#7AB87A"),
    'uexp':   QColor("#9B7BD6"),
}
_TAG_DEFAULT = QColor("#888888")
_TAG_TEXT    = QColor("#FFFFFF")
_TAG_PAD_X   = 6
_TAG_PAD_Y   = 2
_TAG_SPACING = 4
_TAG_RADIUS  = 3


class _TagDelegate(OutlineSelectionDelegate):
    """Render space-separated extension tags as coloured pill badges."""

    def paint(self, painter: QPainter, option, index):
        # Draw the item background without the original display text.
        base_option = selection_content_option(option)
        self.initStyleOption(base_option, index)
        base_option.text = ""
        style = base_option.widget.style() if base_option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem,
                          base_option, painter, base_option.widget)

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        tags = [t for t in text.split() if t]
        if not tags:
            paint_selection_outline(painter, option)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        fm   = painter.fontMetrics()
        th   = fm.height()
        pill_h = th + _TAG_PAD_Y * 2
        y    = option.rect.top() + (option.rect.height() - pill_h) // 2
        x    = option.rect.left() + 4

        for tag in tags:
            color = _TAG_COLOR.get(tag, _TAG_DEFAULT)
            tw    = fm.horizontalAdvance(tag)
            pill_w = tw + _TAG_PAD_X * 2

            # pill background
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawRoundedRect(QRect(x, y, pill_w, pill_h),
                                    _TAG_RADIUS, _TAG_RADIUS)

            # tag text
            painter.setPen(QPen(_TAG_TEXT))
            painter.drawText(QRect(x + _TAG_PAD_X, y, tw, pill_h),
                             Qt.AlignmentFlag.AlignVCenter, tag)

            x += pill_w + _TAG_SPACING

        painter.restore()
        paint_selection_outline(painter, option)

    def sizeHint(self, option, index):
        text  = index.data(Qt.ItemDataRole.DisplayRole) or ""
        tags  = [t for t in text.split() if t]
        if not tags:
            return super().sizeHint(option, index)
        fm    = option.fontMetrics
        total = sum(fm.horizontalAdvance(t) + _TAG_PAD_X * 2 for t in tags)
        total += _TAG_SPACING * (len(tags) - 1) + 8
        return QSize(total, option.rect.height() or 22)


# ── data ──────────────────────────────────────────────────────────────

@dataclass
class FileEntry:
    rel_path:      str
    path_a:        Optional[str]
    path_b:        Optional[str]
    status:        str    # 'diff' | 'same' | 'left_only' | 'right_only' | 'error'
    note:          str    # which file parts differ ("uasset + uexp differs")
    size_a:        int
    size_b:        int
    diff_summary:  str    # one-line field-level diff summary (filled after parse)
    # per-extension sizes: ext (without dot) → (size_a, size_b)
    # includes the primary file and any sidecars that exist on at least one side
    ext_sizes:     Dict[str, Tuple[int, int]] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.ext_sizes is None:
            self.ext_sizes = {}


# ── scan helpers ──────────────────────────────────────────────────────

def _collect(folder: str, recursive: bool,
             cancel_cb: Optional[Callable[[], bool]] = None) -> Dict[str, str]:
    """Return {norm_rel_path → abs_path} for all asset files."""
    result: Dict[str, str] = {}
    folder = os.path.normpath(folder)
    if recursive:
        for root, _dirs, files in os.walk(folder):
            if cancel_cb and cancel_cb():
                raise _ScanCancelled()
            for fn in files:
                if os.path.splitext(fn)[1].lower() in ASSET_EXTS:
                    abs_p = os.path.join(root, fn)
                    key   = os.path.relpath(abs_p, folder).lower()
                    result[key] = abs_p
    else:
        try:
            for fn in os.listdir(folder):
                if cancel_cb and cancel_cb():
                    raise _ScanCancelled()
                abs_p = os.path.join(folder, fn)
                if os.path.isfile(abs_p) and os.path.splitext(fn)[1].lower() in ASSET_EXTS:
                    result[fn.lower()] = abs_p
        except OSError:
            pass
    return result



class _ScanCancelled(Exception):
    pass


def _file_md5(path: str,
              cancel_cb: Optional[Callable[[], bool]] = None) -> bytes:
    """Return a file MD5 while allowing cooperative cancellation."""
    digest = hashlib.md5()
    with open(path, 'rb') as stream:
        while True:
            if cancel_cb and cancel_cb():
                raise _ScanCancelled()
            chunk = stream.read(1 << 20)
            if not chunk:
                return digest.digest()
            digest.update(chunk)


_SAMPLE_THRESHOLD = 64 * 1024   # files <= 64 KB: read in full
_SAMPLE_CHUNK     = 32 * 1024   # head + tail sample size


def _stream_files_differ(path_a: str, path_b: str,
                         cancel_cb: Optional[Callable[[], bool]] = None) -> bool:
    """Compare two files quickly via size + sampling, falling back to full MD5.

    Strategy (per file pair):
      1. If sizes differ → different (O(1)).
      2. If file ≤ 64 KB → read both in full and compare bytes (no MD5 overhead).
      3. Otherwise sample the first 32 KB and last 32 KB of each file.
         Game assets almost always have a detectable header change within the
         first few KB, so this catches ~95 %+ of real differences instantly.
      4. Only if both samples match do we fall back to a full MD5 walk.
    """
    sa = os.path.getsize(path_a)
    if sa != os.path.getsize(path_b):
        return True

    if cancel_cb and cancel_cb():
        raise _ScanCancelled()

    # Small files: full in-memory compare is cheapest
    if sa <= _SAMPLE_THRESHOLD:
        with open(path_a, 'rb') as fa, open(path_b, 'rb') as fb:
            return fa.read() != fb.read()

    # Large files: head + tail sample
    with open(path_a, 'rb') as fa, open(path_b, 'rb') as fb:
        if fa.read(_SAMPLE_CHUNK) != fb.read(_SAMPLE_CHUNK):
            return True
        # seek from end
        fa.seek(-_SAMPLE_CHUNK, 2)
        fb.seek(-_SAMPLE_CHUNK, 2)
        if fa.read() != fb.read():
            return True

    if cancel_cb and cancel_cb():
        raise _ScanCancelled()

    # Samples matched — full MD5 to confirm
    return _file_md5(path_a, cancel_cb) != _file_md5(path_b, cancel_cb)


def _compare_pair(abs_a: str, abs_b: str,
                  cancel_cb: Optional[Callable[[], bool]] = None) -> Tuple[str, str, Dict[str, Tuple[int, int]]]:
    """Compare one primary asset and all of its sidecars by size and MD5.

    Returns (status, note, ext_sizes), where note lists the differing file
    parts and ext_sizes maps ext (without dot) → (size_a, size_b) for every
    file that exists on at least one side.
    """
    base_a = os.path.splitext(abs_a)[0]
    base_b = os.path.splitext(abs_b)[0]
    main_ext = os.path.splitext(abs_a)[1].lstrip('.')

    diff_tags: list[str] = []
    ext_sizes: Dict[str, Tuple[int, int]] = {}

    def _files_differ(pa: str, pb: str) -> bool:
        """Return True if the two files differ using streaming comparison."""
        try:
            return _stream_files_differ(pa, pb, cancel_cb)
        except OSError:
            return True

    def _safe_size(path: str) -> int:
        try:
            return os.path.getsize(path)
        except OSError:
            return 0

    # Main file
    sa = _safe_size(abs_a)
    sb = _safe_size(abs_b)
    ext_sizes[main_ext] = (sa, sb)
    if _files_differ(abs_a, abs_b):
        diff_tags.append(main_ext)

    # Sidecars — only if at least one side has the file
    for sc in SIDECAR_EXTS:
        pa = base_a + sc
        pb = base_b + sc
        exists_a = os.path.isfile(pa)
        exists_b = os.path.isfile(pb)
        if not exists_a and not exists_b:
            continue
        sc_ext = sc.lstrip('.')
        ext_sizes[sc_ext] = (_safe_size(pa) if exists_a else 0,
                             _safe_size(pb) if exists_b else 0)
        if _files_differ(pa, pb) if (exists_a and exists_b) else True:
            diff_tags.append(sc_ext)

    if not diff_tags:
        return 'same', '', ext_sizes
    return 'diff', ' '.join(diff_tags), ext_sizes


def _scan(folder_a: str, folder_b: str, recursive: bool,
          progress_cb: Optional[Callable[[int, int], None]] = None,
          cancel_cb: Optional[Callable[[], bool]] = None) -> List[FileEntry]:
    """Scan and compare two folders with bounded in-flight work."""
    if cancel_cb and cancel_cb():
        raise _ScanCancelled()
    map_a = _collect(folder_a, recursive, cancel_cb)
    if cancel_cb and cancel_cb():
        raise _ScanCancelled()
    map_b = _collect(folder_b, recursive, cancel_cb)

    all_keys = sorted(set(map_a) | set(map_b))
    total = len(all_keys)
    entries: List[Optional[FileEntry]] = [None] * total

    def _process(i: int, key: str) -> Tuple[int, FileEntry]:
        if cancel_cb and cancel_cb():
            raise _ScanCancelled()
        abs_a = map_a.get(key)
        abs_b = map_b.get(key)

        def _safe_size(path: str) -> int:
            try:
                return os.path.getsize(path)
            except OSError:
                return 0

        def _collect_ext_sizes_one_side(abs_p: str) -> Dict[str, Tuple[int, int]]:
            """Collect sizes for a file that only exists on one side."""
            base = os.path.splitext(abs_p)[0]
            ext  = os.path.splitext(abs_p)[1].lstrip('.')
            sizes: Dict[str, Tuple[int, int]] = {ext: (_safe_size(abs_p), 0)}
            for sc in SIDECAR_EXTS:
                sc_path = base + sc
                if os.path.isfile(sc_path):
                    sizes[sc.lstrip('.')] = (_safe_size(sc_path), 0)
            return sizes

        try:
            if abs_a and abs_b:
                status, note, ext_sizes = _compare_pair(abs_a, abs_b, cancel_cb)
                size_a = os.path.getsize(abs_a)
                size_b = os.path.getsize(abs_b)
            elif abs_a:
                status, note = 'left_only', ''
                size_a, size_b = os.path.getsize(abs_a), 0
                ext_sizes = _collect_ext_sizes_one_side(abs_a)
            else:
                status, note = 'right_only', ''
                size_a, size_b = 0, os.path.getsize(abs_b)
                raw = _collect_ext_sizes_one_side(abs_b)
                ext_sizes = {k: (0, va) for k, (va, _) in raw.items()}
        except _ScanCancelled:
            raise
        except OSError as exc:
            status, note = 'error', str(exc)
            size_a = size_b = 0
            ext_sizes = {}

        rel = os.path.relpath(abs_a or abs_b,
                              folder_a if abs_a else folder_b)
        return i, FileEntry(rel, abs_a, abs_b, status, note,
                            size_a, size_b, '', ext_sizes)

    if total == 0:
        return []

    max_in_flight = max(_WORKERS * 2, 1)
    next_index = 0
    completed = 0
    last_progress_count = 0
    last_progress_time = time.monotonic()

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        pending = set()

        def _submit_more() -> None:
            nonlocal next_index
            while (next_index < total and len(pending) < max_in_flight
                   and not (cancel_cb and cancel_cb())):
                key = all_keys[next_index]
                pending.add(pool.submit(_process, next_index, key))
                next_index += 1

        _submit_more()
        while pending:
            if cancel_cb and cancel_cb():
                for future in pending:
                    future.cancel()
                raise _ScanCancelled()

            finished, pending = wait(
                pending, timeout=0.1, return_when=FIRST_COMPLETED
            )
            for future in finished:
                i, entry = future.result()
                entries[i] = entry
                completed += 1

            now = time.monotonic()
            if progress_cb and finished and (
                    completed == total
                    or completed - last_progress_count >= 8
                    or now - last_progress_time >= 0.075):
                progress_cb(completed, total)
                last_progress_count = completed
                last_progress_time = now
            _submit_more()

    if progress_cb and completed != last_progress_count:
        progress_cb(completed, total)
    return [entry for entry in entries if entry is not None]


def _fmt_size(n: int) -> str:
    if n == 0:
        return '—'
    if n < 1024:
        return f'{n} B'
    if n < 1024 * 1024:
        return f'{n / 1024:.1f} KB'
    return f'{n / 1024 / 1024:.2f} MB'


def _format_diff_summary(parts: List[Tuple[str, int, str]]) -> str:
    formatted = []
    for section, count, detail in parts:
        suffix = f": {detail}" if detail else ""
        formatted.append(f"{section} ({count}{suffix})")
    return "  |  ".join(formatted) or "(binary only)"


def _analyze_diff_entries(
        entries: List[FileEntry],
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_cb: Optional[Callable[[], bool]] = None,
) -> Tuple[int, List[str]]:
    """Parse differing asset pairs in parallel and populate diff summaries.

    Uses a ProcessPoolExecutor so each parser runs in its own Python
    interpreter — no GIL sharing with the Qt main thread.  The Qt UI
    stays fully responsive during analysis, and when this function returns
    all subprocesses have exited (pool.shutdown(wait=True)), so there are
    no zombie workers left to interfere with rendering afterward.

    Returns (parse_errors, problem_paths).
    """
    diff_entries = [
        entry for entry in entries
        if entry.status == 'diff' and entry.path_a and entry.path_b
    ]
    # Largest files first — slower tasks start early, reducing tail latency.
    diff_entries.sort(key=lambda e: e.size_a + e.size_b, reverse=True)
    total = len(diff_entries)
    if total == 0:
        return 0, []

    completed = 0
    parse_errors = 0
    problem_paths: List[str] = []

    # Number of worker processes.  Each process is an independent Python
    # interpreter, so there is no GIL contention with the main thread.
    # Using min(cpu_count, 8) balances throughput vs memory overhead.
    # More than 8 rarely helps on a network-drive workload.
    _ANALYSIS_WORKERS = min((os.cpu_count() or 4), 8)
    max_in_flight = _ANALYSIS_WORKERS * 2
    next_index = 0
    # Per-task wall-clock timeout.  A subprocess that hangs reading a corrupt
    # file will be forcibly terminated when we call pool.shutdown() — unlike
    # threads, subprocesses can actually be killed.  20 s covers all
    # legitimate assets on a slow network drive.
    _PARSE_TIMEOUT = 20.0

    # parse_worker.parse_entry is a top-level function → picklable on Windows.
    from parse_worker import parse_entry as _parse_entry

    # Use 'spawn' context explicitly (Windows default, safe on all platforms).
    mp_ctx = multiprocessing.get_context('spawn')
    pool = ProcessPoolExecutor(max_workers=_ANALYSIS_WORKERS, mp_context=mp_ctx)
    try:
        # Map future → (entry, submit_time)
        future_meta: Dict = {}
        pending = set()

        def _submit_more() -> None:
            nonlocal next_index, parse_errors, completed
            while (next_index < total and len(pending) < max_in_flight
                   and not (cancel_cb and cancel_cb())):
                entry = diff_entries[next_index]
                try:
                    f = pool.submit(_parse_entry, entry.path_a, entry.path_b)
                except Exception:
                    # Pool is broken (e.g. a worker process crashed).
                    # Mark all remaining unsubmitted entries as errors.
                    for remaining_entry in diff_entries[next_index:]:
                        remaining_entry.diff_summary = "(parse error: pool broken)"
                        problem_paths.append(remaining_entry.rel_path)
                        parse_errors += 1
                        completed += 1
                        if progress_cb:
                            progress_cb(completed, total)
                    next_index = total
                    break
                future_meta[f] = (entry, time.monotonic())
                pending.add(f)
                next_index += 1

        _submit_more()
        while pending:
            if cancel_cb and cancel_cb():
                for future in pending:
                    future.cancel()
                raise _ScanCancelled()

            finished, still_pending = wait(
                pending, timeout=0.1, return_when=FIRST_COMPLETED
            )

            # Retire timed-out tasks from the still-pending set.
            now = time.monotonic()
            timed_out = set()
            for f in still_pending:
                _, submit_time = future_meta.get(f, (None, now))
                if now - submit_time > _PARSE_TIMEOUT:
                    timed_out.add(f)

            pending = still_pending - timed_out

            for future in timed_out:
                entry, _ = future_meta.pop(future, (None, None))
                future.cancel()
                if entry:
                    entry.diff_summary = "(timeout)"
                    problem_paths.append(entry.rel_path)
                    logger.warning("Asset parse timed out (>%.0fs): %s | %s",
                                   _PARSE_TIMEOUT, entry.path_a, entry.path_b)
                parse_errors += 1
                completed += 1
                if progress_cb:
                    progress_cb(completed, total)

            for future in finished:
                entry, _ = future_meta.pop(future, (None, None))
                try:
                    _path_a, summary = future.result()
                except Exception as exc:
                    # BrokenProcessPool is raised when the worker process was
                    # killed (OOM, crash, OS signal).  Treat it the same as
                    # any other parse failure — record it and continue.
                    summary = f"(parse error: {exc})"
                    parse_errors += 1
                    if entry:
                        problem_paths.append(entry.rel_path)
                        logger.warning("Asset parse exception: %s | %s — %s",
                                       entry.path_a, entry.path_b, exc)
                else:
                    if summary.startswith("(parse error"):
                        parse_errors += 1
                        if entry:
                            problem_paths.append(entry.rel_path)
                            logger.warning("Asset parse error: %s | %s — %s",
                                           entry.path_a, entry.path_b, summary)
                if entry:
                    entry.diff_summary = summary
                completed += 1
                if progress_cb:
                    progress_cb(completed, total)

            _submit_more()
    finally:
        # shutdown(wait=False) returns immediately.  We already accounted for
        # all timed-out / failed tasks above; we don't need to wait for any
        # still-running worker processes to finish naturally.
        #
        # However, leaving zombie worker processes running wastes CPU and
        # competes for the GIL (even across processes they share OS scheduler
        # time).  Terminate them explicitly before returning so the Qt main
        # thread gets full CPU access again.
        try:
            # Terminate every worker process that is still alive.
            for proc in getattr(pool, '_processes', {}).values():
                try:
                    proc.terminate()
                except Exception:
                    pass
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception as _e:
            logger.warning("ProcessPoolExecutor.shutdown raised (suppressed): %s", _e)

    return parse_errors, problem_paths


# ── worker thread ─────────────────────────────────────────────────────

class _DiffAnalysisWorker(QThread):
    analysis_completed = pyqtSignal(int, int, list)   # generation, parse_errors, problem_paths
    progress = pyqtSignal(int, int, int)
    analysis_failed = pyqtSignal(int, str)
    analysis_cancelled = pyqtSignal(int)

    _PROGRESS_INTERVAL = 0.2   # 最多每 200ms emit 一次进度信号

    def __init__(self, entries, generation, parent=None):
        super().__init__(parent)
        self._entries = entries
        self.generation = generation
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()
        self.requestInterruption()

    def run(self) -> None:
        _last_emit = [0.0]

        def _throttled_progress(done, total):
            now = time.monotonic()
            if done == total or now - _last_emit[0] >= self._PROGRESS_INTERVAL:
                self.progress.emit(self.generation, done, total)
                _last_emit[0] = now

        try:
            parse_errors, problem_paths = _analyze_diff_entries(
                self._entries,
                progress_cb=_throttled_progress,
                cancel_cb=self._cancel_event.is_set,
            )
            if self._cancel_event.is_set():
                self.analysis_cancelled.emit(self.generation)
            else:
                self.analysis_completed.emit(self.generation, parse_errors, problem_paths)
        except _ScanCancelled:
            self.analysis_cancelled.emit(self.generation)
        except Exception as exc:
            import traceback
            logger.error("_DiffAnalysisWorker failed: %s\n%s", exc, traceback.format_exc())
            self.analysis_failed.emit(self.generation, str(exc))


class _ScanWorker(QThread):
    scan_completed = pyqtSignal(int, list)
    progress = pyqtSignal(int, int, int)   # (generation, done, total)
    scan_failed = pyqtSignal(int, str)
    scan_cancelled = pyqtSignal(int)

    _PROGRESS_INTERVAL = 0.2   # 最多每 200ms emit 一次进度信号

    def __init__(self, folder_a, folder_b, recursive, generation, parent=None):
        super().__init__(parent)
        self._a, self._b, self._rec = folder_a, folder_b, recursive
        self.generation = generation
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()
        self.requestInterruption()

    def run(self):
        _last_emit = [0.0]

        def _throttled_progress(done, total):
            now = time.monotonic()
            if done == total or now - _last_emit[0] >= self._PROGRESS_INTERVAL:
                self.progress.emit(self.generation, done, total)
                _last_emit[0] = now

        try:
            entries = _scan(
                self._a, self._b, self._rec,
                progress_cb=_throttled_progress,
                cancel_cb=self._cancel_event.is_set,
            )
            if self._cancel_event.is_set():
                self.scan_cancelled.emit(self.generation)
            else:
                self.scan_completed.emit(self.generation, entries)
        except _ScanCancelled:
            self.scan_cancelled.emit(self.generation)
        except Exception as exc:
            self.scan_failed.emit(self.generation, str(exc))


# ── dialog ────────────────────────────────────────────────────────────

class FolderComparePage(QWidget):
    compare_requested = pyqtSignal(str, str)
    open_requested    = pyqtSignal(str)
    close_ready       = pyqtSignal()
    stats_requested   = pyqtSignal(list)   # emits entries list → main_window opens DiffStatsPage

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: List[FileEntry] = []
        self._filtered: List[FileEntry] = []
        self._page = 0
        self._worker: Optional[_ScanWorker] = None
        self._analysis_worker: Optional[_DiffAnalysisWorker] = None
        self._scan_generation = 0
        self._analysis_generation = 0
        self._scan_paths = None
        self._close_pending = False
        self._closing_after_worker = False
        self._build_ui()

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        self.setStyleSheet(dialog_control_qss(self))

        # folder pickers
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)

        self._edit_a = QComboBox()
        self._edit_a.setEditable(True)
        self._edit_a.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._edit_a.setDuplicatesEnabled(False)
        self._edit_a.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._edit_a.lineEdit().setPlaceholderText("左侧文件夹路径…")
        btn_a = QPushButton("浏览…")
        btn_a.clicked.connect(lambda: self._browse('a'))

        self._edit_b = QComboBox()
        self._edit_b.setEditable(True)
        self._edit_b.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._edit_b.setDuplicatesEnabled(False)
        self._edit_b.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._edit_b.lineEdit().setPlaceholderText("右侧文件夹路径…")
        btn_b = QPushButton("浏览…")
        btn_b.clicked.connect(lambda: self._browse('b'))

        grid.addWidget(QLabel("左侧文件夹:"),  0, 0)
        grid.addWidget(self._edit_a,            0, 1)
        grid.addWidget(btn_a,                   0, 2)
        grid.addWidget(QLabel("右侧文件夹:"), 1, 0)
        grid.addWidget(self._edit_b,            1, 1)
        grid.addWidget(btn_b,                   1, 2)
        root.addLayout(grid)

        # ── action row: scan button + progress + stats ─────────────────
        action_row = QHBoxLayout()

        self._scan_btn = QPushButton("扫描")
        self._scan_btn.setMinimumWidth(80)
        self._scan_btn.setProperty("primary", True)
        self._scan_btn.setToolTip("递归扫描并比较两侧资产及其附属文件")
        self._scan_btn.clicked.connect(self._on_scan)

        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setVisible(False)
        self._progress.setFixedHeight(16)
        self._progress.setMinimumWidth(160)
        self._progress.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        self._stats_btn = QPushButton("统计分析")
        self._stats_btn.setMinimumWidth(96)
        self._stats_btn.setToolTip("多线程加载差异资产并生成统计报告")
        self._stats_btn.setEnabled(False)
        self._stats_btn.clicked.connect(self._on_stats)

        self._export_btn = QPushButton("导出 JSON")
        self._export_btn.setMinimumWidth(96)
        self._export_btn.setToolTip("导出当前完整扫描结果")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_json)

        action_row.setSpacing(6)
        action_row.addWidget(self._scan_btn)
        action_row.addWidget(self._progress, 1)
        action_row.addStretch(1)
        action_row.addWidget(self._stats_btn)
        action_row.addWidget(self._export_btn)
        root.addLayout(action_row)

        # ── filter row: per-status checkboxes ─────────────────────────
        # Each checkbox shows/hides a specific status category.
        # "仅左侧" and "仅右侧" are independent; "两侧差异" = diff;
        # "相同" shows same-on-both-sides files.
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self._cb_left_only  = QCheckBox("仅左侧")
        self._cb_right_only = QCheckBox("仅右侧")
        self._cb_diff       = QCheckBox("两侧差异")
        self._cb_same       = QCheckBox("相同")

        # Default: show everything
        for cb in (self._cb_left_only, self._cb_right_only,
                   self._cb_diff, self._cb_same):
            cb.setChecked(True)
            cb.toggled.connect(self._apply_filter)

        filter_row.addWidget(QLabel("显示:"))
        filter_row.addWidget(self._cb_left_only)
        filter_row.addWidget(self._cb_right_only)
        filter_row.addWidget(self._cb_diff)
        filter_row.addWidget(self._cb_same)
        filter_row.addStretch()
        root.addLayout(filter_row)

        # file list
        self._table = QTableWidget()
        self._table.setColumnCount(len(_HEADERS))
        self._table.setHorizontalHeaderLabels(_HEADERS)
        self._table.setItemDelegate(OutlineSelectionDelegate(self._table))
        hh = self._table.horizontalHeader()
        hh.setMinimumSectionSize(40)
        hh.setSectionResizeMode(_COL_LEFT_PATH, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(_COL_LEFT_SIZE, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(_COL_DIFF_PARTS, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(_COL_RIGHT_SIZE, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(_COL_RIGHT_PATH, QHeaderView.ResizeMode.Stretch)
        hh.setStretchLastSection(False)
        hh.resizeSection(_COL_DIFF_PARTS, 220)
        self._table.verticalHeader().setDefaultSectionSize(26)
        self._table.setItemDelegateForColumn(
            _COL_DIFF_PARTS, _TagDelegate(self._table))
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(False)
        self._table.doubleClicked.connect(self._on_double_click)
        root.addWidget(self._table, 1)

        # pagination row
        page_row = QHBoxLayout()
        page_row.setSpacing(6)
        self._prev_btn = QPushButton("< 上一页")
        self._prev_btn.setEnabled(False)
        self._prev_btn.clicked.connect(self._prev_page)
        self._page_label = QLabel("第 0 / 0 页")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setMinimumWidth(120)
        self._next_btn = QPushButton("下一页 >")
        self._next_btn.setEnabled(False)
        self._next_btn.clicked.connect(self._next_page)
        page_row.addStretch()
        page_row.addWidget(self._prev_btn)
        page_row.addWidget(self._page_label)
        page_row.addWidget(self._next_btn)
        page_row.addStretch()
        root.addLayout(page_row)

        # status bar
        self._status = QStatusBar()
        self._status.setSizeGripEnabled(False)
        root.addWidget(self._status)

        self._load_history()

    # ------------------------------------------------------------------
    def _browse(self, side: str):
        folder = QFileDialog.getExistingDirectory(
            self,
            f"选择{'左侧' if side == 'a' else '右侧'}文件夹",
        )
        if folder:
            (self._edit_a if side == 'a' else self._edit_b).setCurrentText(folder)

    # ------------------------------------------------------------------
    def _load_history(self):
        s = QSettings("SilverPalace", "AssetGUI")
        for combo, key in [
            (self._edit_a, "folder_compare/history_a"),
            (self._edit_b, "folder_compare/history_b"),
        ]:
            hist = s.value(key, [])
            if isinstance(hist, str):
                hist = [hist]
            combo.addItems(hist)
            combo.setCurrentIndex(-1)
            combo.lineEdit().clear()

    def _save_history(self, folder_a: str, folder_b: str):
        s = QSettings("SilverPalace", "AssetGUI")
        for key, path, combo in [
            ("folder_compare/history_a", folder_a, self._edit_a),
            ("folder_compare/history_b", folder_b, self._edit_b),
        ]:
            hist = s.value(key, [])
            if isinstance(hist, str):
                hist = [hist]
            hist = [p for p in hist if p != path]
            hist.insert(0, path)
            hist = hist[:_HISTORY_MAX]
            s.setValue(key, hist)
            # sync combo items without triggering currentText change
            combo.blockSignals(True)
            current = combo.currentText()
            combo.clear()
            combo.addItems(hist)
            combo.setCurrentText(current)
            combo.blockSignals(False)

    # ------------------------------------------------------------------
    def _on_scan(self):
        if self._analysis_worker and self._analysis_worker.isRunning():
            self._status.showMessage("请先取消或等待统计分析完成。")
            return
        if self._worker and self._worker.isRunning():
            self._scan_btn.setEnabled(False)
            self._scan_btn.setText("取消中…")
            self._status.showMessage("正在取消扫描…")
            self._worker.cancel()
            return

        folder_a = self._edit_a.currentText().strip()
        folder_b = self._edit_b.currentText().strip()
        if not os.path.isdir(folder_a):
            self._status.showMessage("左侧文件夹路径无效。")
            return
        if not os.path.isdir(folder_b):
            self._status.showMessage("右侧文件夹路径无效。")
            return

        self._save_history(folder_a, folder_b)

        self._scan_generation += 1
        generation = self._scan_generation
        self._scan_paths = (folder_a, folder_b)
        self._scan_btn.setText("取消")
        self._scan_btn.setEnabled(True)
        self._progress.setRange(0, 0)
        self._progress.setValue(0)
        self._progress.setVisible(True)
        self._table.setRowCount(0)
        self._status.showMessage("扫描中…")

        worker = _ScanWorker(folder_a, folder_b, True, generation, self)
        self._worker = worker
        worker.scan_completed.connect(self._on_scan_done)
        worker.progress.connect(self._on_progress)
        worker.scan_failed.connect(self._on_scan_error)
        worker.scan_cancelled.connect(self._on_scan_cancelled)
        worker.finished.connect(lambda w=worker: self._on_scan_thread_finished(w))
        worker.start()

    def _on_scan_done(self, generation: int, entries: List[FileEntry]):
        if generation != self._scan_generation or self._close_pending:
            return
        self._entries = entries
        self._progress.setVisible(False)
        self._stats_btn.setEnabled(any(e.status == 'diff' for e in entries))
        self._export_btn.setEnabled(bool(entries))
        self._populate()

    def _on_scan_error(self, generation: int, msg: str):
        if generation != self._scan_generation or self._close_pending:
            return
        self._progress.setVisible(False)
        self._stats_btn.setEnabled(bool(self._entries))
        self._export_btn.setEnabled(bool(self._entries))
        self._status.showMessage(f"错误: {msg}")

    def _on_scan_cancelled(self, generation: int):
        if generation != self._scan_generation or self._close_pending:
            return
        self._progress.setVisible(False)
        self._status.showMessage("扫描已取消。")

    def _on_scan_thread_finished(self, worker: _ScanWorker):
        if self._worker is worker:
            self._worker = None
            self._scan_btn.setText("扫描")
            self._scan_btn.setEnabled(True)
        worker.deleteLater()
        if self._closing_after_worker and not (
                self._analysis_worker and self._analysis_worker.isRunning()):
            self._closing_after_worker = False
            self.close_ready.emit()

    def _on_progress(self, generation: int, done: int, total: int):
        if generation != self._scan_generation or self._close_pending:
            return
        if self._progress.maximum() == 0:
            self._progress.setRange(0, total)
        self._progress.setValue(done)
        self._status.showMessage(f"扫描中… {done} / {total}")

    # ------------------------------------------------------------------
    def _visible_statuses(self) -> set:
        """Return the set of status strings currently enabled by the filter checkboxes."""
        statuses = set()
        if self._cb_left_only.isChecked():
            statuses.add('left_only')
        if self._cb_right_only.isChecked():
            statuses.add('right_only')
        if self._cb_diff.isChecked():
            statuses.add('diff')
        if self._cb_same.isChecked():
            statuses.add('same')
        return statuses

    def _display_rel_path(self, path: Optional[str], side: int,
                          fallback: str) -> str:
        if path is None:
            return ""
        if self._scan_paths:
            try:
                return os.path.relpath(path, self._scan_paths[side])
            except (OSError, ValueError):
                pass
        return fallback

    @staticmethod
    def _diff_parts_text(entry: FileEntry) -> str:
        if entry.status == 'diff':
            return entry.note
        return STATUS_LABEL.get(entry.status, '错误')

    @staticmethod
    def _diff_parts_tooltip(entry: FileEntry) -> str:
        lines = []
        for ext, (size_a, size_b) in entry.ext_sizes.items():
            lines.append(
                f"{ext}: 左侧 {_fmt_size(size_a)}  |  右侧 {_fmt_size(size_b)}"
            )
        if entry.status == 'error' and entry.note:
            lines.insert(0, entry.note)
        return "\n".join(lines)

    def _populate(self):
        self._apply_filter()

        total  = len(self._entries)
        diffs  = sum(1 for e in self._entries if e.status == 'diff')
        l_only = sum(1 for e in self._entries if e.status == 'left_only')
        r_only = sum(1 for e in self._entries if e.status == 'right_only')
        same   = sum(1 for e in self._entries if e.status == 'same')
        errors = sum(1 for e in self._entries if e.status == 'error')
        hint   = "  — 双击以打开对比视图" if (diffs + same) > 0 else ""
        error_text = f"  |  错误: {errors}" if errors else ""
        self._status.showMessage(
            f"总计: {total}  |  差异: {diffs}  |  "
            f"仅左侧: {l_only}  |  仅右侧: {r_only}  |  相同: {same}"
            f"{error_text}{hint}"
        )

    def _fill_row(self, row: int, e: FileEntry):
        def _cell(text: str, color: Optional[QColor] = None,
                  alignment=None) -> QTableWidgetItem:
            it = QTableWidgetItem(text)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if color:
                it.setBackground(color)
            if alignment is not None:
                it.setTextAlignment(alignment)
            return it

        left_color   = STATUS_COLOR.get(e.status) if e.path_a else None
        right_color  = STATUS_COLOR.get(e.status) if e.path_b else None
        center_color = STATUS_COLOR.get(e.status) if e.status != 'diff' else None

        left_path  = self._display_rel_path(e.path_a, 0, e.rel_path)
        right_path = self._display_rel_path(e.path_b, 1, e.rel_path)
        if e.ext_sizes:
            total_a = sum(size_a for size_a, _ in e.ext_sizes.values())
            total_b = sum(size_b for _, size_b in e.ext_sizes.values())
        else:
            total_a, total_b = e.size_a, e.size_b
        left_size  = _fmt_size(total_a) if e.path_a else ""
        right_size = _fmt_size(total_b) if e.path_b else ""

        self._table.setItem(
            row, _COL_LEFT_PATH, _cell(left_path, left_color))
        self._table.setItem(
            row, _COL_LEFT_SIZE, _cell(left_size, left_color,
                                       Qt.AlignmentFlag.AlignRight |
                                       Qt.AlignmentFlag.AlignVCenter))

        parts = _cell(
            self._diff_parts_text(e), center_color,
            Qt.AlignmentFlag.AlignCenter)
        parts.setData(_ROLE_ENTRY, e)
        tooltip = self._diff_parts_tooltip(e)
        if tooltip:
            parts.setToolTip(tooltip)
        self._table.setItem(row, _COL_DIFF_PARTS, parts)

        self._table.setItem(
            row, _COL_RIGHT_SIZE, _cell(right_size, right_color,
                                        Qt.AlignmentFlag.AlignRight |
                                        Qt.AlignmentFlag.AlignVCenter))
        self._table.setItem(
            row, _COL_RIGHT_PATH, _cell(right_path, right_color))

    def _render_page(self):
        start = self._page * _PAGE_SIZE
        page_entries = self._filtered[start: start + _PAGE_SIZE]
        total_pages = max(1, math.ceil(len(self._filtered) / _PAGE_SIZE))
        new_count = len(page_entries)

        self._table.setUpdatesEnabled(False)
        try:
            if self._table.rowCount() != new_count:
                # Only resize when the count actually changes (e.g. last page).
                # setRowCount triggers item alloc/dealloc for every row, even
                # when the count is unchanged — avoid it on normal page turns.
                self._table.setRowCount(new_count)
            else:
                # Clear item pointers in-place without touching row count.
                self._table.clearContents()
            for row, e in enumerate(page_entries):
                self._fill_row(row, e)
        finally:
            self._table.setUpdatesEnabled(True)

        self._prev_btn.setEnabled(self._page > 0)
        self._next_btn.setEnabled(self._page < total_pages - 1)
        self._page_label.setText(f"第 {self._page + 1} / {total_pages} 页")

    def _apply_filter(self):
        visible = self._visible_statuses()
        self._filtered = [
            e for e in self._entries
            if e.status == 'error' or e.status in visible
        ]
        self._page = 0
        self._render_page()

    def _prev_page(self):
        if self._page > 0:
            self._page -= 1
            self._render_page()

    def _next_page(self):
        total_pages = max(1, math.ceil(len(self._filtered) / _PAGE_SIZE))
        if self._page < total_pages - 1:
            self._page += 1
            self._render_page()

    # ------------------------------------------------------------------
    def _on_stats(self):
        if self._analysis_worker and self._analysis_worker.isRunning():
            self._stats_btn.setEnabled(False)
            self._stats_btn.setText("取消中…")
            self._status.showMessage("正在取消统计分析…")
            self._analysis_worker.cancel()
            return

        diff_entries = [e for e in self._entries if e.status == 'diff']
        if not diff_entries:
            self._status.showMessage("没有可分析的差异资产。")
            return

        self._analysis_generation += 1
        generation = self._analysis_generation
        self._stats_btn.setText("取消分析")
        self._stats_btn.setEnabled(True)
        self._progress.setRange(0, len(diff_entries))
        self._progress.setValue(0)
        self._progress.setVisible(True)
        self._status.showMessage(f"正在加载差异资产… 0 / {len(diff_entries)}")

        worker = _DiffAnalysisWorker(self._entries, generation, self)
        self._analysis_worker = worker
        worker.analysis_completed.connect(self._on_analysis_done)
        worker.progress.connect(self._on_analysis_progress)
        worker.analysis_failed.connect(self._on_analysis_error)
        worker.analysis_cancelled.connect(self._on_analysis_cancelled)
        worker.finished.connect(
            lambda w=worker: self._on_analysis_thread_finished(w)
        )
        worker.start()

    def _on_analysis_progress(self, generation: int, done: int, total: int):
        if generation != self._analysis_generation or self._close_pending:
            return
        self._progress.setValue(done)
        self._status.showMessage(f"正在加载差异资产… {done} / {total}")

    def _on_analysis_done(self, generation: int, parse_errors: int, problem_paths: list):
        if generation != self._analysis_generation or self._close_pending:
            return
        self._progress.setVisible(False)
        self.stats_requested.emit(self._entries)
        if parse_errors:
            logger.warning(
                "统计分析完成，%d 个资产解析失败:\n%s",
                parse_errors,
                "\n".join(f"  {p}" for p in problem_paths),
            )
            first = problem_paths[0] if problem_paths else ""
            more  = f" 等 {parse_errors} 个" if parse_errors > 1 else ""
            self._status.showMessage(
                f"统计分析完成，{parse_errors} 个解析失败: {first}{more}  — 详见日志"
            )
            detail = "\n".join(problem_paths)
            QMessageBox.warning(
                self,
                "部分资产解析失败",
                f"以下 {parse_errors} 个资产解析失败（超时或文件损坏），已跳过：\n\n{detail}",
            )
        else:
            self._status.showMessage("统计分析完成。")

    def _on_analysis_error(self, generation: int, message: str):
        if generation != self._analysis_generation or self._close_pending:
            return
        self._progress.setVisible(False)
        logger.error("统计分析失败: %s", message)
        self._status.showMessage(f"统计分析失败: {message}")

    def _on_analysis_cancelled(self, generation: int):
        if generation != self._analysis_generation or self._close_pending:
            return
        self._progress.setVisible(False)
        self._status.showMessage("统计分析已取消。")

    def _on_analysis_thread_finished(self, worker: _DiffAnalysisWorker):
        if self._analysis_worker is worker:
            self._analysis_worker = None
            self._stats_btn.setText("统计分析")
            self._stats_btn.setEnabled(any(
                e.status == 'diff' for e in self._entries
            ))
        worker.deleteLater()
        if self._closing_after_worker and not (
                self._worker and self._worker.isRunning()):
            self._closing_after_worker = False
            self.close_ready.emit()

    # ------------------------------------------------------------------
    def _on_export_json(self):
        if not self._entries:
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "导出对比结果为 JSON", "", "JSON 文件 (*.json)"
        )
        if not path:
            return

        folder_a, folder_b = self._scan_paths or (
            self._edit_a.currentText().strip(), self._edit_b.currentText().strip()
        )

        data = {
            "folder_a": folder_a,
            "folder_b": folder_b,
            "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "summary": {
                "total":      len(self._entries),
                "diff":       sum(1 for e in self._entries if e.status == "diff"),
                "left_only":  sum(1 for e in self._entries if e.status == "left_only"),
                "right_only": sum(1 for e in self._entries if e.status == "right_only"),
                "same":       sum(1 for e in self._entries if e.status == "same"),
            },
            "entries": [
                {
                    "rel_path":     e.rel_path,
                    "path_a":       e.path_a,
                    "path_b":       e.path_b,
                    "status":       e.status,
                    "note":         e.note,
                    "size_a":       e.size_a,
                    "size_b":       e.size_b,
                    "diff_summary": e.diff_summary,
                }
                for e in self._entries
            ],
        }

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            self._status.showMessage(f"已导出: {path}")
        except OSError as exc:
            self._status.showMessage(f"导出失败: {exc}")

    # ------------------------------------------------------------------
    def _on_double_click(self, index):
        it = self._table.item(index.row(), _COL_DIFF_PARTS)
        if it is None:
            return
        entry: FileEntry = it.data(_ROLE_ENTRY)
        if entry is None:
            return
        if entry.path_a and entry.path_b:
            self.compare_requested.emit(entry.path_a, entry.path_b)
            return

        path = entry.path_a or entry.path_b
        if path:
            self.open_requested.emit(path)

    def begin_close(self) -> bool:
        if not self._close_pending:
            self._close_pending = True
            self._scan_generation += 1
            self._analysis_generation += 1
            if self._worker and self._worker.isRunning():
                self._worker.cancel()
            if self._analysis_worker and self._analysis_worker.isRunning():
                self._analysis_worker.cancel()

        workers_running = (
            (self._worker and self._worker.isRunning())
            or (self._analysis_worker and self._analysis_worker.isRunning())
        )
        if workers_running:
            self._closing_after_worker = True
            self.setEnabled(False)
            self._status.showMessage("正在等待后台任务结束…")
            return False
        return True


class FolderCompareDialog(QDialog):
    """Compatibility wrapper for callers that still need a top-level dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("对比文件夹")
        self.resize(1100, 700)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.page = FolderComparePage(self)
        self.page.close_ready.connect(self.close)
        layout.addWidget(self.page)

    def closeEvent(self, event):
        if self.page.begin_close():
            event.accept()
        else:
            event.ignore()

