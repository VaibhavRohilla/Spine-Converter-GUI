"""Desktop application bootstrap and dependency composition."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .services import DesktopServices
from .window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("FNX Spine Forge")
    app.setOrganizationName("FNX")
    app.setStyle("Fusion")
    window = MainWindow(DesktopServices())
    window.show()
    return app.exec()
