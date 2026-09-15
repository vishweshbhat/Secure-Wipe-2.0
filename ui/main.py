import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMainWindow, QStackedWidget, QToolBar

from src.nist import STANDARD, TOOL_IDENTIFIER

from home_page import HomePage
from navigation import NavigationBar
from settings_page import SettingsPage
from theme import STYLESHEET
from verify_page import VerifyPage


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{TOOL_IDENTIFIER} - Media Sanitization ({STANDARD})")
        self.setMinimumSize(760, 780)
        self.setStyleSheet(STYLESHEET)

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        self.home_page = HomePage()
        self.verify_page = VerifyPage()
        self.settings_page = SettingsPage()
        for page in (self.home_page, self.verify_page, self.settings_page):
            self.stack.addWidget(page)

        self.nav_widget = NavigationBar()
        toolbar = QToolBar()
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.addWidget(self.nav_widget)
        self.addToolBar(Qt.TopToolBarArea, toolbar)

        self.nav_widget.home_clicked.connect(lambda: self.stack.setCurrentIndex(0))
        self.nav_widget.verify_clicked.connect(self.go_to_verify)
        self.nav_widget.settings_clicked.connect(self.go_to_settings)

    def go_to_verify(self):
        outcome = self.home_page.last_outcome
        if outcome is not None and outcome.pre_wipe_hash:
            self.verify_page.set_verification_hash(outcome.pre_wipe_hash)
        self.stack.setCurrentIndex(1)

    def go_to_settings(self):
        self.settings_page.refresh()
        self.stack.setCurrentIndex(2)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ByteShift")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
