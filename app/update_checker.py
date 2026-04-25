"""Check GitHub releases for application updates."""

import json
import re
import urllib.request
import urllib.error
from PyQt6.QtCore import QThread, pyqtSignal

GITHUB_REPO = "Jinger52035/PatchToolPy"
RELEASES_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases"


def parse_version(tag: str) -> tuple[int, ...]:
    """Extract numeric version tuple from a tag like 'v1.2.3' or '1.2'."""
    m = re.search(r"(\d+(?:\.\d+)*)", tag)
    if not m:
        return (0,)
    return tuple(int(x) for x in m.group(1).split("."))


class UpdateCheckThread(QThread):
    """Background thread that queries GitHub for releases.

    Supports two modes:
    1. Update check (default): fetches page 1 and compares the latest tag.
    2. Page fetch: fetches a specific page for the release history dialog.

    Signals:
        update_available(tag, url, releases): newer version exists.
        no_update(releases): current version is up-to-date.
        releases_fetched(releases): a page of releases was fetched (for dialog).
        check_failed(error): network or parse error.
    """

    update_available = pyqtSignal(str, str, list)
    no_update = pyqtSignal(list)
    releases_fetched = pyqtSignal(list)
    check_failed = pyqtSignal(str)

    def __init__(self, current_version: str, parent=None, *,
                 page: int = 1, per_page: int = 30):
        super().__init__(parent)
        self._current_version = current_version
        self._page = page
        self._per_page = per_page

    def run(self):
        try:
            url = f"{RELEASES_URL}?per_page={self._per_page}&page={self._page}"
            req = urllib.request.Request(
                url,
                headers={"Accept": "application/vnd.github.v3+json",
                         "User-Agent": "PatchTool-UpdateChecker"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            if not isinstance(data, list):
                data = []

            releases = []
            for r in data:
                releases.append({
                    "tag_name": r.get("tag_name", ""),
                    "name": r.get("name", ""),
                    "body": r.get("body", ""),
                    "published_at": r.get("published_at", ""),
                    "html_url": r.get("html_url", ""),
                    "prerelease": r.get("prerelease", False),
                })

            # Always emit the page data for the dialog
            self.releases_fetched.emit(releases)

            # Update check only on page 1
            if self._page == 1 and releases:
                latest = releases[0]
                if parse_version(latest["tag_name"]) > parse_version(self._current_version):
                    self.update_available.emit(
                        latest["tag_name"], latest["html_url"], releases)
                    return
                self.no_update.emit(releases)
            elif self._page == 1:
                self.no_update.emit([])

        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self.releases_fetched.emit([])
                if self._page == 1:
                    self.no_update.emit([])
            else:
                self.check_failed.emit(str(exc))
        except Exception as exc:
            self.check_failed.emit(str(exc))
