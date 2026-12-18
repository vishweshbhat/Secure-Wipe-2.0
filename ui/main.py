import os
import sys
import threading

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from src.nist import STANDARD, TOOL_IDENTIFIER

import intro
import theme
from home_page import HomePage
from navigation import Sidebar
from settings_page import SettingsPage
from verify_page import VerifyPage


class MainWindow(QMainWindow):
    def __init__(self, prefetched=None):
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
        self.home_page = HomePage(prefetched=prefetched)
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


def _selftest():
    """Headless smoke test of a packaged build: exercise the heavy libraries
    (cryptography, reportlab) end to end without opening a window.

    Run the executable with --selftest; prints a line and exits 0 on success.
    """
    import tempfile

    from src import keys as key_store
    from src import nist, reports, wipe_engine

    with tempfile.TemporaryDirectory() as work:
        key_store.DEFAULT_KEY_DIR = os.path.join(work, "keys")
        reports.REPORTS_DIR = os.path.join(work, "reports")
        key_store.generate_keypair(key_size=2048)
        target = os.path.join(work, "scratch.bin")
        with open(target, "wb") as handle:
            handle.write(os.urandom(4096))
        outcome = wipe_engine.sanitize_file(target, dry_run=True)
        json_path, pdf_path, _doc = reports.generate_certificate(outcome)
        valid = reports.verify_certificate(json_path)[0]
        ok = valid and os.path.getsize(pdf_path) > 0 and len(nist.METHODS) == 8
    print(f"selftest: {'PASS' if ok else 'FAIL'} - {nist.TOOL_IDENTIFIER}, cert signed={valid}")
    return 0 if ok else 1


class DeviceScan(threading.Thread):
    """List drives in the background while the intro plays.

    Listing runs PowerShell or lsblk and takes a second or two; done on the GUI
    thread it would freeze the intro video. The result is handed to HomePage,
    which uses it for its first listing instead of scanning again.
    """

    def __init__(self):
        super().__init__(daemon=True)
        self.devices, self.error = [], None

    def run(self):
        from src.device import list_devices

        try:
            self.devices = list_devices()
        except Exception as exc:  # shown in the drive list, as a normal scan would
            self.error = exc

    def result(self):
        self.join()
        return self.devices, self.error


def main():
    if "--selftest" in sys.argv:
        return _selftest()
    app = QApplication(sys.argv)
    app.setApplicationName("ByteShift")
    app.setOrganizationName("ByteShift")
    theme.apply(app)

    scan = DeviceScan()
    scan.start()
    opened = {}

    def open_main():
        window = MainWindow(prefetched=scan.result())
        window.show()
        opened["window"] = window
        return window

    video = None if "--no-intro" in sys.argv else intro.intro_video_path()
    if video is None or not intro.multimedia_available():
        open_main()
        return app.exec()

    screen = intro.IntroScreen(video)

    def intro_finished():
        if scan.is_alive():  # video shorter than the scan: hold the last frame
            QTimer.singleShot(40, intro_finished)
            return
        window = open_main()
        screen.fade_out()
        QTimer.singleShot(intro.FADE_MS + 50, window.activateWindow)

    screen.finished.connect(intro_finished)
    screen.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
