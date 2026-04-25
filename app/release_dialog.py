"""Release history dialog with paginated card-style layout."""

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QFrame, QSizePolicy,
)

from .i18n import tr
from .theme import theme
from .update_checker import UpdateCheckThread

PER_PAGE = 10


class _ReleaseCard(QFrame):
    """A single release entry rendered as a styled card."""

    def __init__(self, release: dict, is_latest: bool = False, parent=None):
        super().__init__(parent)
        self._url = release["html_url"]
        t = theme

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            f"_ReleaseCard {{"
            f"  background-color: {t.c('bg_surface')};"
            f"  border: 1px solid {t.c('border')};"
            f"  border-radius: 8px;"
            f"}}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        # ── Row 1: tag badge + title + date ──
        header = QHBoxLayout()
        header.setSpacing(8)

        tag_label = QLabel(release["tag_name"])
        tag_bg = t.c("accent") if is_latest else t.c("bg_elevated")
        tag_fg = t.c("bg_base") if is_latest else t.c("text_2")
        tag_label.setStyleSheet(
            f"background-color: {tag_bg}; color: {tag_fg};"
            f"border-radius: 4px; padding: 2px 8px; font-size: 12px; font-weight: bold;"
        )
        tag_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header.addWidget(tag_label)

        if is_latest:
            latest_badge = QLabel(tr("release_latest"))
            latest_badge.setStyleSheet(
                f"background-color: {t.c('green')}; color: {t.c('bg_base')};"
                f"border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold;"
            )
            latest_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            header.addWidget(latest_badge)

        if release.get("prerelease"):
            pre_badge = QLabel(tr("release_prerelease"))
            pre_badge.setStyleSheet(
                f"background-color: {t.c('orange')}; color: {t.c('bg_base')};"
                f"border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold;"
            )
            pre_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            header.addWidget(pre_badge)

        title_text = release["name"] or release["tag_name"]
        title = QLabel(title_text)
        title.setStyleSheet(f"color: {t.c('text_1')}; font-size: 15px; font-weight: bold;")
        header.addWidget(title, 1)

        date_str = release["published_at"][:10] if release["published_at"] else ""
        date = QLabel(date_str)
        date.setStyleSheet(f"color: {t.c('text_3')}; font-size: 12px;")
        date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(date)

        layout.addLayout(header)

        # ── Row 2: body (release notes) ──
        body_text = (release.get("body") or "").strip()
        if body_text:
            # Truncate very long bodies
            lines = body_text.split("\n")
            if len(lines) > 12:
                body_text = "\n".join(lines[:12]) + "\n..."
            body = QLabel(body_text)
            body.setWordWrap(True)
            body.setTextFormat(Qt.TextFormat.PlainText)
            body.setStyleSheet(
                f"color: {t.c('text_2')}; font-size: 13px;"
                f"padding: 6px 0px 2px 0px;"
            )
            layout.addWidget(body)

        # ── Row 3: link ──
        link_btn = QPushButton(tr("release_view_on_github"))
        link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        link_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background: transparent; color: {t.c('accent')};"
            f"  border: none; font-size: 12px; text-align: left;"
            f"  padding: 2px 0px; min-width: 0;"
            f"}}"
            f"QPushButton:hover {{ text-decoration: underline; }}"
        )
        link_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._url)))
        layout.addWidget(link_btn, alignment=Qt.AlignmentFlag.AlignLeft)


class ReleaseHistoryDialog(QDialog):
    """Paginated release history dialog that fetches pages on demand."""

    def __init__(self, current_version: str, parent=None):
        super().__init__(parent)
        self._current_version = current_version
        self._page = 1
        self._total_releases: list[dict] = []
        self._has_next = True  # assume there might be more until proven otherwise
        self._loading = False

        self.setWindowTitle(tr("menu_release_history"))
        self.resize(680, 560)

        t = theme
        self.setStyleSheet(
            f"ReleaseHistoryDialog {{ background-color: {t.c('bg_base')}; }}"
        )

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 16, 16, 12)
        self._layout.setSpacing(8)

        # ── Title bar ──
        title = QLabel(tr("menu_release_history"))
        title.setStyleSheet(
            f"color: {t.c('text_1')}; font-size: 18px; font-weight: bold;"
            f"padding-bottom: 4px;"
        )
        self._layout.addWidget(title)

        # ── Loading label (outside scroll area so it never gets deleted) ──
        self._loading_label = QLabel(tr("release_loading"))
        self._loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_label.setStyleSheet(
            f"color: {t.c('text_2')}; font-size: 14px; padding: 20px;"
        )
        self._layout.addWidget(self._loading_label)

        # ── Scroll area for cards ──
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet(f"background-color: {t.c('bg_base')};")
        self._scroll_content = QWidget()
        self._scroll_layout = QVBoxLayout(self._scroll_content)
        self._scroll_layout.setContentsMargins(0, 0, 8, 0)
        self._scroll_layout.setSpacing(10)
        self._scroll_layout.addStretch()
        self._scroll.setWidget(self._scroll_content)
        self._layout.addWidget(self._scroll, 1)

        # ── Pagination bar ──
        pager = QHBoxLayout()
        pager.setSpacing(12)

        self._prev_btn = QPushButton(tr("release_prev_page"))
        self._prev_btn.setProperty("class", "secondary")
        self._prev_btn.clicked.connect(self._go_prev)
        pager.addWidget(self._prev_btn)

        pager.addStretch()
        self._page_label = QLabel()
        self._page_label.setStyleSheet(f"color: {t.c('text_2')}; font-size: 13px;")
        pager.addWidget(self._page_label)
        pager.addStretch()

        self._next_btn = QPushButton(tr("release_next_page"))
        self._next_btn.setProperty("class", "secondary")
        self._next_btn.clicked.connect(self._go_next)
        pager.addWidget(self._next_btn)

        self._layout.addLayout(pager)

        self._update_pager()
        self._fetch_page(1)

    # ── Data fetching ──

    def _fetch_page(self, page: int):
        if self._loading:
            return
        self._loading = True
        self._loading_label.setText(tr("release_loading"))
        self._loading_label.setVisible(True)
        self._scroll.setVisible(False)

        self._fetch_thread = UpdateCheckThread(
            self._current_version, self, page=page, per_page=PER_PAGE)
        self._fetch_thread.releases_fetched.connect(
            lambda rels: self._on_page_fetched(page, rels))
        self._fetch_thread.check_failed.connect(self._on_fetch_error)
        self._fetch_thread.start()

    def _on_page_fetched(self, page: int, releases: list):
        self._loading = False
        self._page = page
        self._loading_label.setVisible(False)
        self._scroll.setVisible(True)

        if len(releases) < PER_PAGE:
            self._has_next = False

        # Cache total releases
        needed = (page - 1) * PER_PAGE + len(releases)
        while len(self._total_releases) < needed:
            self._total_releases.append(None)
        for i, r in enumerate(releases):
            self._total_releases[(page - 1) * PER_PAGE + i] = r

        self._render_page(releases)
        self._update_pager()

    def _on_fetch_error(self, error: str):
        self._loading = False
        self._loading_label.setText(tr("update_check_failed").format(error))
        self._loading_label.setVisible(True)
        self._scroll.setVisible(False)
        self._update_pager()

    # ── Rendering ──

    def _clear_cards(self):
        # Remove all widgets except the trailing stretch
        while self._scroll_layout.count() > 1:
            item = self._scroll_layout.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _render_page(self, releases: list):
        self._clear_cards()
        if not releases:
            empty = QLabel(tr("release_history_empty"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(
                f"color: {theme.c('text_3')}; font-size: 14px; padding: 40px;"
            )
            self._scroll_layout.insertWidget(0, empty)
            return

        for i, r in enumerate(releases):
            is_latest = (self._page == 1 and i == 0)
            card = _ReleaseCard(r, is_latest=is_latest, parent=self._scroll_content)
            self._scroll_layout.insertWidget(self._scroll_layout.count() - 1, card)

        self._scroll.verticalScrollBar().setValue(0)

    # ── Pagination ──

    def _update_pager(self):
        self._prev_btn.setEnabled(self._page > 1)
        self._next_btn.setEnabled(self._has_next and not self._loading)
        self._page_label.setText(tr("release_page_label").format(self._page))

    def _go_prev(self):
        if self._page <= 1:
            return
        target = self._page - 1
        cached = self._total_releases[(target - 1) * PER_PAGE: target * PER_PAGE]
        if all(r is not None for r in cached) and len(cached) == PER_PAGE:
            self._page = target
            self._render_page(cached)
            self._update_pager()
        else:
            self._fetch_page(target)

    def _go_next(self):
        if not self._has_next:
            return
        self._fetch_page(self._page + 1)
