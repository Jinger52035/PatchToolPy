from PyQt6.QtCore import Qt, QTimer, QSettings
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
        self._close_pending = False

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
        self._open_compare_action = QAction(tr("tab_compare"), self)
        self._open_compare_action.triggered.connect(self.open_compare_tab)
        self._tools_menu.addAction(self._open_compare_action)
        self._open_memreport_action = QAction(tr("tab_memreport"), self)
        self._open_memreport_action.triggered.connect(self.open_memreport_tab)
        self._tools_menu.addAction(self._open_memreport_action)
        self._open_uasset_action = QAction(tr("tab_uasset"), self)
        self._open_uasset_action.triggered.connect(self.open_uasset_tab)
        self._tools_menu.addAction(self._open_uasset_action)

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
        self._tabs.setProperty("uiRole", "appTabs")
        self._tabs.setTabsClosable(True)
        self._tabs.tabCloseRequested.connect(self._close_tool_tab)
        self.setCentralWidget(self._tabs)
        self._compare_widget = None
        self._memreport_widget = None
        self._uasset_widget = None

        # Open all three tabs by default
        self.open_compare_tab()
        self.open_memreport_tab()
        self.open_uasset_tab()
        self._tabs.setCurrentIndex(0)

    def _open_or_select_tab(self, attr_name, widget_type, title):
        widget = getattr(self, attr_name)
        if widget is None:
            widget = widget_type()
            if hasattr(widget, "status_message"):
                widget.status_message.connect(self._update_status)
            if hasattr(widget, "close_ready"):
                widget.close_ready.connect(self._retry_close_after_uasset)
            setattr(self, attr_name, widget)
            self._tabs.addTab(widget, title)
        self._tabs.setCurrentWidget(widget)
        return widget

    def open_compare_tab(self):
        return self._open_or_select_tab("_compare_widget", CompareWidget, tr("tab_compare"))

    def open_memreport_tab(self):
        return self._open_or_select_tab("_memreport_widget", MemReportWidget, tr("tab_memreport"))

    def open_uasset_tab(self):
        return self._open_or_select_tab("_uasset_widget", UAssetWidget, tr("tab_uasset"))

    def _close_tool_tab(self, index: int):
        widget = self._tabs.widget(index)
        if widget is None:
            return
        if widget is self._compare_widget:
            self._compare_widget = None
        elif widget is self._memreport_widget:
            self._memreport_widget = None
        elif widget is self._uasset_widget:
            self._uasset_widget = None
        self._tabs.removeTab(index)
        widget.deleteLater()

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
        if getattr(self, "_update_thread", None) is not None and self._update_thread.isRunning():
            return
        self._update_silent = silent
        self._update_thread = UpdateCheckThread(current, self)
        self._update_thread.finished.connect(
            lambda: QTimer.singleShot(0, self._retry_close_when_ready))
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

        # For silent startup checks: only prompt once per discovered version
        if self._update_silent:
            settings = QSettings()
            last_notified = settings.value("update/last_notified_tag", "")
            if last_notified == tag:
                return
            settings.setValue("update/last_notified_tag", tag)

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
        self._open_compare_action.setText(tr("tab_compare"))
        self._open_memreport_action.setText(tr("tab_memreport"))
        self._open_uasset_action.setText(tr("tab_uasset"))
        self._zh_action.setText(tr("lang_chinese"))
        self._en_action.setText(tr("lang_english"))
        self._check_update_action.setText(tr("menu_check_update"))
        self._release_history_action.setText(tr("menu_release_history"))
        self._about_action.setText(tr("menu_about"))

        # Theme labels
        for name, action in self._theme_actions.items():
            action.setText(theme.label(name))

        # Dynamic tabs
        for widget, title in (
            (self._compare_widget, tr("tab_compare")),
            (self._memreport_widget, tr("tab_memreport")),
            (self._uasset_widget, tr("tab_uasset")),
        ):
            if widget is not None:
                index = self._tabs.indexOf(widget)
                if index >= 0:
                    self._tabs.setTabText(index, title)

        # Statusbar
        self._statusbar.showMessage(tr("status_ready"))

    def closeEvent(self, event):
        """Wait for owned background threads before destroying the window."""
        uasset_ready = (
            self._uasset_widget is None
            or self._uasset_widget.begin_close()
        )
        update_thread = getattr(self, "_update_thread", None)
        update_ready = update_thread is None or not update_thread.isRunning()
        if uasset_ready and update_ready:
            self._close_pending = False
            event.accept()
            return
        self._close_pending = True
        event.ignore()

    def _retry_close_after_uasset(self):
        self._retry_close_when_ready()

    def _retry_close_when_ready(self):
        if not self._close_pending:
            return
        update_thread = getattr(self, "_update_thread", None)
        if update_thread is not None and update_thread.isRunning():
            return
        if self._uasset_widget is not None and not self._uasset_widget.begin_close():
            return
        QTimer.singleShot(0, self.close)
