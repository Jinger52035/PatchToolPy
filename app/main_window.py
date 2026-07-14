from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QActionGroup, QDesktopServices
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QMainWindow, QTabWidget, QMessageBox

from .compare.compare_widget import CompareWidget
from .memreport.memreport_widget import MemReportWidget
from .uasset.uasset_widget import UAssetWidget
from .i18n import i18n, tr
from .theme import theme
from .update_checker import UpdateCheckThread
from .release_dialog import ReleaseHistoryDialog


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(tr("app_title"))
        self.resize(1100, 750)
        self.setMinimumSize(800, 500)

        self._setup_menubar()
        self._setup_central()
        self._setup_statusbar()

        i18n.language_changed.connect(self._retranslate)
        theme.theme_changed.connect(self._retheme)

        # Auto-check for updates on startup (silent — no popup if up-to-date)
        self._check_for_updates(silent=True)

    def _setup_menubar(self):
        menubar = self.menuBar()

        # File menu
        self._file_menu = menubar.addMenu(tr("menu_file"))
        self._exit_action = QAction(tr("menu_exit"), self)
        self._exit_action.setShortcut("Ctrl+Q")
        self._exit_action.triggered.connect(self.close)
        self._file_menu.addAction(self._exit_action)

        # Tools menu
        self._tools_menu = menubar.addMenu(tr("menu_tools"))

        # Settings menu
        self._settings_menu = menubar.addMenu(tr("menu_settings"))

        # Language submenu
        self._lang_menu = self._settings_menu.addMenu(tr("menu_language"))
        self._lang_group = QActionGroup(self)

        self._zh_action = QAction(tr("lang_chinese"), self)
        self._zh_action.setCheckable(True)
        self._zh_action.setChecked(i18n.language == "zh_CN")
        self._zh_action.triggered.connect(lambda: i18n.set_language("zh_CN"))
        self._lang_group.addAction(self._zh_action)
        self._lang_menu.addAction(self._zh_action)

        self._en_action = QAction(tr("lang_english"), self)
        self._en_action.setCheckable(True)
        self._en_action.setChecked(i18n.language == "en_US")
        self._en_action.triggered.connect(lambda: i18n.set_language("en_US"))
        self._lang_group.addAction(self._en_action)
        self._lang_menu.addAction(self._en_action)

        # Theme submenu
        self._theme_menu = self._settings_menu.addMenu(tr("menu_theme"))
        self._theme_group = QActionGroup(self)
        self._theme_actions: dict[str, QAction] = {}

        for name in theme.theme_names:
            action = QAction(theme.label(name), self)
            action.setCheckable(True)
            action.setChecked(name == theme.name)
            action.triggered.connect(lambda checked, n=name: theme.set_theme(n))
            self._theme_group.addAction(action)
            self._theme_menu.addAction(action)
            self._theme_actions[name] = action

        # Help menu
        self._help_menu = menubar.addMenu(tr("menu_help"))
        self._check_update_action = QAction(tr("menu_check_update"), self)
        self._check_update_action.triggered.connect(lambda: self._check_for_updates(silent=False))
        self._help_menu.addAction(self._check_update_action)
        self._release_history_action = QAction(tr("menu_release_history"), self)
        self._release_history_action.triggered.connect(self._show_release_history)
        self._help_menu.addAction(self._release_history_action)
        self._help_menu.addSeparator()
        self._about_action = QAction(tr("menu_about"), self)
        self._about_action.triggered.connect(self._show_about)
        self._help_menu.addAction(self._about_action)

    def _setup_central(self):
        self._tabs = QTabWidget()
        self.setCentralWidget(self._tabs)

        # Compare tab
        self._compare_widget = CompareWidget()
        self._compare_widget.status_message.connect(self._update_status)
        self._tabs.addTab(self._compare_widget, tr("tab_compare"))

        # MemReport tab
        self._memreport_widget = MemReportWidget()
        self._memreport_widget.status_message.connect(self._update_status)
        self._tabs.addTab(self._memreport_widget, tr("tab_memreport"))

        # UAsset tab
        self._uasset_widget = UAssetWidget()
        self._uasset_widget.status_message.connect(self._update_status)
        self._tabs.addTab(self._uasset_widget, tr("tab_uasset"))

    def _setup_statusbar(self):
        self._statusbar = self.statusBar()
        self._statusbar.showMessage(tr("status_ready"))

    def _update_status(self, msg: str):
        self._statusbar.showMessage(msg)

    def _show_about(self):
        QMessageBox.about(self, tr("about_title"), tr("about_text"))

    # -- Update checking -------------------------------------------------

    def _check_for_updates(self, silent: bool = False):
        from PyQt6.QtWidgets import QApplication
        current = QApplication.applicationVersion()
        self._update_thread = UpdateCheckThread(current, self)
        self._update_thread.update_available.connect(
            lambda tag, url, rels: self._on_update_available(tag, url, current, rels))
        if not silent:
            self._update_thread.no_update.connect(self._on_no_update)
            self._update_thread.check_failed.connect(self._on_check_failed)
        else:
            self._update_thread.no_update.connect(self._store_releases)
        self._update_thread.start()

    def _store_releases(self, releases: list):
        self._cached_releases = releases

    def _on_update_available(self, tag: str, url: str, current: str, releases: list):
        self._cached_releases = releases
        reply = QMessageBox.question(
            self,
            tr("update_available_title"),
            tr("update_available_text").format(tag, current),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl(url))

    def _on_no_update(self, releases: list):
        self._cached_releases = releases
        QMessageBox.information(self, tr("menu_check_update"), tr("update_up_to_date"))

    def _on_check_failed(self, error: str):
        QMessageBox.warning(self, tr("menu_check_update"), tr("update_check_failed").format(error))

    def _show_release_history(self):
        from PyQt6.QtWidgets import QApplication
        current = QApplication.applicationVersion()
        dlg = ReleaseHistoryDialog(current, self)
        dlg.exec()

    def _retheme(self, name: str):
        # Update checkmarks
        for n, action in self._theme_actions.items():
            action.setChecked(n == name)

    def _retranslate(self):
        self.setWindowTitle(tr("app_title"))

        # Menus
        self._file_menu.setTitle(tr("menu_file"))
        self._tools_menu.setTitle(tr("menu_tools"))
        self._settings_menu.setTitle(tr("menu_settings"))
        self._help_menu.setTitle(tr("menu_help"))
        self._lang_menu.setTitle(tr("menu_language"))
        self._theme_menu.setTitle(tr("menu_theme"))

        # Actions
        self._exit_action.setText(tr("menu_exit"))
        self._zh_action.setText(tr("lang_chinese"))
        self._en_action.setText(tr("lang_english"))
        self._check_update_action.setText(tr("menu_check_update"))
        self._release_history_action.setText(tr("menu_release_history"))
        self._about_action.setText(tr("menu_about"))

        # Theme labels
        for name, action in self._theme_actions.items():
            action.setText(theme.label(name))

        # Tabs
        self._tabs.setTabText(0, tr("tab_compare"))
        self._tabs.setTabText(1, tr("tab_memreport"))
        self._tabs.setTabText(2, tr("tab_uasset"))

        # Statusbar
        self._statusbar.showMessage(tr("status_ready"))
