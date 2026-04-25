from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from ..i18n import i18n, tr
from ..theme import theme


class FolderSelector(QWidget):
    path_changed = pyqtSignal(str)

    def __init__(self, label_key: str, parent=None):
        super().__init__(parent)
        self._label_key = label_key

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._label = QLabel(tr(label_key))
        self._label.setFixedWidth(80)
        self._apply_label_style()

        self._line_edit = QLineEdit()
        self._line_edit.setPlaceholderText(tr("select_folder"))
        self._line_edit.setReadOnly(True)

        self._btn = QPushButton(tr("browse"))
        self._btn.setProperty("class", "secondary")
        self._btn.setFixedWidth(90)
        self._btn.clicked.connect(self._browse)

        layout.addWidget(self._label)
        layout.addWidget(self._line_edit, 1)
        layout.addWidget(self._btn)

        i18n.language_changed.connect(self._retranslate)
        theme.theme_changed.connect(self._retheme)

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, tr("select_folder"))
        if path:
            self._line_edit.setText(path)
            self.path_changed.emit(path)

    def path(self) -> str:
        return self._line_edit.text()

    def set_path(self, path: str):
        self._line_edit.setText(path)
        self.path_changed.emit(path)

    def _apply_label_style(self):
        self._label.setStyleSheet(f"font-weight: bold; font-size: 13px; color: {theme.c('accent')};")

    def _retheme(self, name: str):
        self._apply_label_style()

    def _retranslate(self):
        self._label.setText(tr(self._label_key))
        self._line_edit.setPlaceholderText(tr("select_folder"))
        self._btn.setText(tr("browse"))
