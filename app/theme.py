"""Application-wide modern light and dark themes."""

from PyQt6.QtCore import QObject, QSettings, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication


_FONT_UI = "'Segoe UI', 'Microsoft YaHei UI', sans-serif"
_FONT_MONO = "'Cascadia Code', 'JetBrains Mono', Consolas, monospace"

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_base": "#141414", "bg_surface": "#1F1F1F", "bg_elevated": "#262626",
        "bg_toolbar": "#1A1A1A", "bg_input": "#141414", "bg_hover": "#2A2A2A",
        "bg_pressed": "#303030", "border": "#424242", "border_lite": "#303030",
        "border_strong": "#595959", "focus": "#4096FF", "text_1": "#F0F0F0",
        "text_2": "#BFBFBF", "text_3": "#8C8C8C", "text_disabled": "#5C5C5C",
        "text_on_accent": "#FFFFFF", "accent": "#1677FF", "accent_hover": "#4096FF",
        "accent_pressed": "#0958D9", "selection": "#15325B", "selection_text": "#FFFFFF",
        "green": "#49AA19", "red": "#DC4446", "orange": "#D89614",
        "purple": "#854EBC", "cyan": "#13A8A8", "info_bg": "#111D2C",
        "success_bg": "#162312", "warning_bg": "#2B2111", "danger_bg": "#2A1215",
        "btn_bg": "#1677FF", "btn_border": "#1677FF", "btn_hover": "#4096FF",
        "btn_pressed": "#0958D9", "btn2_bg": "#1F1F1F", "btn2_border": "#424242",
        "btn2_hover": "#2A2A2A", "row_added": "#162312", "row_deleted": "#2A1215",
        "row_modified": "#2B2111", "row_same": "#141414", "row_added_alt": "#1B2D16",
        "row_deleted_alt": "#35151A", "row_modified_alt": "#352A16", "row_same_alt": "#191919",
        "diff_add_bg": "#162312", "diff_del_bg": "#2A1215", "diff_add_word": "#274D1B",
        "diff_del_word": "#58181C", "diff_empty_bg": "#1F1F1F", "diff_changed": "#2A191A",
        "diff_left_only": "#2B2111", "diff_right_only": "#111D2C", "diff_byte": "#58181C",
        "diff_same_bg": "#141414", "diff_changed_bg": "#A61D24", "diff_changed_text": "#FFFFFF",
        "diff_byte_border": "#DC4446", "diff_byte_text": "#FFD8D6", "diff_tree": "#DC4446",
        "diff_tree_weak": "#3A1D20", "diff_offset_noise": "#3B3017",
        "diff_heuristic": "#15395B", "diff_parse_error": "#58181C",
        "diff_binary_only": "#301C4D", "chart_bg": "#1F1F1F", "chart_grid": "#303030",
        "chart_track": "#262626", "chart_zero": "#737373", "hex_default": "#D9D9D9",
        "hex_hover": "#15395B", "hex_border": "#4096FF", "series_1": "#1677FF",
        "series_2": "#49AA19", "series_3": "#D89614", "series_4": "#854EBC",
        "series_5": "#13A8A8", "series_6": "#DC4446", "series_7": "#D8BD14",
        "series_8": "#8C8C8C", "series_9": "#E86A5A", "series_10": "#6ABE39",
        "series_11": "#5B8FF9", "series_12": "#A16AD8", "font_ui": _FONT_UI,
        "font_mono": _FONT_MONO,
    },
    "light": {
        "bg_base": "#F5F5F5", "bg_surface": "#FFFFFF", "bg_elevated": "#FFFFFF",
        "bg_toolbar": "#FFFFFF", "bg_input": "#FFFFFF", "bg_hover": "#F5F5F5",
        "bg_pressed": "#E6F4FF", "border": "#D9D9D9", "border_lite": "#F0F0F0",
        "border_strong": "#BFBFBF", "focus": "#4096FF", "text_1": "#1F1F1F",
        "text_2": "#595959", "text_3": "#8C8C8C", "text_disabled": "#BFBFBF",
        "text_on_accent": "#FFFFFF", "accent": "#1677FF", "accent_hover": "#4096FF",
        "accent_pressed": "#0958D9", "selection": "#E6F4FF", "selection_text": "#1F1F1F",
        "green": "#389E0D", "red": "#CF1322", "orange": "#D48806",
        "purple": "#722ED1", "cyan": "#08979C", "info_bg": "#E6F4FF",
        "success_bg": "#F6FFED", "warning_bg": "#FFFBE6", "danger_bg": "#FFF2F0",
        "btn_bg": "#1677FF", "btn_border": "#1677FF", "btn_hover": "#4096FF",
        "btn_pressed": "#0958D9", "btn2_bg": "#FFFFFF", "btn2_border": "#D9D9D9",
        "btn2_hover": "#F5F5F5", "row_added": "#F6FFED", "row_deleted": "#FFF2F0",
        "row_modified": "#FFFBE6", "row_same": "#FFFFFF", "row_added_alt": "#EDFAE4",
        "row_deleted_alt": "#FFE8E6", "row_modified_alt": "#FFF5CC", "row_same_alt": "#FAFAFA",
        "diff_add_bg": "#F6FFED", "diff_del_bg": "#FFF2F0", "diff_add_word": "#D9F7BE",
        "diff_del_word": "#FFCCC7", "diff_empty_bg": "#FAFAFA", "diff_changed": "#FFF1F0",
        "diff_left_only": "#FFFBE6", "diff_right_only": "#E6F4FF", "diff_byte": "#FFCCC7",
        "diff_same_bg": "#FFFFFF", "diff_changed_bg": "#CF1322", "diff_changed_text": "#FFFFFF",
        "diff_byte_border": "#CF1322", "diff_byte_text": "#820014", "diff_tree": "#CF1322",
        "diff_tree_weak": "#FFF1F0", "diff_offset_noise": "#FFF1B8",
        "diff_heuristic": "#D6E4FF", "diff_parse_error": "#FFCCC7",
        "diff_binary_only": "#EFDBFF", "chart_bg": "#FFFFFF", "chart_grid": "#F0F0F0",
        "chart_track": "#F5F5F5", "chart_zero": "#8C8C8C", "hex_default": "#262626",
        "hex_hover": "#BAE0FF", "hex_border": "#1677FF", "series_1": "#1677FF",
        "series_2": "#389E0D", "series_3": "#D48806", "series_4": "#722ED1",
        "series_5": "#08979C", "series_6": "#CF1322", "series_7": "#AD8B00",
        "series_8": "#737373", "series_9": "#D84A3A", "series_10": "#52A629",
        "series_11": "#5B8FF9", "series_12": "#9254DE", "font_ui": _FONT_UI,
        "font_mono": _FONT_MONO,
    },
}

THEME_LABELS = {
    "dark": {"zh_CN": "深色", "en_US": "Dark"},
    "light": {"zh_CN": "浅色", "en_US": "Light"},
}


def _generate_main_qss(t: dict[str, str]) -> str:
    return f"""
* {{ font-family: {t['font_ui']}; font-size: 13px; color: {t['text_1']}; }}
QMainWindow, QDialog {{ background-color: {t['bg_base']}; }}
QWidget[uiRole="surface"], QFrame[uiRole="surface"],
QWidget[uiRole="panel"], QFrame[uiRole="panel"] {{ background: {t['bg_surface']}; border: 1px solid {t['border_lite']}; border-radius: 6px; }}
QWidget[uiRole="pageHeader"] {{ background: transparent; }}
QLabel {{ background: transparent; border: none; }}
QLabel[uiRole="title"] {{ color: {t['text_1']}; font-size: 18px; font-weight: 600; }}
QLabel[uiRole="emptyTitle"] {{ color: {t['text_1']}; font-size: 16px; font-weight: 600; }}
QLabel[uiRole="sectionTitle"], QLabel[uiRole="fieldLabel"] {{ color: {t['text_1']}; font-weight: 600; }}
QLabel[uiRole="muted"] {{ color: {t['text_2']}; }}
QLabel[uiRole="statusTag"] {{ color: {t['text_2']}; background: {t['bg_hover']}; border: 1px solid {t['border_lite']}; border-radius: 10px; padding: 2px 8px; }}
QLabel[uiRole="statusTag"][status="success"] {{ color: {t['green']}; background: {t['success_bg']}; }}
QLabel[uiRole="statusTag"][status="warning"] {{ color: {t['orange']}; background: {t['warning_bg']}; }}
QLabel[uiRole="statusTag"][status="danger"] {{ color: {t['red']}; background: {t['danger_bg']}; }}
QLabel[uiRole="statusTag"][status="info"] {{ color: {t['accent']}; background: {t['info_bg']}; }}
QMenuBar {{ background: {t['bg_toolbar']}; border-bottom: 1px solid {t['border_lite']}; padding: 2px 6px; }}
QMenuBar::item {{ padding: 5px 9px; background: transparent; border-radius: 4px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {t['bg_hover']}; }}
QMenu {{ background: {t['bg_elevated']}; border: 1px solid {t['border']}; padding: 6px; }}
QMenu::item {{ padding: 6px 30px 6px 24px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t['selection']}; color: {t['selection_text']}; }}
QMenu::item:disabled {{ color: {t['text_disabled']}; }}
QMenu::separator {{ height: 1px; background: {t['border_lite']}; margin: 5px 8px; }}
QTabWidget::pane {{ border: none; background: {t['bg_base']}; }}
QTabBar {{ background: {t['bg_surface']}; border-bottom: 1px solid {t['border_lite']}; }}
QTabBar::tab {{ background: transparent; color: {t['text_2']}; border: none; padding: 9px 16px 8px; min-height: 20px; }}
QTabBar::tab:selected {{ color: {t['accent']}; font-weight: 600; border-bottom: 2px solid {t['accent']}; padding-bottom: 6px; }}
QTabBar::tab:hover:!selected {{ color: {t['text_1']}; background: {t['bg_hover']}; }}
QTabWidget[uiRole="appTabs"]::pane {{ background: {t['bg_base']}; border: none; }}
QTabWidget[uiRole="appTabs"] > QTabBar {{ background: {t['bg_surface']}; padding-left: 12px; }}
QTabWidget[uiRole="appTabs"] > QTabBar::tab {{ padding: 11px 18px 9px; }}
QTabWidget[uiRole="subtleTabs"] > QTabBar {{ background: transparent; border-bottom: 1px solid {t['border_lite']}; }}
QTabWidget[uiRole="subtleTabs"] > QTabBar::tab {{ padding: 6px 12px 5px; }}
QWidget[uiRole="toolbarSurface"], QFrame[uiRole="toolbarSurface"] {{ background: {t['bg_surface']}; border: 1px solid {t['border_lite']}; border-radius: 6px; }}
QPushButton {{ background: {t['btn2_bg']}; color: {t['text_1']}; border: 1px solid {t['btn2_border']}; border-radius: 6px; padding: 5px 12px; min-height: 20px; }}
QPushButton:hover {{ color: {t['accent']}; border-color: {t['accent_hover']}; background: {t['btn2_hover']}; }}
QPushButton:pressed {{ color: {t['accent_pressed']}; border-color: {t['accent_pressed']}; background: {t['bg_pressed']}; }}
QPushButton:focus {{ border: 1px solid {t['focus']}; }}
QPushButton:disabled {{ background: {t['bg_hover']}; color: {t['text_disabled']}; border-color: {t['border_lite']}; }}
QPushButton[uiRole="primary"], QPushButton[class="success"] {{ background: {t['accent']}; color: {t['text_on_accent']}; border-color: {t['accent']}; }}
QPushButton[uiRole="primary"]:hover, QPushButton[class="success"]:hover {{ background: {t['accent_hover']}; color: {t['text_on_accent']}; }}
QPushButton[uiRole="primary"]:pressed {{ background: {t['accent_pressed']}; color: {t['text_on_accent']}; }}
QPushButton[uiRole="warning"], QPushButton[class="warning"] {{ color: {t['orange']}; border-color: {t['orange']}; }}
QPushButton[uiRole="danger"] {{ color: {t['red']}; border-color: {t['red']}; }}
QPushButton[uiRole="link"] {{ background: transparent; border: none; color: {t['accent']}; padding: 4px; }}
QToolBar {{ background: {t['bg_surface']}; border: none; border-bottom: 1px solid {t['border_lite']}; spacing: 4px; padding: 5px 8px; }}
QToolBar::separator {{ background: {t['border_lite']}; width: 1px; margin: 4px 6px; }}
QToolButton {{ background: transparent; color: {t['text_2']}; border: 1px solid transparent; border-radius: 5px; padding: 5px 8px; min-height: 20px; }}
QToolButton:hover {{ color: {t['text_1']}; background: {t['bg_hover']}; }}
QToolButton:pressed, QToolButton:checked {{ color: {t['accent']}; background: {t['selection']}; border-color: {t['border_lite']}; }}
QToolButton:disabled {{ color: {t['text_disabled']}; }}
QToolButton[uiRole="iconButton"] {{ padding: 5px; min-width: 22px; }}
QWidget[uiRole="segmented"] {{ background: {t['bg_hover']}; border: 1px solid {t['border_lite']}; border-radius: 6px; }}
QWidget[uiRole="segmented"] QToolButton {{ border: none; border-radius: 4px; padding: 4px 10px; }}
QWidget[uiRole="segmented"] QToolButton:checked {{ background: {t['bg_surface']}; color: {t['accent']}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{ background: {t['bg_input']}; color: {t['text_1']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 8px; selection-background-color: {t['selection']}; selection-color: {t['selection_text']}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {t['focus']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ background: {t['bg_hover']}; color: {t['text_disabled']}; }}
QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {t['bg_elevated']}; border: 1px solid {t['border']}; selection-background-color: {t['selection']}; selection-color: {t['selection_text']}; }}
QTreeView, QTreeWidget, QTableView, QTableWidget, QListView {{ background: {t['bg_input']}; alternate-background-color: {t['bg_hover']}; color: {t['text_1']}; border: 1px solid {t['border_lite']}; border-radius: 4px; gridline-color: {t['border_lite']}; outline: none; selection-background-color: {t['selection']}; selection-color: {t['selection_text']}; }}
QTreeView::item, QTreeWidget::item, QTableView::item, QTableWidget::item {{ min-height: 24px; padding: 2px 6px; }}
QTreeView::item:hover, QTreeWidget::item:hover, QTableView::item:hover, QTableWidget::item:hover {{ background: {t['bg_hover']}; }}
QTreeView::item:selected, QTreeWidget::item:selected, QTableView::item:selected, QTableWidget::item:selected {{ background: {t['selection']}; color: {t['selection_text']}; }}
QHeaderView::section {{ background: {t['bg_hover']}; color: {t['text_2']}; border: none; border-right: 1px solid {t['border_lite']}; border-bottom: 1px solid {t['border_lite']}; padding: 6px 8px; font-weight: 600; }}
QTableCornerButton::section {{ background: {t['bg_hover']}; border: none; border-right: 1px solid {t['border_lite']}; border-bottom: 1px solid {t['border_lite']}; }}
QCheckBox {{ spacing: 7px; color: {t['text_1']}; }}
QProgressBar {{ background: {t['bg_hover']}; border: none; border-radius: 3px; text-align: center; color: {t['text_2']}; min-height: 6px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}
QGroupBox {{ border: 1px solid {t['border_lite']}; border-radius: 6px; margin-top: 12px; padding-top: 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 5px; }}
QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget {{ background: transparent; border: none; }}
QSplitter::handle {{ background: {t['border_lite']}; width: 1px; height: 1px; }}
QSplitter::handle:hover {{ background: {t['accent']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {t['border_strong']}; border-radius: 4px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {t['text_3']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QStatusBar {{ background: {t['bg_surface']}; color: {t['text_2']}; border-top: 1px solid {t['border_lite']}; min-height: 22px; }}
QStatusBar::item {{ border: none; }}
QMessageBox {{ background: {t['bg_base']}; }}
QToolTip {{ background: {t['bg_elevated']}; color: {t['text_1']}; border: 1px solid {t['border']}; padding: 4px 6px; }}
"""


def _generate_diff_qss(t: dict[str, str]) -> str:
    return (f"QTextEdit, QPlainTextEdit {{ font-family: {t['font_mono']}; font-size: 13px; "
            f"background: {t['bg_input']}; color: {t['text_1']}; border: 1px solid {t['border_lite']}; }}")


class ThemeManager(QObject):
    theme_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._name = "dark"
        self._colors = THEMES[self._name]

    def load_settings(self):
        saved = QSettings().value("appearance/theme", "dark", str)
        self._name = saved if saved in THEMES else "dark"
        self._colors = THEMES[self._name]
        if saved not in THEMES:
            QSettings().setValue("appearance/theme", self._name)

    @property
    def name(self) -> str:
        return self._name

    @property
    def theme_names(self) -> list[str]:
        return list(THEMES)

    def set_theme(self, name: str):
        if name not in THEMES:
            name = "dark"
        if name == self._name:
            return
        self._name = name
        self._colors = THEMES[name]
        QSettings().setValue("appearance/theme", name)
        self.apply()
        self.theme_changed.emit(name)

    def apply(self, app: QApplication | None = None):
        app = app or QApplication.instance()
        if app is None:
            return
        app.setStyle("Fusion")
        app.setPalette(self.palette())
        app.setStyleSheet(self.main_qss())

    def palette(self) -> QPalette:
        t = self._colors
        p = QPalette()
        roles = {
            QPalette.ColorRole.Window: "bg_base", QPalette.ColorRole.WindowText: "text_1",
            QPalette.ColorRole.Base: "bg_input", QPalette.ColorRole.AlternateBase: "bg_hover",
            QPalette.ColorRole.ToolTipBase: "bg_elevated", QPalette.ColorRole.ToolTipText: "text_1",
            QPalette.ColorRole.Text: "text_1", QPalette.ColorRole.Button: "bg_surface",
            QPalette.ColorRole.ButtonText: "text_1", QPalette.ColorRole.Highlight: "selection",
            QPalette.ColorRole.HighlightedText: "selection_text", QPalette.ColorRole.Link: "accent",
            QPalette.ColorRole.PlaceholderText: "text_3",
        }
        for role, token in roles.items():
            p.setColor(role, QColor(t[token]))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["text_disabled"]))
        return p

    def c(self, key: str) -> str:
        return self._colors.get(key, "#ff00ff")

    def qcolor(self, key: str) -> QColor:
        return QColor(self.c(key))

    def series(self) -> list[str]:
        return [self.c(f"series_{i}") for i in range(1, 13)]

    def main_qss(self) -> str:
        return _generate_main_qss(self._colors)

    def diff_qss(self) -> str:
        return _generate_diff_qss(self._colors)

    def label(self, name: str, lang: str = "") -> str:
        from .i18n import i18n
        return THEME_LABELS.get(name, {}).get(lang or i18n.language, name)


theme = ThemeManager()


def tc(key: str) -> str:
    return theme.c(key)
