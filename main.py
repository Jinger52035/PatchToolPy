import sys
import os

# Ensure the project root is on the path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtWidgets import QApplication
from app.main_window import MainWindow
from app.theme import theme
from app.version import __version__


def main():
    app = QApplication(sys.argv)
    app.setOrganizationName("PatchToolPy")
    app.setApplicationName("PatchTool")
    app.setApplicationVersion(__version__)
    theme.load_settings()
    theme.apply(app)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
