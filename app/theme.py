"""Theme system — mirrors the i18n pattern with a global singleton + signal.

Usage:
    from .theme import theme, tc

    # Get a color:  tc("accent")  → "#58a6ff"
    # Get QColor:   theme.qcolor("accent")  → QColor("#58a6ff")
    # Switch:       theme.set_theme("light")
    # React:        theme.theme_changed.connect(self._retheme)
"""

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QColor


# ── Theme definitions ────────────────────────────────────────────
# Each theme is a flat dict of semantic color tokens.

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        # Base
        "bg_base":       "#0d1117",
        "bg_surface":    "#161b22",
        "bg_elevated":   "#1c2333",
        "border":        "#30363d",
        "border_lite":   "#21262d",

        # Text
        "text_1":        "#e6edf3",
        "text_2":        "#8b949e",
        "text_3":        "#484f58",

        # Accent
        "accent":        "#58a6ff",
        "green":         "#3fb950",
        "red":           "#f85149",
        "orange":        "#d29922",
        "purple":        "#bc8cff",
        "cyan":          "#39d2c0",

        # Semantic
        "btn_bg":        "#238636",
        "btn_border":    "#2ea043",
        "btn_hover":     "#2ea043",
        "btn_pressed":   "#196c2e",
        "btn2_bg":       "#21262d",
        "btn2_border":   "#30363d",
        "btn2_hover":    "#30363d",
        "selection":     "#264f78",

        # Status row backgrounds
        "row_added":     "#0d2818",
        "row_deleted":   "#2d0a0a",
        "row_modified":  "#2a1f00",
        "row_same":      "#0d1117",
        "row_added_alt": "#0f3320",
        "row_deleted_alt": "#360e0e",
        "row_modified_alt": "#332600",
        "row_same_alt":  "#161b22",

        # Diff highlights
        "diff_add_bg":   "#0f3320",
        "diff_del_bg":   "#2d0a0a",
        "diff_add_word":  "#1a5c38",
        "diff_del_word":  "#5c1a1a",
        "diff_empty_bg":  "#111922",

        # Fonts
        "font_mono":     "'Cascadia Code', 'JetBrains Mono', Consolas, 'Courier New', monospace",
        "font_ui":       "'Segoe UI', 'Microsoft YaHei UI', sans-serif",
    },

    "light": {
        # Base
        "bg_base":       "#ffffff",
        "bg_surface":    "#f6f8fa",
        "bg_elevated":   "#f0f0f0",
        "border":        "#d0d7de",
        "border_lite":   "#e8e8e8",

        # Text
        "text_1":        "#1f2328",
        "text_2":        "#656d76",
        "text_3":        "#8b949e",

        # Accent
        "accent":        "#0969da",
        "green":         "#1a7f37",
        "red":           "#cf222e",
        "orange":        "#bf8700",
        "purple":        "#8250df",
        "cyan":          "#0891b2",

        # Semantic
        "btn_bg":        "#2da44e",
        "btn_border":    "#1a7f37",
        "btn_hover":     "#2c974b",
        "btn_pressed":   "#218838",
        "btn2_bg":       "#f6f8fa",
        "btn2_border":   "#d0d7de",
        "btn2_hover":    "#e8e8e8",
        "selection":     "#ddf4ff",

        # Status row backgrounds
        "row_added":     "#dafbe1",
        "row_deleted":   "#ffebe9",
        "row_modified":  "#fff8c5",
        "row_same":      "#ffffff",
        "row_added_alt": "#ccfbd5",
        "row_deleted_alt": "#ffd7d5",
        "row_modified_alt": "#fff2b2",
        "row_same_alt":  "#f6f8fa",

        # Diff highlights
        "diff_add_bg":   "#dafbe1",
        "diff_del_bg":   "#ffebe9",
        "diff_add_word":  "#abf2bc",
        "diff_del_word":  "#ffc1ba",
        "diff_empty_bg":  "#f0f0f0",

        # Fonts
        "font_mono":     "'Cascadia Code', 'JetBrains Mono', Consolas, 'Courier New', monospace",
        "font_ui":       "'Segoe UI', 'Microsoft YaHei UI', sans-serif",
    },

    "cyberpunk": {
        # Base
        "bg_base":       "#0a0a1a",
        "bg_surface":    "#12122a",
        "bg_elevated":   "#1a1a3e",
        "border":        "#2a2a5e",
        "border_lite":   "#1e1e40",

        # Text
        "text_1":        "#e0e0ff",
        "text_2":        "#8888cc",
        "text_3":        "#555588",

        # Accent
        "accent":        "#00f0ff",
        "green":         "#00ff88",
        "red":           "#ff3366",
        "orange":        "#ffaa00",
        "purple":        "#cc66ff",
        "cyan":          "#00f0ff",

        # Semantic
        "btn_bg":        "#1a1a5e",
        "btn_border":    "#00f0ff",
        "btn_hover":     "#2a2a7e",
        "btn_pressed":   "#0a0a3e",
        "btn2_bg":       "#12122a",
        "btn2_border":   "#2a2a5e",
        "btn2_hover":    "#1a1a3e",
        "selection":     "#1a3a5e",

        # Status row backgrounds
        "row_added":     "#002a1a",
        "row_deleted":   "#2a0015",
        "row_modified":  "#2a1a00",
        "row_same":      "#0a0a1a",
        "row_added_alt": "#003a25",
        "row_deleted_alt": "#3a0020",
        "row_modified_alt": "#3a2500",
        "row_same_alt":  "#12122a",

        # Diff highlights
        "diff_add_bg":   "#003a25",
        "diff_del_bg":   "#3a0020",
        "diff_add_word":  "#005a3a",
        "diff_del_word":  "#5a0030",
        "diff_empty_bg":  "#0e0e22",

        # Fonts
        "font_mono":     "'Cascadia Code', 'JetBrains Mono', Consolas, 'Courier New', monospace",
        "font_ui":       "'Segoe UI', 'Microsoft YaHei UI', sans-serif",
    },
}

THEME_LABELS = {
    "dark": {"zh_CN": "暗色", "en_US": "Dark"},
    "light": {"zh_CN": "亮色", "en_US": "Light"},
    "cyberpunk": {"zh_CN": "赛博朋克", "en_US": "Cyberpunk"},
}


# ── QSS generator ───────────────────────────────────────────────

def _generate_main_qss(t: dict[str, str]) -> str:
    """Generate the full application QSS from a theme color dict."""
    return f"""
QMainWindow {{
    background-color: {t["bg_base"]};
}}

QMenuBar {{
    background-color: {t["bg_surface"]};
    border-bottom: 1px solid {t["border"]};
    color: {t["text_1"]};
    padding: 2px;
    font-size: 13px;
}}
QMenuBar::item:selected {{
    background-color: {t["bg_elevated"]};
    border-radius: 4px;
}}

QMenu {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    color: {t["text_1"]};
    padding: 4px;
}}
QMenu::item:selected {{
    background-color: {t["bg_elevated"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["border_lite"]};
    margin: 4px 8px;
}}

QTabWidget::pane {{
    border: 1px solid {t["border"]};
    background-color: {t["bg_base"]};
    border-radius: 4px;
}}
QTabBar::tab {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    border-bottom: none;
    color: {t["text_2"]};
    padding: 8px 20px;
    margin-right: 2px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-size: 13px;
}}
QTabBar::tab:selected {{
    background-color: {t["bg_base"]};
    color: {t["accent"]};
    border-bottom: 2px solid {t["accent"]};
}}
QTabBar::tab:hover:!selected {{
    background-color: {t["bg_elevated"]};
    color: {t["text_1"]};
}}

QPushButton {{
    background-color: {t["btn_bg"]};
    color: #ffffff;
    border: 1px solid {t["btn_border"]};
    padding: 7px 16px;
    border-radius: 6px;
    font-size: 13px;
    font-weight: bold;
    min-width: 80px;
}}
QPushButton:hover {{
    background-color: {t["btn_hover"]};
}}
QPushButton:pressed {{
    background-color: {t["btn_pressed"]};
}}
QPushButton:disabled {{
    background-color: {t["bg_elevated"]};
    color: {t["text_3"]};
    border-color: {t["border"]};
}}
QPushButton[class="secondary"] {{
    background-color: {t["btn2_bg"]};
    color: {t["text_1"]};
    border: 1px solid {t["btn2_border"]};
    font-weight: normal;
}}
QPushButton[class="secondary"]:hover {{
    background-color: {t["btn2_hover"]};
    border-color: {t["text_3"]};
}}

QLineEdit {{
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 6px 10px;
    background-color: {t["bg_base"]};
    color: {t["text_1"]};
    font-size: 13px;
    selection-background-color: {t["selection"]};
}}
QLineEdit:focus {{
    border-color: {t["accent"]};
}}

QTreeWidget {{
    border: 1px solid {t["border"]};
    border-radius: 6px;
    background-color: {t["bg_base"]};
    alternate-background-color: {t["bg_surface"]};
    color: {t["text_1"]};
    font-size: 13px;
}}
QTreeWidget::item {{
    padding: 4px 8px;
    border-bottom: 1px solid {t["border_lite"]};
}}
QTreeWidget::item:selected {{
    background-color: {t["bg_elevated"]};
    color: {t["accent"]};
}}
QTreeWidget::item:hover:!selected {{
    background-color: {t["bg_surface"]};
}}

QTableWidget {{
    background-color: {t["bg_base"]};
    alternate-background-color: {t["bg_surface"]};
    color: {t["text_1"]};
    gridline-color: {t["border_lite"]};
    border: 1px solid {t["border"]};
    border-radius: 4px;
    font-size: 13px;
}}
QTableWidget::item:selected {{
    background-color: {t["bg_elevated"]};
    color: {t["accent"]};
}}

QHeaderView::section {{
    background-color: {t["bg_surface"]};
    border: none;
    border-bottom: 2px solid {t["border"]};
    border-right: 1px solid {t["border_lite"]};
    padding: 8px;
    font-weight: bold;
    font-size: 13px;
    color: {t["text_2"]};
}}
QHeaderView::section:hover {{
    color: {t["text_1"]};
    background-color: {t["bg_elevated"]};
}}

QStatusBar {{
    background-color: {t["bg_surface"]};
    border-top: 1px solid {t["border"]};
    font-size: 12px;
    color: {t["text_2"]};
}}

QGroupBox {{
    border: 1px solid {t["border"]};
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 16px;
    font-weight: bold;
    color: {t["text_1"]};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {t["text_2"]};
}}

QComboBox {{
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 6px 10px;
    background-color: {t["bg_surface"]};
    color: {t["text_1"]};
    min-width: 80px;
}}
QComboBox:hover {{
    border-color: {t["accent"]};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    color: {t["text_1"]};
    selection-background-color: {t["bg_elevated"]};
    selection-color: {t["accent"]};
}}

QSplitter::handle {{
    background-color: {t["border"]};
    width: 2px;
    height: 2px;
}}
QSplitter::handle:hover {{
    background-color: {t["accent"]};
}}

QScrollBar:vertical {{
    background-color: {t["bg_base"]};
    width: 10px;
    border: none;
}}
QScrollBar::handle:vertical {{
    background-color: {t["border"]};
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {t["text_3"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background-color: {t["bg_base"]};
    height: 10px;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background-color: {t["border"]};
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {t["text_3"]};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QToolTip {{
    background-color: {t["bg_elevated"]};
    color: {t["text_1"]};
    border: 1px solid {t["border"]};
    padding: 4px 8px;
    border-radius: 4px;
    font-size: 12px;
}}

QLabel {{
    color: {t["text_1"]};
}}

QMessageBox {{
    background-color: {t["bg_surface"]};
}}
QMessageBox QLabel {{
    color: {t["text_1"]};
}}
"""


def _generate_diff_qss(t: dict[str, str]) -> str:
    return (
        f"QTextEdit {{ font-family: {t['font_mono']}; font-size: 13px; "
        f"border: 1px solid {t['border']}; background-color: {t['bg_base']}; color: {t['text_1']}; }}"
    )


# ── Theme singleton ──────────────────────────────────────────────

class ThemeManager(QObject):
    theme_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._name = "dark"
        self._colors = THEMES["dark"]

    @property
    def name(self) -> str:
        return self._name

    @property
    def theme_names(self) -> list[str]:
        return list(THEMES.keys())

    def set_theme(self, name: str):
        if name in THEMES and name != self._name:
            self._name = name
            self._colors = THEMES[name]
            self.theme_changed.emit(name)

    # ── Color access ──

    def c(self, key: str) -> str:
        """Return a color hex string by token name."""
        return self._colors.get(key, "#ff00ff")

    def qcolor(self, key: str) -> QColor:
        """Return a QColor by token name."""
        return QColor(self.c(key))

    # ── QSS access ──

    def main_qss(self) -> str:
        return _generate_main_qss(self._colors)

    def diff_qss(self) -> str:
        return _generate_diff_qss(self._colors)

    def label(self, name: str, lang: str = "") -> str:
        """Get display label for a theme name."""
        from .i18n import i18n
        if not lang:
            lang = i18n.language
        return THEME_LABELS.get(name, {}).get(lang, name)


# Global singleton
theme = ThemeManager()


def tc(key: str) -> str:
    """Shorthand: get color hex string from current theme."""
    return theme.c(key)
