"""Application-wide JetBrains-inspired light and dark themes."""

from PyQt6.QtCore import QObject, QSettings, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication


_FONT_UI = "'Segoe UI', 'Microsoft YaHei UI', sans-serif"
_FONT_MONO = "'Cascadia Code', 'JetBrains Mono', Consolas, monospace"

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_base": "#2B2D30", "bg_surface": "#313338", "bg_elevated": "#393B40",
        "bg_toolbar": "#2B2D30", "bg_input": "#1E1F22", "bg_hover": "#3C3F41",
        "bg_pressed": "#45484D", "border": "#4E5157", "border_lite": "#3F4248",
        "border_strong": "#5A5D63", "text_1": "#DFE1E5", "text_2": "#A8ADBD",
        "text_3": "#7A7E85", "text_disabled": "#6F737A", "text_on_accent": "#FFFFFF",
        "accent": "#3574F0", "accent_hover": "#467FF2", "accent_pressed": "#2F65D4",
        "selection": "#2E436E", "selection_text": "#FFFFFF", "green": "#57965C",
        "red": "#DB5C5C", "orange": "#C77D2A", "purple": "#A46BE0", "cyan": "#3AA8B5",
        "btn_bg": "#3574F0", "btn_border": "#3574F0", "btn_hover": "#467FF2",
        "btn_pressed": "#2F65D4", "btn2_bg": "#393B40", "btn2_border": "#565A61",
        "btn2_hover": "#45484D", "row_added": "#263B2B", "row_deleted": "#422A2A",
        "row_modified": "#413723", "row_same": "#1E1F22", "row_added_alt": "#2A4030",
        "row_deleted_alt": "#472E2E", "row_modified_alt": "#463B27", "row_same_alt": "#242529",
        "diff_add_bg": "#263B2B", "diff_del_bg": "#422A2A", "diff_add_word": "#31583A",
        "diff_del_word": "#653737", "diff_empty_bg": "#25272B", "diff_changed": "#352F31",
        "diff_left_only": "#403923", "diff_right_only": "#26384A", "diff_byte": "#6B373C",
        "diff_same_bg": "#FFFFFF", "diff_changed_bg": "#C75450", "diff_changed_text": "#FFFFFF",
        "diff_byte_border": "#C75450", "diff_byte_text": "#FFE9EA", "diff_tree": "#C75450", "diff_tree_weak": "#493033",
        "chart_bg": "#1E1F22", "chart_grid": "#3F4248", "chart_track": "#393B40",
        "chart_zero": "#777A80", "hex_default": "#C9CDD3", "hex_hover": "#355F85",
        "hex_border": "#5794C7", "series_1": "#6C95EB", "series_2": "#59A869",
        "series_3": "#D98A3A", "series_4": "#A46BE0", "series_5": "#4EABB5",
        "series_6": "#D65C5C", "series_7": "#C9A43B", "series_8": "#8A8D93",
        "series_9": "#E27C73", "series_10": "#76B77B", "series_11": "#73A8E8",
        "series_12": "#BD8CE8", "font_ui": _FONT_UI, "font_mono": _FONT_MONO,
    },
    "light": {
        "bg_base": "#F2F3F5", "bg_surface": "#EBECF0", "bg_elevated": "#FFFFFF",
        "bg_toolbar": "#F2F3F5", "bg_input": "#FFFFFF", "bg_hover": "#E1E2E5",
        "bg_pressed": "#D7D9DE", "border": "#C9CCD1", "border_lite": "#DFE1E5",
        "border_strong": "#AEB2B8", "text_1": "#1F2329", "text_2": "#5A5D63",
        "text_3": "#81858C", "text_disabled": "#A6A8AD", "text_on_accent": "#FFFFFF",
        "accent": "#3574F0", "accent_hover": "#467FF2", "accent_pressed": "#2F65D4",
        "selection": "#D9E6FF", "selection_text": "#1F2329", "green": "#347D39",
        "red": "#C74B50", "orange": "#A65F16", "purple": "#7A4BB7", "cyan": "#247F8A",
        "btn_bg": "#3574F0", "btn_border": "#3574F0", "btn_hover": "#467FF2",
        "btn_pressed": "#2F65D4", "btn2_bg": "#FFFFFF", "btn2_border": "#B8BBC1",
        "btn2_hover": "#E8E9EC", "row_added": "#E4F1E6", "row_deleted": "#F7E2E2",
        "row_modified": "#F7EFD9", "row_same": "#FFFFFF", "row_added_alt": "#DCECDF",
        "row_deleted_alt": "#F2DADA", "row_modified_alt": "#F2E8CE", "row_same_alt": "#F7F8FA",
        "diff_add_bg": "#E4F1E6", "diff_del_bg": "#F7E2E2", "diff_add_word": "#C8E4CC",
        "diff_del_word": "#ECC5C5", "diff_empty_bg": "#ECEEF1", "diff_changed": "#FFF6F6",
        "diff_left_only": "#F6EED5", "diff_right_only": "#DFECF8", "diff_byte": "#F8DADC",
        "diff_same_bg": "#FFFFFF", "diff_changed_bg": "#C74B50", "diff_changed_text": "#FFFFFF",
        "diff_byte_border": "#C74B50", "diff_byte_text": "#8A1F2A", "diff_tree": "#C74B50", "diff_tree_weak": "#F5DCDD",
        "chart_bg": "#FFFFFF", "chart_grid": "#DFE1E5", "chart_track": "#E8E9EC",
        "chart_zero": "#8B8F96", "hex_default": "#30343A", "hex_hover": "#BFD8F2",
        "hex_border": "#3574F0", "series_1": "#3574F0", "series_2": "#34833D",
        "series_3": "#C77424", "series_4": "#8B52C7", "series_5": "#268A96",
        "series_6": "#C74B50", "series_7": "#A8871E", "series_8": "#6F737A",
        "series_9": "#D66D63", "series_10": "#57A35F", "series_11": "#5A8FDC",
        "series_12": "#A66DD1", "font_ui": _FONT_UI, "font_mono": _FONT_MONO,
    },
}

THEME_LABELS = {
    "dark": {"zh_CN": "深色", "en_US": "Dark"},
    "light": {"zh_CN": "浅色", "en_US": "Light"},
}


def _generate_main_qss(t: dict[str, str]) -> str:
    return f"""
* {{ font-family: {t['font_ui']}; font-size: 13px; }}
QWidget {{ background-color: {t['bg_base']}; color: {t['text_1']}; }}
QMainWindow, QDialog {{ background-color: {t['bg_base']}; }}
QFrame[uiRole="panel"], QWidget[uiRole="panel"] {{ background: {t['bg_surface']}; border: 1px solid {t['border_lite']}; border-radius: 5px; }}
QLabel[uiRole="title"] {{ color: {t['text_1']}; font-size: 16px; font-weight: 600; }}
QLabel[uiRole="sectionTitle"] {{ color: {t['text_1']}; font-weight: 600; }}
QLabel[uiRole="muted"] {{ color: {t['text_2']}; }}
QMenuBar {{ background: {t['bg_toolbar']}; border-bottom: 1px solid {t['border_lite']}; padding: 2px 4px; }}
QMenuBar::item {{ padding: 4px 8px; background: transparent; border-radius: 4px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {t['bg_hover']}; }}
QMenu {{ background: {t['bg_elevated']}; border: 1px solid {t['border']}; padding: 5px; }}
QMenu::item {{ padding: 5px 28px 5px 24px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t['selection']}; color: {t['selection_text']}; }}
QMenu::item:disabled {{ color: {t['text_disabled']}; }}
QMenu::separator {{ height: 1px; background: {t['border_lite']}; margin: 4px 8px; }}
QTabWidget::pane {{ border: 1px solid {t['border_lite']}; background: {t['bg_base']}; }}
QTabBar {{ background: {t['bg_surface']}; }}
QTabBar::tab {{ background: {t['bg_surface']}; color: {t['text_2']}; border: none; border-right: 1px solid {t['border_lite']}; padding: 7px 16px; min-height: 20px; }}
QTabBar::tab:selected {{ background: {t['bg_base']}; color: {t['text_1']}; border-top: 2px solid {t['accent']}; padding-top: 5px; }}
QTabBar::tab:hover:!selected {{ background: {t['bg_hover']}; color: {t['text_1']}; }}
QPushButton {{ background: {t['btn2_bg']}; color: {t['text_1']}; border: 1px solid {t['btn2_border']}; border-radius: 5px; padding: 5px 12px; min-height: 18px; }}
QPushButton:hover {{ background: {t['btn2_hover']}; border-color: {t['border_strong']}; }}
QPushButton:pressed {{ background: {t['bg_pressed']}; }}
QPushButton:focus {{ border: 1px solid {t['focus'] if 'focus' in t else t['accent']}; }}
QPushButton:disabled {{ background: {t['bg_surface']}; color: {t['text_disabled']}; border-color: {t['border_lite']}; }}
QPushButton[uiRole="primary"], QPushButton[class="success"] {{ background: {t['accent']}; color: {t['text_on_accent']}; border-color: {t['accent']}; }}
QPushButton[uiRole="primary"]:hover, QPushButton[class="success"]:hover {{ background: {t['accent_hover']}; }}
QPushButton[uiRole="warning"], QPushButton[class="warning"] {{ color: {t['orange']}; border-color: {t['orange']}; }}
QPushButton[uiRole="danger"] {{ color: {t['red']}; border-color: {t['red']}; }}
QPushButton[uiRole="link"] {{ background: transparent; border: none; color: {t['accent']}; padding: 3px; }}
QToolBar {{ background: {t['bg_toolbar']}; border: none; border-bottom: 1px solid {t['border_lite']}; spacing: 3px; padding: 3px 5px; }}
QToolBar::separator {{ background: {t['border']}; width: 1px; margin: 4px 5px; }}
QToolButton {{ background: transparent; color: {t['text_1']}; border: 1px solid transparent; border-radius: 4px; padding: 4px 7px; }}
QToolButton:hover {{ background: {t['bg_hover']}; }}
QToolButton:pressed, QToolButton:checked {{ background: {t['bg_pressed']}; border-color: {t['border']}; }}
QToolButton:disabled {{ color: {t['text_disabled']}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{ background: {t['bg_input']}; color: {t['text_1']}; border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 7px; selection-background-color: {t['selection']}; selection-color: {t['selection_text']}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {t['accent']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ background: {t['bg_surface']}; color: {t['text_disabled']}; }}
QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {t['bg_elevated']}; border: 1px solid {t['border']}; selection-background-color: {t['selection']}; selection-color: {t['selection_text']}; }}
QTreeView, QTreeWidget, QTableView, QTableWidget, QListView {{ background: {t['bg_input']}; alternate-background-color: {t['bg_base']}; color: {t['text_1']}; border: 1px solid {t['border_lite']}; gridline-color: {t['border_lite']}; outline: none; selection-background-color: {t['selection']}; selection-color: {t['selection_text']}; }}
QTreeView::item, QTreeWidget::item {{ min-height: 22px; padding: 2px 5px; }}
QTreeView::item:hover, QTreeWidget::item:hover, QTableView::item:hover, QTableWidget::item:hover {{ background: {t['bg_hover']}; }}
QTreeView::item:selected, QTreeWidget::item:selected, QTableView::item:selected, QTableWidget::item:selected {{ background: {t['selection']}; color: {t['selection_text']}; }}
QHeaderView::section {{ background: {t['bg_surface']}; color: {t['text_2']}; border: none; border-right: 1px solid {t['border_lite']}; border-bottom: 1px solid {t['border']}; padding: 5px 7px; font-weight: 600; }}
QTableCornerButton::section {{ background: {t['bg_surface']}; border: none; border-right: 1px solid {t['border_lite']}; border-bottom: 1px solid {t['border']}; }}
QCheckBox {{ spacing: 6px; color: {t['text_1']}; }}
QProgressBar {{ background: {t['bg_surface']}; border: 1px solid {t['border_lite']}; border-radius: 3px; text-align: center; color: {t['text_2']}; min-height: 7px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 2px; }}
QGroupBox {{ border: 1px solid {t['border_lite']}; border-radius: 5px; margin-top: 10px; padding-top: 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; }}
QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget {{ background: {t['bg_base']}; border: none; }}
QSplitter::handle {{ background: {t['border_lite']}; width: 1px; height: 1px; }}
QSplitter::handle:hover {{ background: {t['accent']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {t['border_strong']}; border-radius: 4px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {t['text_3']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QStatusBar {{ background: {t['bg_surface']}; color: {t['text_2']}; border-top: 1px solid {t['border_lite']}; }}
QStatusBar::item {{ border: none; }}
QMessageBox {{ background: {t['bg_base']}; }}
"""


def _generate_diff_qss(t: dict[str, str]) -> str:
    return (f"QTextEdit, QPlainTextEdit {{ font-family: {t['font_mono']}; font-size: 13px; "
            f"background: {t['bg_input']}; color: {t['text_1']}; border: 1px solid {t['border']}; }}")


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
        changed = name != self._name
        self._name = name
        self._colors = THEMES[name]
        QSettings().setValue("appearance/theme", name)
        self.apply()
        if changed:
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
            QPalette.ColorRole.Base: "bg_input", QPalette.ColorRole.AlternateBase: "bg_base",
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
