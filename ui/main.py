import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from src.nist import STANDARD, TOOL_IDENTIFIER

import theme
from home_page import HomePage
from navigation import Sidebar
from settings_page import SettingsPage
from verify_page import VerifyPage


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{TOOL_IDENTIFIER} - Media Sanitization ({STANDARD})")
        self.setWindowIcon(theme.icon("shield-check", theme.ACCENT, 32))
        self.setMinimumSize(1120, 720)
        self.resize(1360, 880)

        central = QWidget()
        central.setObjectName("content")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(central)

        self.sidebar = Sidebar()
        layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.home_page = HomePage()
        self.verify_page = VerifyPage()
        self.settings_page = SettingsPage()
        for page in (self.home_page, self.verify_page, self.settings_page):
            self.stack.addWidget(page)

        self.sidebar.page_selected.connect(self.show_page)
        self.settings_page.keys_changed.connect(self.sidebar.refresh_status)

    def closeEvent(self, event):
        if self.home_page.worker is None and self.verify_page.worker is None:
            event.accept()
            return
        reply = QMessageBox.warning(
            self,
            "A job is still running",
            "Closing now stops it part-way. A drive being wiped is left partly "
            "overwritten, nothing is verified, and no certificate is issued.\n\n"
            "Close ByteShift anyway?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            event.ignore()
            return
        # The worker thread is mid-write and cannot be cancelled cleanly; end
        # the process rather than let Qt abort on a running QThread.
        os._exit(1)

    def show_page(self, index):
        if index == 1:
            outcome = self.home_page.last_outcome
            if outcome is not None and outcome.pre_wipe_hash:
                self.verify_page.set_verification_hash(outcome.pre_wipe_hash)
        elif index == 2:
            self.settings_page.refresh()
        self.sidebar.select(index)
        self.sidebar.refresh_status()
        self.stack.setCurrentIndex(index)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ByteShift")
    app.setOrganizationName("ByteShift")
    theme.apply(app)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
