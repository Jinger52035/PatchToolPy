"""
gui/folder_compare_dialog.py

Compare two directories of .uasset / .umap files.

Layout:
  ┌───────────────────────────────────────────────────────────────────┐
  │ Left folder:  [path…]                              [Browse…]      │
  │ Right folder: [path…]                              [Browse…]      │
  │ [Scan ▶]  ░░░░░   [统计分析]                                      │
  │ [☐ 仅左侧] [☐ 仅右侧] [☐ 两侧差异] [☐ 相同] [☐ 仅显示差异]      │
  ├───────────────────────────────────────────────────────────────────┤
  │ Relative Path          │ Status    │ Detail        │ Left │ Right │
  └───────────────────────────────────────────────────────────────────┘

Double-click a DIFF / Same row → opens CompareDialog for that pair.
"""

from __future__ import annotations

import os
import json
import hashlib
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Optional, List, Dict, Tuple, Callable

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLabel, QLineEdit, QCheckBox,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QFileDialog, QStatusBar, QProgressBar,
    QStyledItemDelegate,
)
from PyQt6.QtGui import QColor, QPainter, QBrush, QPen, QFont
from PyQt6.QtCore import Qt, QThread, pyqtSignal, pyqtSignal as Signal, QRect, QSize

from app.uasset.compare_dialog import CompareDialog, asset_diff_summary, diff_color
from app.theme import theme

# ── constants ─────────────────────────────────────────────────────────
ASSET_EXTS = {'.uasset', '.umap', '.ubulk', '.uptnl', '.ufont'}
_WORKERS   = min((os.cpu_count() or 4), 16)  # thread-pool size for MD5

_COL_PATH    = 0
_COL_STATUS  = 1
_COL_NOTE    = 2
_COL_SIZEA   = 3
_COL_SIZEB   = 4
_HEADERS     = ["相对路径", "状态", "文件差异", "左侧大小", "右侧大小"]

_ROLE_ENTRY = Qt.ItemDataRole.UserRole

STATUS_LABEL = {
    'diff':       '差异',
    'same':       '相同',
    'left_only':  '仅左侧',
    'right_only': '仅右侧',
}
def _status_color(status: str) -> Optional[QColor]:
    return {
        'diff': diff_color("diff"),
        'left_only': diff_color("only_a"),
        'right_only': diff_color("only_b"),
    }.get(status)


# Tag colours — main asset file vs sidecar files
def _tag_color(tag: str) -> QColor:
    token = {
        'uasset': 'series_3',
        'umap': 'series_3',
        'ubulk': 'series_1',
        'uptnl': 'series_1',
        'ufont': 'series_2',
        'uexp': 'series_4',
    }.get(tag, 'series_8')
    return theme.qcolor(token)
_TAG_PAD_X   = 6
_TAG_PAD_Y   = 2
_TAG_SPACING = 4
_TAG_RADIUS  = 3


class _TagDelegate(QStyledItemDelegate):
    """Render space-separated extension tags as coloured pill badges."""

    def paint(self, painter: QPainter, option, index):
        # Draw base (handles selection/hover background)
        super().paint(painter, option, index)

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        tags = [t for t in text.split() if t]
        if not tags:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        fm   = painter.fontMetrics()
        th   = fm.height()
        pill_h = th + _TAG_PAD_Y * 2
        y    = option.rect.top() + (option.rect.height() - pill_h) // 2
        x    = option.rect.left() + 4

        for tag in tags:
            color = _tag_color(tag)
            tw    = fm.horizontalAdvance(tag)
            pill_w = tw + _TAG_PAD_X * 2

            # pill background
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawRoundedRect(QRect(x, y, pill_w, pill_h),
                                    _TAG_RADIUS, _TAG_RADIUS)

            # tag text
            painter.setPen(QPen(theme.qcolor("text_on_accent")))
            painter.drawText(QRect(x + _TAG_PAD_X, y, tw, pill_h),
                             Qt.AlignmentFlag.AlignVCenter, tag)

            x += pill_w + _TAG_SPACING

        painter.restore()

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
    rel_path:     str
    path_a:       Optional[str]
    path_b:       Optional[str]
    status:       str    # 'diff' | 'same' | 'left_only' | 'right_only' | 'error'
    note:         str    # which file parts differ ("uasset + uexp differs")
    size_a:       int
    size_b:       int
    diff_summary: str    # one-line field-level diff summary (filled after parse)


# ── scan helpers ──────────────────────────────────────────────────────

def _collect(folder: str, recursive: bool) -> Dict[str, str]:
    """Return {norm_rel_path → abs_path} for all asset files."""
    result: Dict[str, str] = {}
    folder = os.path.normpath(folder)
    if recursive:
        for root, _dirs, files in os.walk(folder):
            for fn in files:
                if os.path.splitext(fn)[1].lower() in ASSET_EXTS:
                    abs_p = os.path.join(root, fn)
                    key   = os.path.relpath(abs_p, folder).lower()
                    result[key] = abs_p
    else:
        try:
            for fn in os.listdir(folder):
                abs_p = os.path.join(folder, fn)
                if os.path.isfile(abs_p) and os.path.splitext(fn)[1].lower() in ASSET_EXTS:
                    result[fn.lower()] = abs_p
        except OSError:
            pass
    return result



def _md5(path: Optional[str]) -> str:
    """Return hex MD5 of a file, streamed in 64 KB chunks."""
    h = hashlib.md5()
    if not path or not os.path.isfile(path):
        return ''
    try:
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 16), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ''


def _compare_pair(abs_a: str, abs_b: str) -> Tuple[str, str]:
    """Compare main file + sidecar files via MD5.

    Returns (status, note) where note is a space-separated list of
    extension tags that differ, e.g. 'uasset uexp'.
    """
    base_a = os.path.splitext(abs_a)[0]
    base_b = os.path.splitext(abs_b)[0]
    main_ext = os.path.splitext(abs_a)[1].lstrip('.')

    # Always check the main file, plus known sidecars
    sidecars = ['.uexp', '.ubulk', '.uptnl']

    diff_tags = []

    def _files_differ(pa: str, pb: str) -> bool:
        """Return True if the two files differ (fast size check first, then MD5)."""
        try:
            if os.path.getsize(pa) != os.path.getsize(pb):
                return True
        except OSError:
            return True
        return _md5(pa) != _md5(pb)

    # Main file
    if _files_differ(abs_a, abs_b):
        diff_tags.append(main_ext)

    # Sidecars — only if at least one side has the file
    for sc in sidecars:
        pa = base_a + sc
        pb = base_b + sc
        exists_a = os.path.isfile(pa)
        exists_b = os.path.isfile(pb)
        if not exists_a and not exists_b:
            continue
        if _files_differ(pa, pb) if (exists_a and exists_b) else True:
            diff_tags.append(sc.lstrip('.'))

    if not diff_tags:
        return 'same', ''
    return 'diff', ' '.join(diff_tags)


def _scan(folder_a: str, folder_b: str, recursive: bool,
          progress_cb: Optional[Callable[[int, int], None]] = None) -> List[FileEntry]:
    """Scan and compare two folders."""
    map_a = _collect(folder_a, recursive)
    map_b = _collect(folder_b, recursive)

    all_keys = sorted(set(map_a) | set(map_b))
    total    = len(all_keys)

    entries: List[Optional[FileEntry]] = [None] * total

    def _process(i: int, key: str) -> None:
        abs_a = map_a.get(key)
        abs_b = map_b.get(key)

        try:
            if abs_a and abs_b:
                status, note = _compare_pair(abs_a, abs_b)
                size_a = os.path.getsize(abs_a)
                size_b = os.path.getsize(abs_b)
            elif abs_a:
                status, note = 'left_only', ''
                size_a, size_b = os.path.getsize(abs_a), 0
            else:
                status, note = 'right_only', ''
                size_a, size_b = 0, os.path.getsize(abs_b)
        except OSError as exc:
            status, note = 'error', str(exc)
            size_a = size_b = 0

        # Field-level diff summary — only for pairs that actually differ
        diff_summary = ''
        if status == 'diff' and abs_a and abs_b:
            try:
                from app.uasset.uasset_parser import UAssetParser
                pa = UAssetParser(abs_a)
                pb = UAssetParser(abs_b)
                sections = asset_diff_summary(pa, pb)
                parts = []
                for sec, cnt, detail in sections:
                    parts.append(f"{sec} ({cnt}: {detail})" if detail else f"{sec} ({cnt})")
                diff_summary = "  |  ".join(parts) if parts else "(binary only)"
            except Exception:
                diff_summary = "(parse error)"

        rel = os.path.relpath(abs_a or abs_b,
                               folder_a if abs_a else folder_b)
        entries[i] = FileEntry(rel, abs_a, abs_b, status, note,
                                size_a, size_b, diff_summary)

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        futures = {pool.submit(_process, i, key): i
                   for i, key in enumerate(all_keys)}
        done = 0
        for fut in as_completed(futures):
            fut.result()
            done += 1
            if progress_cb:
                progress_cb(done, total)

    return [e for e in entries if e is not None]


def _fmt_size(n: int) -> str:
    if n == 0:
        return '—'
    if n < 1024:
        return f'{n} B'
    if n < 1024 * 1024:
        return f'{n / 1024:.1f} KB'
    return f'{n / 1024 / 1024:.2f} MB'


# ── worker thread ─────────────────────────────────────────────────────

class _ScanWorker(QThread):
    finished = pyqtSignal(list)
    progress = pyqtSignal(int, int)   # (done, total)
    error    = pyqtSignal(str)

    def __init__(self, folder_a, folder_b, recursive, parent=None):
        super().__init__(parent)
        self._a, self._b, self._rec = folder_a, folder_b, recursive

    def run(self):
        try:
            entries = _scan(
                self._a, self._b, self._rec,
                progress_cb=lambda done, total: self.progress.emit(done, total),
            )
            self.finished.emit(entries)
        except Exception as exc:
            self.error.emit(str(exc))


# ── dialog ────────────────────────────────────────────────────────────

class FolderCompareDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("对比文件夹")
        self.resize(1100, 700)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowCloseButtonHint |
            Qt.WindowType.WindowMinMaxButtonsHint
        )
        self._entries: List[FileEntry] = []
        self._worker:  Optional[_ScanWorker] = None
        self._build_ui()
        theme.theme_changed.connect(self._retheme)

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # folder pickers
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)

        self._edit_a = QLineEdit()
        self._edit_a.setPlaceholderText("左侧文件夹路径…")
        btn_a = QPushButton("浏览…")
        btn_a.clicked.connect(lambda: self._browse('a'))

        self._edit_b = QLineEdit()
        self._edit_b.setPlaceholderText("右侧文件夹路径…")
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

        self._scan_btn = QPushButton("扫描 ▶")
        self._scan_btn.setProperty("uiRole", "primary")
        self._scan_btn.setFixedWidth(90)
        self._scan_btn.clicked.connect(self._on_scan)

        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setVisible(False)
        self._progress.setFixedHeight(16)
        self._progress.setFixedWidth(120)

        self._stats_btn = QPushButton("统计分析 📊")
        self._stats_btn.setFixedWidth(110)
        self._stats_btn.setEnabled(False)
        self._stats_btn.clicked.connect(self._on_stats)

        self._export_btn = QPushButton("导出 JSON ↓")
        self._export_btn.setFixedWidth(110)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_json)

        action_row.addWidget(self._scan_btn)
        action_row.addWidget(self._progress)
        action_row.addSpacing(16)
        action_row.addWidget(self._stats_btn)
        action_row.addSpacing(6)
        action_row.addWidget(self._export_btn)
        action_row.addStretch()
        root.addLayout(action_row)

        # ── filter row: per-status checkboxes ─────────────────────────
        # Each checkbox shows/hides a specific status category.
        # "仅左侧" and "仅右侧" are independent; "两侧差异" = diff;
        # "相同" shows same-on-both-sides files.
        filter_row = QHBoxLayout()
        filter_row.setSpacing(12)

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
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(40)
        hh.resizeSection(_COL_PATH,   360)
        hh.resizeSection(_COL_STATUS,  60)
        hh.resizeSection(_COL_NOTE,   140)
        hh.resizeSection(_COL_SIZEA,   70)
        hh.resizeSection(_COL_SIZEB,   70)
        self._table.verticalHeader().setDefaultSectionSize(26)
        self._table.setItemDelegateForColumn(_COL_NOTE, _TagDelegate(self._table))
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(False)
        self._table.doubleClicked.connect(self._on_double_click)
        root.addWidget(self._table, 1)

        # status bar
        self._status = QStatusBar()
        self._status.setSizeGripEnabled(False)
        root.addWidget(self._status)

    # ------------------------------------------------------------------
    def _retheme(self, _name: str = ""):
        vertical = self._table.verticalScrollBar().value()
        current_row = self._table.currentRow()
        if self._entries:
            self._populate()
            if 0 <= current_row < self._table.rowCount():
                self._table.selectRow(current_row)
            self._table.verticalScrollBar().setValue(vertical)
        else:
            self._table.viewport().update()

    def _browse(self, side: str):
        folder = QFileDialog.getExistingDirectory(
            self,
            f"选择{'左侧' if side == 'a' else '右侧'}文件夹",
        )
        if folder:
            (self._edit_a if side == 'a' else self._edit_b).setText(folder)

    # ------------------------------------------------------------------
    def _on_scan(self):
        folder_a = self._edit_a.text().strip()
        folder_b = self._edit_b.text().strip()
        if not os.path.isdir(folder_a):
            self._status.showMessage("左侧文件夹路径无效。")
            return
        if not os.path.isdir(folder_b):
            self._status.showMessage("右侧文件夹路径无效。")
            return
        if self._worker and self._worker.isRunning():
            return

        self._scan_btn.setEnabled(False)
        self._progress.setRange(0, 0)
        self._progress.setValue(0)
        self._progress.setVisible(True)
        self._table.setRowCount(0)
        self._status.showMessage("扫描中…")

        self._worker = _ScanWorker(
            folder_a, folder_b, True, self)
        self._worker.finished.connect(self._on_scan_done)
        self._worker.progress.connect(self._on_progress)
        self._worker.error.connect(self._on_scan_error)
        self._worker.start()

    def _on_scan_done(self, entries: List[FileEntry]):
        self._entries = entries
        self._scan_btn.setEnabled(True)
        self._progress.setVisible(False)
        self._stats_btn.setEnabled(bool(entries))
        self._export_btn.setEnabled(bool(entries))
        self._populate()

    def _on_scan_error(self, msg: str):
        self._scan_btn.setEnabled(True)
        self._progress.setVisible(False)
        self._status.showMessage(f"错误: {msg}")

    def _on_progress(self, done: int, total: int):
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

    def _populate(self):
        visible = self._visible_statuses()
        show = [e for e in self._entries if e.status in visible]

        self._table.setUpdatesEnabled(False)
        self._table.setRowCount(len(show))
        try:
            for row, e in enumerate(show):
                color = _status_color(e.status)

                def _cell(text: str, c=color) -> QTableWidgetItem:
                    it = QTableWidgetItem(text)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if c:
                        it.setBackground(c)
                    return it

                it_path = _cell(e.rel_path)
                it_path.setData(_ROLE_ENTRY, e)
                self._table.setItem(row, _COL_PATH,   it_path)
                self._table.setItem(row, _COL_STATUS, _cell(STATUS_LABEL[e.status]))
                self._table.setItem(row, _COL_NOTE,   _cell(e.note))
                self._table.setItem(row, _COL_SIZEA,  _cell(_fmt_size(e.size_a)))
                self._table.setItem(row, _COL_SIZEB,  _cell(_fmt_size(e.size_b)))
        finally:
            self._table.setUpdatesEnabled(True)

        total  = len(self._entries)
        diffs  = sum(1 for e in self._entries if e.status == 'diff')
        l_only = sum(1 for e in self._entries if e.status == 'left_only')
        r_only = sum(1 for e in self._entries if e.status == 'right_only')
        same   = total - diffs - l_only - r_only
        hint   = "  — 双击以打开对比视图" if (diffs + same) > 0 else ""
        self._status.showMessage(
            f"总计: {total}  |  差异: {diffs}  |  "
            f"仅左侧: {l_only}  |  仅右侧: {r_only}  |  相同: {same}{hint}"
        )

    def _apply_filter(self):
        if self._entries:
            self._populate()

    # ------------------------------------------------------------------
    def _on_stats(self):
        from app.uasset.diff_stats_dialog import DiffStatsDialog
        dlg = DiffStatsDialog(self._entries, self)
        dlg.show()

    # ------------------------------------------------------------------
    def _on_export_json(self):
        if not self._entries:
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "导出对比结果为 JSON", "", "JSON 文件 (*.json)"
        )
        if not path:
            return

        folder_a = self._edit_a.text().strip()
        folder_b = self._edit_b.text().strip()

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
        it = self._table.item(index.row(), _COL_PATH)
        if it is None:
            return
        entry: FileEntry = it.data(_ROLE_ENTRY)
        if entry is None or entry.path_a is None or entry.path_b is None:
            self._status.showMessage(
                "该文件仅存在于一侧 — 请在主窗口中打开以查看。")
            return

        from app.uasset.uasset_parser import UAssetParser
        try:
            pa = UAssetParser(entry.path_a)
        except Exception as exc:
            self._status.showMessage(f"无法加载左侧: {exc}")
            return
        try:
            pb = UAssetParser(entry.path_b)
        except Exception as exc:
            self._status.showMessage(f"无法加载右侧: {exc}")
            return

        dlg = CompareDialog(self)
        dlg.load_pair(entry.path_a, pa, entry.path_b, pb)
        dlg.show()

