import difflib
import hashlib
import os
from dataclasses import dataclass, field

from PyQt6.QtCore import Qt, QRect, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..i18n import i18n, tr
from ..theme import theme


# -- File utilities -------------------------------------------------------

def _is_binary(filepath: str) -> bool:
    try:
        with open(filepath, "rb") as f:
            return b"\x00" in f.read(8192)
    except OSError:
        return False


def _read_lines(filepath: str) -> list[str] | None:
    if not os.path.isfile(filepath):
        return None
    if _is_binary(filepath):
        return None
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            return f.readlines()
    except OSError:
        return None


def _file_md5(filepath: str) -> str:
    if not os.path.isfile(filepath):
        return ""
    h = hashlib.md5()
    try:
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def _file_size_str(filepath: str) -> str:
    if not os.path.isfile(filepath):
        return ""
    try:
        size = os.path.getsize(filepath)
    except OSError:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _read_bytes(filepath: str, limit: int) -> bytes:
    if not os.path.isfile(filepath):
        return b""
    try:
        with open(filepath, "rb") as f:
            return f.read(limit)
    except OSError:
        return b""


def _find_first_diff(a: bytes, b: bytes) -> int:
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n if len(a) != len(b) else -1


# -- Hex formatting -------------------------------------------------------

HEX_BYTES_PER_LINE = 16
HEX_MAX_BYTES = 64 * 1024


def _format_hex_columns(data: bytes):
    offsets, hexes, asciis = [], [], []
    for off in range(0, len(data), HEX_BYTES_PER_LINE):
        chunk = data[off:off + HEX_BYTES_PER_LINE]
        offsets.append(f"{off:08X}")
        hexes.append(" ".join(f"{b:02X}" for b in chunk).ljust(HEX_BYTES_PER_LINE * 3 - 1))
        asciis.append("".join(chr(b) if 32 <= b < 127 else "\u00B7" for b in chunk))
    return offsets, hexes, asciis


# -- Word-level inline diff -----------------------------------------------

def _inline_diff_ranges(old: str, new: str):
    sm = difflib.SequenceMatcher(None, old, new)
    old_r, new_r = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("replace", "delete"):
            old_r.append((i1, i2 - i1))
        if tag in ("replace", "insert"):
            new_r.append((j1, j2 - j1))
    return old_r, new_r


# -- Line metadata --------------------------------------------------------

@dataclass
class LineMeta:
    kind: str  # "equal", "del", "add", "empty"
    word_ranges: list[tuple[int, int]] = field(default_factory=list)


# -- Diff computation (shared for split & unified) ------------------------

def _compute_diff(left_lines, right_lines):
    """Return (split_data, unified_data) tuples."""
    # Split: left_display, right_display, left_nums, right_nums, left_metas, right_metas
    s_ld, s_rd, s_ln, s_rn, s_lm, s_rm = [], [], [], [], [], []
    # Unified: display, left_nums, right_nums, metas
    u_d, u_ln, u_rn, u_m = [], [], [], []

    matcher = difflib.SequenceMatcher(None, left_lines, right_lines)
    lno = rno = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                lno += 1; rno += 1
                lt = left_lines[i1 + k].rstrip("\n\r")
                rt = right_lines[j1 + k].rstrip("\n\r")
                sl, sr = str(lno), str(rno)
                # split
                s_ld.append(lt + "\n"); s_rd.append(rt + "\n")
                s_ln.append(sl); s_rn.append(sr)
                s_lm.append(LineMeta("equal")); s_rm.append(LineMeta("equal"))
                # unified
                u_d.append(lt + "\n"); u_ln.append(sl); u_rn.append(sr)
                u_m.append(LineMeta("equal"))

        elif tag == "replace":
            lc, rc = i2 - i1, j2 - j1
            paired = min(lc, rc)
            for k in range(paired):
                lno += 1; rno += 1
                old = left_lines[i1 + k].rstrip("\n\r")
                new = right_lines[j1 + k].rstrip("\n\r")
                old_r, new_r = _inline_diff_ranges(old, new)
                sl, sr = str(lno), str(rno)
                # split (paired on same row)
                s_ld.append(old + "\n"); s_rd.append(new + "\n")
                s_ln.append(sl); s_rn.append(sr)
                s_lm.append(LineMeta("del", old_r)); s_rm.append(LineMeta("add", new_r))
                # unified (del then add)
                u_d.append(old + "\n"); u_ln.append(sl); u_rn.append("")
                u_m.append(LineMeta("del", old_r))
                u_d.append(new + "\n"); u_ln.append(""); u_rn.append(sr)
                u_m.append(LineMeta("add", new_r))

            for k in range(paired, lc):
                lno += 1
                lt = left_lines[i1 + k].rstrip("\n\r")
                sl = str(lno)
                s_ld.append(lt + "\n"); s_rd.append("\n")
                s_ln.append(sl); s_rn.append("")
                s_lm.append(LineMeta("del")); s_rm.append(LineMeta("empty"))
                u_d.append(lt + "\n"); u_ln.append(sl); u_rn.append("")
                u_m.append(LineMeta("del"))

            for k in range(paired, rc):
                rno += 1
                rt = right_lines[j1 + k].rstrip("\n\r")
                sr = str(rno)
                s_ld.append("\n"); s_rd.append(rt + "\n")
                s_ln.append(""); s_rn.append(sr)
                s_lm.append(LineMeta("empty")); s_rm.append(LineMeta("add"))
                u_d.append(rt + "\n"); u_ln.append(""); u_rn.append(sr)
                u_m.append(LineMeta("add"))

        elif tag == "delete":
            for k in range(i2 - i1):
                lno += 1
                lt = left_lines[i1 + k].rstrip("\n\r")
                sl = str(lno)
                s_ld.append(lt + "\n"); s_rd.append("\n")
                s_ln.append(sl); s_rn.append("")
                s_lm.append(LineMeta("del")); s_rm.append(LineMeta("empty"))
                u_d.append(lt + "\n"); u_ln.append(sl); u_rn.append("")
                u_m.append(LineMeta("del"))

        elif tag == "insert":
            for k in range(j2 - j1):
                rno += 1
                rt = right_lines[j1 + k].rstrip("\n\r")
                sr = str(rno)
                s_ld.append("\n"); s_rd.append(rt + "\n")
                s_ln.append(""); s_rn.append(sr)
                s_lm.append(LineMeta("empty")); s_rm.append(LineMeta("add"))
                u_d.append(rt + "\n"); u_ln.append(""); u_rn.append(sr)
                u_m.append(LineMeta("add"))

    return (s_ld, s_rd, s_ln, s_rn, s_lm, s_rm), (u_d, u_ln, u_rn, u_m)


# -- Full-width line backgrounds via QTextBlockFormat ---------------------

def _apply_block_backgrounds(editor: QPlainTextEdit, metas: list[LineMeta]):
    """Apply the current theme's full-width background to every diff line."""
    doc = editor.document()
    cursor = QTextCursor(doc)
    bg = {
        "del": theme.qcolor("diff_del_bg"),
        "add": theme.qcolor("diff_add_bg"),
        "empty": theme.qcolor("diff_empty_bg"),
    }
    cursor.beginEditBlock()
    block = doc.begin()
    while block.isValid():
        cursor.setPosition(block.position())
        fmt = cursor.blockFormat()
        fmt.clearBackground()
        idx = block.blockNumber()
        if idx < len(metas) and metas[idx].kind in bg:
            fmt.setBackground(bg[metas[idx].kind])
        cursor.setBlockFormat(fmt)
        block = block.next()
    cursor.endEditBlock()


# -- Highlighters ---------------------------------------------------------

class WordHighlighter(QSyntaxHighlighter):
    """Character-level diff highlights (word ranges only).

    Full-line backgrounds are handled by QTextBlockFormat, not here."""

    def __init__(self, parent: QTextDocument, metas: list[LineMeta]):
        super().__init__(parent)
        self._metas = metas
        self._fmt_del = QTextCharFormat()
        self._fmt_add = QTextCharFormat()
        self.retheme()

    def retheme(self):
        self._fmt_del.setBackground(theme.qcolor("diff_del_word"))
        self._fmt_del.setForeground(theme.qcolor("text_1"))
        self._fmt_del.setFontWeight(QFont.Weight.Bold)
        self._fmt_add.setBackground(theme.qcolor("diff_add_word"))
        self._fmt_add.setForeground(theme.qcolor("text_1"))
        self._fmt_add.setFontWeight(QFont.Weight.Bold)
        self.rehighlight()

    def highlightBlock(self, text):
        idx = self.currentBlock().blockNumber()
        if idx >= len(self._metas):
            return
        meta = self._metas[idx]
        if not meta.word_ranges:
            return
        fmt = self._fmt_del if meta.kind == "del" else self._fmt_add
        for start, length in meta.word_ranges:
            self.setFormat(start, length, fmt)


class HexLineHighlighter(QSyntaxHighlighter):
    def __init__(self, parent: QTextDocument, diff_offsets: set[int], line_offsets: list[int]):
        super().__init__(parent)
        self._diff_offsets = diff_offsets
        self._line_offsets = line_offsets
        self._fmt = QTextCharFormat()
        self.retheme()

    def retheme(self):
        self._fmt.setBackground(theme.qcolor("diff_del_bg"))
        self._fmt.setForeground(theme.qcolor("diff_byte"))
        self.rehighlight()

    def highlightBlock(self, text):
        bn = self.currentBlock().blockNumber()
        if bn >= len(self._line_offsets):
            return
        row_off = self._line_offsets[bn]
        for i in range(HEX_BYTES_PER_LINE):
            if (row_off + i) in self._diff_offsets:
                self.setFormat(0, len(text), self._fmt)
                return


# -- Constants ------------------------------------------------------------

_MONO_FAMILY = "Cascadia Code"


# -- Line number areas ----------------------------------------------------

class _LineNumberArea(QWidget):
    """Single-column line numbers with per-line background tint."""

    def __init__(self, editor: QPlainTextEdit):
        super().__init__(editor)
        self._editor = editor
        self._numbers: list[str] = []
        self._metas: list[LineMeta] = []

    def set_data(self, numbers, metas=None):
        self._numbers = numbers
        if metas is not None:
            self._metas = metas
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(event.rect(), QColor(theme.c("bg_surface")))

        block = self._editor.firstVisibleBlock()
        top = round(self._editor.blockBoundingGeometry(block)
                    .translated(self._editor.contentOffset()).top())
        bottom = top + round(self._editor.blockBoundingRect(block).height())

        colors = {
            "del":   (QColor(theme.c("diff_del_bg")), QColor(theme.c("red"))),
            "add":   (QColor(theme.c("diff_add_bg")), QColor(theme.c("green"))),
            "empty": (QColor(theme.c("diff_empty_bg")), QColor(theme.c("text_3"))),
        }
        fg_normal = QColor(theme.c("text_3"))

        font = QFont(_MONO_FAMILY, 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        p.setFont(font)

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                idx = block.blockNumber()
                num = self._numbers[idx] if idx < len(self._numbers) else ""
                meta = self._metas[idx] if idx < len(self._metas) else None
                rect = QRect(0, top, self.width(), bottom - top)

                if meta and meta.kind in colors:
                    bg, fg = colors[meta.kind]
                    p.fillRect(rect, bg)
                    p.setPen(fg)
                else:
                    p.setPen(fg_normal)

                p.drawText(rect.adjusted(0, 0, -4, 0),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           num)

            block = block.next()
            top = bottom
            bottom = top + round(self._editor.blockBoundingRect(block).height())

        p.end()


class _DualLineNumberArea(QWidget):
    """Two-column line numbers (left/right) for unified view."""

    def __init__(self, editor: QPlainTextEdit):
        super().__init__(editor)
        self._editor = editor
        self._left_nums: list[str] = []
        self._right_nums: list[str] = []
        self._metas: list[LineMeta] = []

    def set_data(self, left_nums, right_nums, metas=None):
        self._left_nums = left_nums
        self._right_nums = right_nums
        if metas is not None:
            self._metas = metas
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(event.rect(), QColor(theme.c("bg_surface")))

        block = self._editor.firstVisibleBlock()
        top = round(self._editor.blockBoundingGeometry(block)
                    .translated(self._editor.contentOffset()).top())
        bottom = top + round(self._editor.blockBoundingRect(block).height())

        colors = {
            "del": (QColor(theme.c("diff_del_bg")), QColor(theme.c("red"))),
            "add": (QColor(theme.c("diff_add_bg")), QColor(theme.c("green"))),
        }
        fg_normal = QColor(theme.c("text_3"))
        divider = QColor(theme.c("border"))
        half = self.width() // 2

        font = QFont(_MONO_FAMILY, 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        p.setFont(font)

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                idx = block.blockNumber()
                ln = self._left_nums[idx] if idx < len(self._left_nums) else ""
                rn = self._right_nums[idx] if idx < len(self._right_nums) else ""
                meta = self._metas[idx] if idx < len(self._metas) else None
                rect = QRect(0, top, self.width(), bottom - top)

                if meta and meta.kind in colors:
                    bg, fg = colors[meta.kind]
                    p.fillRect(rect, bg)
                    p.setPen(fg)
                else:
                    p.setPen(fg_normal)

                lr = QRect(0, top, half - 2, bottom - top)
                rr = QRect(half + 2, top, half - 2, bottom - top)
                p.drawText(lr, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, ln)
                p.drawText(rr, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, rn)

                # column divider
                p.setPen(divider)
                p.drawLine(half, top, half, bottom)

            block = block.next()
            top = bottom
            bottom = top + round(self._editor.blockBoundingRect(block).height())

        p.end()


# -- Editor widgets -------------------------------------------------------

class NumberedTextEdit(QWidget):
    """Single line-number column + text edit (for split-view panes)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._text_edit = QPlainTextEdit()
        self._text_edit.setReadOnly(True)
        self._text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono_font = QFont(_MONO_FAMILY, 10)
        mono_font.setStyleHint(QFont.StyleHint.Monospace)
        self._text_edit.setFont(mono_font)
        self._metas: list[LineMeta] = []

        self._line_area = _LineNumberArea(self._text_edit)
        self._line_area.setFixedWidth(55)

        lay.addWidget(self._line_area)
        lay.addWidget(self._text_edit, 1)

        self._text_edit.blockCountChanged.connect(lambda _=0: self._line_area.update())
        self._text_edit.updateRequest.connect(self._on_update)

    def _on_update(self, rect, dy):
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())

    @property
    def text_edit(self) -> QPlainTextEdit:
        return self._text_edit

    @property
    def document(self) -> QTextDocument:
        return self._text_edit.document()

    def set_content(self, lines, nums, metas=None):
        self._metas = metas or []
        self._text_edit.setPlainText("".join(lines))
        _apply_block_backgrounds(self._text_edit, self._metas)
        self._line_area.set_data(nums, self._metas)

    def retheme(self):
        _apply_block_backgrounds(self._text_edit, self._metas)
        self._line_area.update()
        self._text_edit.viewport().update()


class UnifiedTextEdit(QWidget):
    """Dual line-number columns + text edit (for unified view)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._text_edit = QPlainTextEdit()
        self._text_edit.setReadOnly(True)
        self._text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono_font = QFont(_MONO_FAMILY, 10)
        mono_font.setStyleHint(QFont.StyleHint.Monospace)
        self._text_edit.setFont(mono_font)
        self._metas: list[LineMeta] = []

        self._line_area = _DualLineNumberArea(self._text_edit)
        self._line_area.setFixedWidth(100)

        lay.addWidget(self._line_area)
        lay.addWidget(self._text_edit, 1)

        self._text_edit.blockCountChanged.connect(lambda _=0: self._line_area.update())
        self._text_edit.updateRequest.connect(self._on_update)

    def _on_update(self, rect, dy):
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())

    @property
    def text_edit(self) -> QPlainTextEdit:
        return self._text_edit

    @property
    def document(self) -> QTextDocument:
        return self._text_edit.document()

    def set_content(self, lines, left_nums, right_nums, metas=None):
        self._metas = metas or []
        self._text_edit.setPlainText("".join(lines))
        _apply_block_backgrounds(self._text_edit, self._metas)
        self._line_area.set_data(left_nums, right_nums, self._metas)

    def retheme(self):
        _apply_block_backgrounds(self._text_edit, self._metas)
        self._line_area.update()
        self._text_edit.viewport().update()


# -- View toggle (Split / Unified) ----------------------------------------

class _ViewToggle(QWidget):
    view_changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._btn_split = QPushButton(tr("diff_view_split"))
        self._btn_unified = QPushButton(tr("diff_view_unified"))
        self._btns = {"split": self._btn_split, "unified": self._btn_unified}

        for btn in self._btns.values():
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self._btn_split.setChecked(True)
        self._apply_styles()

        self._btn_split.clicked.connect(lambda: self._switch("split"))
        self._btn_unified.clicked.connect(lambda: self._switch("unified"))

        lay.addWidget(self._btn_split)
        lay.addWidget(self._btn_unified)

    def _switch(self, mode):
        for name, btn in self._btns.items():
            btn.setChecked(name == mode)
        self._apply_styles()
        self.view_changed.emit(mode)

    def _apply_styles(self):
        act = (f"background:{theme.c('accent')};color:{theme.c('text_on_accent')};"
               f"font-weight:bold;border:1px solid {theme.c('accent')};")
        inact = (f"background:{theme.c('bg_surface')};color:{theme.c('text_2')};"
                 f"border:1px solid {theme.c('border')};")
        hover = (f"QPushButton:hover{{background:{theme.c('bg_elevated')};"
                 f"color:{theme.c('text_1')};}}")
        base = "padding:4px 16px;font-size:12px;min-width:50px;"

        for name, btn in self._btns.items():
            is_active = btn.isChecked()
            style = act if is_active else inact
            if name == "split":
                radius = ("border-top-left-radius:6px;border-bottom-left-radius:6px;"
                          "border-top-right-radius:0;border-bottom-right-radius:0;")
            else:
                radius = ("border-top-right-radius:6px;border-bottom-right-radius:6px;"
                          "border-top-left-radius:0;border-bottom-left-radius:0;"
                          "border-left:none;")
            btn.setStyleSheet(
                f"QPushButton{{{style}{base}{radius}}}"
                + ("" if is_active else hover)
            )

    def retranslate(self):
        self._btn_split.setText(tr("diff_view_split"))
        self._btn_unified.setText(tr("diff_view_unified"))


# -- Main DiffViewer dialog -----------------------------------------------

class DiffViewer(QDialog):
    def __init__(self, left_path: str, right_path: str, rel_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("diff_title").format(rel_path))
        self.resize(1100, 750)
        self.setMinimumSize(700, 450)

        self._style_bindings: list[tuple[QWidget, object]] = []
        self._highlighters: list[WordHighlighter | HexLineHighlighter] = []
        self._retheme_editors: list[NumberedTextEdit | UnifiedTextEdit] = []
        self._rel_path = rel_path
        self._left_path = left_path
        self._right_path = right_path

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        left_exists = os.path.isfile(left_path)
        right_exists = os.path.isfile(right_path)
        is_binary = ((left_exists and _is_binary(left_path))
                     or (right_exists and _is_binary(right_path)))

        if is_binary:
            self._build_binary_view(layout, left_path, right_path,
                                    left_exists, right_exists)
        else:
            self._build_text_view(layout, left_path, right_path,
                                  left_exists, right_exists)

        i18n.language_changed.connect(self._retranslate)
        theme.theme_changed.connect(self._retheme)
        self._retheme()

    def _bind_style(self, widget, style_factory):
        self._style_bindings.append((widget, style_factory))

    def _retheme(self, _name=""):
        scroll_positions = []
        for editor in self.findChildren(QPlainTextEdit):
            scroll_positions.append((
                editor,
                editor.verticalScrollBar().value(),
                editor.horizontalScrollBar().value(),
            ))
        stack_index = self._stack.currentIndex() if hasattr(self, "_stack") else None

        for widget, style_factory in self._style_bindings:
            widget.setStyleSheet(style_factory())
        if hasattr(self, "_toggle"):
            self._toggle._apply_styles()
        for editor in self._retheme_editors:
            editor.retheme()
        for highlighter in self._highlighters:
            highlighter.retheme()
        self.update()

        if stack_index is not None:
            self._stack.setCurrentIndex(stack_index)
        for editor, vertical, horizontal in scroll_positions:
            editor.verticalScrollBar().setValue(vertical)
            editor.horizontalScrollBar().setValue(horizontal)

    # -- Binary view -------------------------------------------------------

    def _build_binary_view(self, layout, left_path, right_path,
                           left_exists, right_exists):
        info_frame = QWidget()
        info_frame.setProperty("uiRole", "panel")
        info_layout = QVBoxLayout(info_frame)
        info_layout.setContentsMargins(16, 12, 16, 12)
        info_layout.setSpacing(8)

        title = QLabel(f"\U0001F50D {tr('binary_file')} \u2014 {self._rel_path}")
        title.setProperty("uiRole", "title")
        info_layout.addWidget(title)

        left_md5 = _file_md5(left_path) if left_exists else ""
        right_md5 = _file_md5(right_path) if right_exists else ""

        md5_grid = QHBoxLayout()
        md5_grid.setSpacing(20)

        # Left
        lcol = QVBoxLayout(); lcol.setSpacing(2)
        lh = QLabel(f"\u25C0 {tr('left_file')}")
        self._bind_style(lh, lambda: f"font-weight:bold;color:{theme.c('red')};font-size:13px;")
        lcol.addWidget(lh)
        ls = QLabel(tr("file_size").format(
            _file_size_str(left_path) if left_exists else "-"))
        ls.setProperty("uiRole", "muted")
        lcol.addWidget(ls)
        lm = QLabel(f"{tr('md5_label')}: {left_md5 or '-'}")
        lm.setProperty("uiRole", "muted")
        lm.setFont(QFont(_MONO_FAMILY, 9))
        lm.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lcol.addWidget(lm)
        md5_grid.addLayout(lcol, 1)

        # Indicator
        rcol_i = QVBoxLayout()
        rcol_i.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if left_md5 and right_md5 and left_md5 == right_md5:
            ind = QLabel(f"\u2714 {tr('md5_match')}")
            self._bind_style(ind, lambda: (
                f"font-size:16px;font-weight:bold;color:{theme.c('green')};"
                f"background:{theme.c('diff_add_bg')};border:1px solid {theme.c('green')};"
                "border-radius:6px;padding:8px 16px;"))
        else:
            ind = QLabel(f"\u2716 {tr('md5_mismatch')}")
            self._bind_style(ind, lambda: (
                f"font-size:16px;font-weight:bold;color:{theme.c('red')};"
                f"background:{theme.c('diff_del_bg')};border:1px solid {theme.c('red')};"
                "border-radius:6px;padding:8px 16px;"))
        ind.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rcol_i.addWidget(ind)
        md5_grid.addLayout(rcol_i)

        # Right
        rcol = QVBoxLayout(); rcol.setSpacing(2)
        rh = QLabel(f"{tr('right_file')} \u25B6")
        self._bind_style(rh, lambda: f"font-weight:bold;color:{theme.c('green')};font-size:13px;")
        rh.setAlignment(Qt.AlignmentFlag.AlignRight)
        rcol.addWidget(rh)
        rs = QLabel(tr("file_size").format(
            _file_size_str(right_path) if right_exists else "-"))
        rs.setProperty("uiRole", "muted")
        rs.setAlignment(Qt.AlignmentFlag.AlignRight)
        rcol.addWidget(rs)
        rm = QLabel(f"{tr('md5_label')}: {right_md5 or '-'}")
        rm.setProperty("uiRole", "muted")
        rm.setFont(QFont(_MONO_FAMILY, 9))
        rm.setAlignment(Qt.AlignmentFlag.AlignRight)
        rm.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rcol.addWidget(rm)
        md5_grid.addLayout(rcol, 1)

        info_layout.addLayout(md5_grid)
        layout.addWidget(info_frame)

        # Hex
        ld = _read_bytes(left_path, HEX_MAX_BYTES) if left_exists else b""
        rd = _read_bytes(right_path, HEX_MAX_BYTES) if right_exists else b""
        diff_offsets = set()
        mx = max(len(ld), len(rd))
        for i in range(mx):
            if (ld[i] if i < len(ld) else -1) != (rd[i] if i < len(rd) else -1):
                diff_offsets.add(i)

        fd = _find_first_diff(ld, rd)
        if fd == -1:
            di = QLabel(f"\u2714 {tr('binary_identical')}")
            self._bind_style(di, lambda: (
                f"color:{theme.c('green')};font-weight:bold;font-size:12px;padding:4px;"))
        else:
            di = QLabel(f"\u26A0 {tr('binary_diff_at').format(fd)}  |  "
                        f"{tr('showing_hex').format(min(mx, HEX_MAX_BYTES))}")
            self._bind_style(di, lambda: (
                f"color:{theme.c('red')};font-weight:bold;font-size:12px;padding:4px;"))
        layout.addWidget(di)

        lo, lh2, la = _format_hex_columns(ld)
        ro, rh2, ra = _format_hex_columns(rd)
        loffs = list(range(0, len(ld), HEX_BYTES_PER_LINE))
        roffs = list(range(0, len(rd), HEX_BYTES_PER_LINE))

        hsplit = QSplitter(Qt.Orientation.Horizontal)

        def _hex_pane(label, color_role, offs, hexs, ascs, loff):
            pane = QWidget()
            pl = QVBoxLayout(pane); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(2)
            hdr = QLabel(label)
            self._bind_style(hdr, lambda role=color_role: (
                f"font-weight:bold;color:{theme.c(role)};font-size:12px;padding:2px 4px;"))
            pl.addWidget(hdr)
            cw = QWidget()
            cl = QHBoxLayout(cw); cl.setContentsMargins(0, 0, 0, 0); cl.setSpacing(0)
            mono_font = QFont(_MONO_FAMILY, 9)
            mono_font.setStyleHint(QFont.StyleHint.Monospace)

            oe = QPlainTextEdit(); oe.setReadOnly(True)
            oe.setPlainText("\n".join(offs)); oe.setFixedWidth(80)
            oe.setFont(mono_font)
            oe.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            oe.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            oe.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._bind_style(oe, lambda: (
                f"background:{theme.c('bg_surface')};color:{theme.c('text_3')};"
                f"border:1px solid {theme.c('border')};border-right:none;"))

            he = QPlainTextEdit(); he.setReadOnly(True)
            he.setPlainText("\n".join(hexs))
            he.setFont(mono_font)
            he.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            he.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._bind_style(he, lambda: (
                f"background:{theme.c('bg_input')};color:{theme.c('hex_default')};"
                f"border:1px solid {theme.c('border')};border-left:none;border-right:none;"))
            hex_highlighter = HexLineHighlighter(he.document(), diff_offsets, loff)
            self._highlighters.append(hex_highlighter)

            ae = QPlainTextEdit(); ae.setReadOnly(True)
            ae.setPlainText("\n".join(ascs)); ae.setFixedWidth(155)
            ae.setFont(mono_font)
            ae.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            ae.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            ae.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._bind_style(ae, lambda: (
                f"background:{theme.c('bg_surface')};color:{theme.c('text_2')};"
                f"border:1px solid {theme.c('border')};border-left:none;"))
            ascii_highlighter = HexLineHighlighter(ae.document(), diff_offsets, loff)
            self._highlighters.append(ascii_highlighter)

            he.verticalScrollBar().valueChanged.connect(oe.verticalScrollBar().setValue)
            he.verticalScrollBar().valueChanged.connect(ae.verticalScrollBar().setValue)
            oe.verticalScrollBar().valueChanged.connect(he.verticalScrollBar().setValue)
            ae.verticalScrollBar().valueChanged.connect(he.verticalScrollBar().setValue)

            cl.addWidget(oe); cl.addWidget(he, 1); cl.addWidget(ae)
            pl.addWidget(cw, 1)
            return pane, he

        lp, lhs = _hex_pane(f"\u25C0 {tr('left_file')}", "red",
                            lo, lh2, la, loffs)
        rp, rhs = _hex_pane(f"{tr('right_file')} \u25B6", "green",
                            ro, rh2, ra, roffs)
        lhs.verticalScrollBar().valueChanged.connect(rhs.verticalScrollBar().setValue)
        rhs.verticalScrollBar().valueChanged.connect(lhs.verticalScrollBar().setValue)
        hsplit.addWidget(lp); hsplit.addWidget(rp)
        hsplit.setSizes([550, 550])
        layout.addWidget(hsplit, 1)

    # -- Text view with split / unified toggle -----------------------------

    def _build_text_view(self, layout, left_path, right_path,
                         left_exists, right_exists):
        # ---- Header row: left label | toggle | right label ----
        header = QHBoxLayout()
        self._left_label = QLabel(f"\u25C0 {tr('left_file')}: {left_path}")
        self._bind_style(self._left_label, lambda: (
            f"color:{theme.c('red')};font-weight:bold;font-size:12px;"))
        self._left_label.setWordWrap(True)
        self._right_label = QLabel(f"{tr('right_file')}: {right_path} \u25B6")
        self._bind_style(self._right_label, lambda: (
            f"color:{theme.c('green')};font-weight:bold;font-size:12px;"))
        self._right_label.setWordWrap(True)

        self._toggle = _ViewToggle()

        header.addWidget(self._left_label, 1)
        header.addWidget(self._toggle)
        header.addWidget(self._right_label, 1)
        layout.addLayout(header)

        # ---- Read files ----
        left_lines = (_read_lines(left_path) if left_exists else []) or []
        right_lines = (_read_lines(right_path) if right_exists else []) or []

        # ---- Compute diff data ----
        split_data, unified_data = _compute_diff(left_lines, right_lines)
        s_ld, s_rd, s_ln, s_rn, s_lm, s_rm = split_data
        u_d, u_ln, u_rn, u_m = unified_data

        # ---- Stacked widget ----
        self._stack = QStackedWidget()
        layout.addWidget(self._stack, 1)

        # ---- Split view (index 0) ----
        split_w = QWidget()
        split_lay = QVBoxLayout(split_w)
        split_lay.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self._left_edit = NumberedTextEdit()
        self._right_edit = NumberedTextEdit()
        self._left_edit.set_content(s_ld, s_ln, s_lm)
        self._right_edit.set_content(s_rd, s_rn, s_rm)

        self._highlighters.extend([
            WordHighlighter(self._left_edit.document, s_lm),
            WordHighlighter(self._right_edit.document, s_rm),
        ])
        self._retheme_editors.extend([self._left_edit, self._right_edit])

        # sync scrolling (vertical + horizontal)
        lv = self._left_edit.text_edit.verticalScrollBar()
        rv = self._right_edit.text_edit.verticalScrollBar()
        lh = self._left_edit.text_edit.horizontalScrollBar()
        rh = self._right_edit.text_edit.horizontalScrollBar()
        lv.valueChanged.connect(rv.setValue)
        rv.valueChanged.connect(lv.setValue)
        lh.valueChanged.connect(rh.setValue)
        rh.valueChanged.connect(lh.setValue)

        splitter.addWidget(self._left_edit)
        splitter.addWidget(self._right_edit)
        splitter.setSizes([500, 500])
        split_lay.addWidget(splitter)
        self._stack.addWidget(split_w)  # index 0

        # ---- Unified view (index 1) ----
        self._unified_edit = UnifiedTextEdit()
        self._unified_edit.set_content(u_d, u_ln, u_rn, u_m)
        self._highlighters.append(WordHighlighter(self._unified_edit.document, u_m))
        self._retheme_editors.append(self._unified_edit)
        self._stack.addWidget(self._unified_edit)  # index 1

        # ---- Toggle connection ----
        self._toggle.view_changed.connect(self._on_view_changed)

    def _on_view_changed(self, mode):
        self._stack.setCurrentIndex(0 if mode == "split" else 1)

    def _retranslate(self):
        self.setWindowTitle(tr("diff_title").format(self._rel_path))
        if hasattr(self, "_toggle"):
            self._toggle.retranslate()
