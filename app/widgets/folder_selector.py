from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QWidget

from ..i18n import i18n, tr
from .primitives import PathPicker


class FolderSelector(QWidget):
    path_changed = pyqtSignal(str)

    def __init__(self, label_key: str, parent=None):
        super().__init__(parent)
        self._label_key = label_key
        self._picker = PathPicker(tr(label_key), self)
        self._label = self._picker.label
        self._line_edit = self._picker.edit
        self._btn = self._picker.browse_button
        self._picker.path_changed.connect(self.path_changed)

        from PyQt6.QtWidgets import QHBoxLayout
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._picker)

        self._retranslate()
        i18n.language_changed.connect(self._retranslate)

    def path(self) -> str:
        return self._picker.path()

    def set_path(self, path: str):
        self._picker.set_path(path)

    def _retranslate(self, _lang: str = ""):
        self._label.setText(tr(self._label_key))
        self._picker.set_placeholder(tr("select_folder"))
        self._picker.set_browse_text(tr("browse"))
