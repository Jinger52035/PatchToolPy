from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr


class Surface(QFrame):
    def __init__(self, parent=None, *, role: str = "surface"):
        super().__init__(parent)
        self.setProperty("uiRole", role)


class PageHeader(QWidget):
    def __init__(self, title: str = "", subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setProperty("uiRole", "pageHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setProperty("uiRole", "title")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setProperty("uiRole", "muted")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setVisible(bool(subtitle))
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.subtitle_label)
        layout.addLayout(text_layout, 1)

        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 0, 0, 0)
        self.actions.setSpacing(8)
        layout.addLayout(self.actions)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def set_subtitle(self, subtitle: str) -> None:
        self.subtitle_label.setText(subtitle)
        self.subtitle_label.setVisible(bool(subtitle))

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget)


class EmptyState(QWidget):
    def __init__(self, title: str = "", description: str = "", parent=None):
        super().__init__(parent)
        self.setProperty("uiRole", "emptyState")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.addStretch(1)

        self.title_label = QLabel(title)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setProperty("uiRole", "emptyTitle")
        layout.addWidget(self.title_label)

        self.description_label = QLabel(description)
        self.description_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.description_label.setWordWrap(True)
        self.description_label.setProperty("uiRole", "muted")
        layout.addWidget(self.description_label)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        self.actions.addStretch(1)
        layout.addLayout(self.actions)
        self.actions.addStretch(1)
        layout.addStretch(1)

    def add_action(self, widget: QWidget) -> None:
        self.actions.insertWidget(self.actions.count() - 1, widget)

    def set_text(self, title: str, description: str) -> None:
        self.title_label.setText(title)
        self.description_label.setText(description)


class StatusTag(QLabel):
    def __init__(self, text: str = "", status: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setProperty("uiRole", "statusTag")
        self.set_status(status)

    def set_status(self, status: str) -> None:
        self.setProperty("status", status)
        self.style().unpolish(self)
        self.style().polish(self)


class SegmentedControl(QWidget):
    selection_changed = pyqtSignal(object)

    def __init__(self, options: Iterable[tuple[object, str]], parent=None):
        super().__init__(parent)
        self.setProperty("uiRole", "segmented")
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._values: dict[QToolButton, object] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)
        for index, (value, text) in enumerate(options):
            button = QToolButton()
            button.setText(text)
            button.setCheckable(True)
            button.setProperty("segmentPosition", "first" if index == 0 else "middle")
            self._group.addButton(button)
            self._values[button] = value
            layout.addWidget(button)
        buttons = self._group.buttons()
        if buttons:
            buttons[-1].setProperty("segmentPosition", "last" if len(buttons) > 1 else "only")
            buttons[0].setChecked(True)
        self._group.buttonClicked.connect(
            lambda button: self.selection_changed.emit(self._values[button]))

    def set_value(self, value: object) -> None:
        for button, candidate in self._values.items():
            if candidate == value:
                button.setChecked(True)
                return

    def value(self):
        button = self._group.checkedButton()
        return self._values.get(button)

    def buttons(self) -> list[QToolButton]:
        return self._group.buttons()


class PathPicker(QWidget):
    path_changed = pyqtSignal(str)

    def __init__(self, label: str = "", parent=None, *, read_only: bool = True):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.label = QLabel(label)
        self.label.setProperty("uiRole", "fieldLabel")
        self.edit = QLineEdit()
        self.edit.setReadOnly(read_only)
        self.edit.textChanged.connect(self.path_changed)
        self.browse_button = QToolButton()
        self.browse_button.setProperty("uiRole", "iconButton")
        self.browse_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.browse_button.clicked.connect(self._browse)

        layout.addWidget(self.label)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.browse_button)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("select_folder"))
        if path:
            self.set_path(path)

    def path(self) -> str:
        return self.edit.text()

    def set_path(self, path: str) -> None:
        self.edit.setText(path)

    def set_placeholder(self, text: str) -> None:
        self.edit.setPlaceholderText(text)

    def set_browse_text(self, text: str) -> None:
        self.browse_button.setToolTip(text)
        self.browse_button.setAccessibleName(text)


def configure_icon_button(
    button: QToolButton | QPushButton,
    tooltip: str,
    icon: QIcon | None = None,
) -> None:
    button.setProperty("uiRole", "iconButton")
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    if icon is not None:
        button.setIcon(icon)
