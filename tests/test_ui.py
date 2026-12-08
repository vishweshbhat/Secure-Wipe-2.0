import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEventLoop, QSettings, QTimer
from PySide6.QtWidgets import QApplication

from src.device import Device
from src.nist import Category, MediaType

PEN_DRIVE = Device(
    path=r"\\.\PhysicalDrive9", name="PhysicalDrive9", model="Test Pen Drive",
    size=16 * 1024**3, media_type=MediaType.UNKNOWN, bus="USB",
    is_system=False, is_boot=False, removable=True, mountpoints=["F:"],
)
SYSTEM_DISK = Device(
    path=r"\\.\PhysicalDrive8", name="PhysicalDrive8", model="System SSD",
    size=512 * 1024**3, media_type=MediaType.FLASH, bus="NVMe",
    is_system=True, is_boot=True, mountpoints=["C:"],
)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    import theme

    # Keep remembered operator details out of the real user profile.
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("qsettings")))
    application = QApplication.instance() or QApplication([])
    application.setOrganizationName("ByteShift")
    application.setApplicationName("ByteShift")
    theme.apply(application)
    return application


@pytest.fixture
def window(app, sandbox, monkeypatch):
    import home_page
    import main

    monkeypatch.setattr(home_page, "list_devices", lambda: [SYSTEM_DISK, PEN_DRIVE])
    win = main.MainWindow()
    yield win
    win.close()


def _wait_for(page):
    while page.worker is not None:
        loop = QEventLoop()
        QTimer.singleShot(50, loop.quit)
        loop.exec()


def test_pages_switch(window):
    for index in (1, 2, 0):
        window.show_page(index)
        assert window.stack.currentIndex() == index
        assert window.sidebar.buttons[index].isChecked()


def test_system_disk_is_never_selectable(window):
    page = window.home_page
    page.target_group.select("device")
    tiles = {device.path: tile for tile, device in page.device_group.tiles()}
    assert not tiles[SYSTEM_DISK.path].isEnabled()
    assert page.device_group.current() is PEN_DRIVE
    assert page.dismount_btn.isVisibleTo(page)
    assert page.media_combo.isEnabled(), "USB media type must be settable by the operator"


def test_methods_follow_media_type(window):
    page = window.home_page
    page.target_group.select("device")
    page.media_combo.setCurrentIndex(page.media_combo.findData(MediaType.FLASH))
    methods = [method for _tile, method in page.method_group.tiles()]
    assert methods and all(m.category is Category.CLEAR or "Linux" in m.platforms for m in methods)
    assert "Table A-8" in page.method_notice.text.text()


def test_file_simulation_issues_certificate_and_keeps_file(window, sandbox):
    page = window.home_page
    target = sandbox / "evidence.bin"
    target.write_bytes(os.urandom(50_000))
    page.target_group.select("file")
    page.path_edit.setText(str(target))
    page.run_sanitization()
    _wait_for(page)
    assert page.last_outcome.success and page.last_outcome.dry_run
    assert target.exists()
    assert page.verdict.title.text() == "Simulation passed"
    assert os.path.exists(page.last_pdf)


def test_protected_key_is_unlocked_before_a_job(window, sandbox, monkeypatch, tmp_path):
    import widgets
    from src import keys as key_store

    key_dir = str(tmp_path / "protected-keys")
    key_store.generate_keypair(key_dir=key_dir, key_size=2048, passphrase="correct horse battery staple")
    monkeypatch.setattr(key_store, "DEFAULT_KEY_DIR", key_dir)
    key_store.lock()

    answers = iter(["wrong passphrase", "correct horse battery staple"])
    monkeypatch.setattr(widgets.PassphraseDialog, "exec", lambda self: widgets.QDialog.Accepted)
    monkeypatch.setattr(widgets.PassphraseDialog, "passphrase", lambda self: next(answers))

    page = window.home_page
    target = sandbox / "evidence.bin"
    target.write_bytes(os.urandom(50_000))
    page.target_group.select("file")
    page.path_edit.setText(str(target))
    page.run_sanitization()
    _wait_for(page)
    assert key_store.is_unlocked()
    assert page.verdict.title.text() == "Simulation passed"
    key_store.lock()


def test_live_file_wipe_requires_confirmation(window, sandbox, monkeypatch):
    import widgets

    page = window.home_page
    target = sandbox / "evidence.bin"
    target.write_bytes(os.urandom(50_000))
    page.target_group.select("file")
    page.path_edit.setText(str(target))
    page.mode.set_index(1)

    monkeypatch.setattr(widgets.ConfirmDialog, "ask", classmethod(lambda cls, *a: False))
    page.run_sanitization()
    assert page.worker is None and target.exists()

    monkeypatch.setattr(widgets.ConfirmDialog, "ask", classmethod(lambda cls, *a: True))
    page.run_sanitization()
    _wait_for(page)
    assert page.last_outcome.verified
    assert not target.exists()
    assert page.verdict.title.text() == "Sanitization verified"
