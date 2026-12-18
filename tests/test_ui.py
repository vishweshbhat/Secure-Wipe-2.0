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


def test_auto_tile_resolves_on_linux(window, monkeypatch):
    import home_page
    from src import nist, wipe_engine

    nvme = Device(
        path=r"\\.\PhysicalDrive7", name="PhysicalDrive7", model="NVMe SSD",
        size=512 * 1024**3, media_type=MediaType.FLASH, bus="NVMe",
        is_system=False, is_boot=False, mountpoints=[],
    )
    monkeypatch.setattr(home_page, "list_devices", lambda: [nvme])
    monkeypatch.setattr(home_page, "IS_LINUX", True)
    monkeypatch.setattr(home_page.platform, "system", lambda: "Linux")
    monkeypatch.setattr(wipe_engine.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        home_page.wipe_engine, "probe_drive_capabilities",
        lambda device: wipe_engine.DriveCapabilities(
            device.path, device.bus, "nvme", nvme={"block-erase": True, "sanicap": 0x2}
        ),
    )
    page = window.home_page
    page.target_group.select("device")
    page._refresh_devices()
    page.device_group.select(nvme)

    datas = [data for _tile, data in page.method_group.tiles()]
    assert nist.AUTO_PURGE in datas
    page.method_group.select(nist.AUTO_PURGE)
    assert page._auto_recommendation.ok
    assert page._auto_recommendation.method_key == nist.NVME_SANITIZE_BLOCK_ERASE.key
    _desc, method, _job = page._build_job()
    assert method.key == nist.AUTO_PURGE.key  # engine resolves it at run time


def test_no_auto_tile_for_usb_bridge(window, monkeypatch):
    import home_page
    from src import nist

    monkeypatch.setattr(home_page, "IS_LINUX", True)
    monkeypatch.setattr(home_page.platform, "system", lambda: "Linux")
    page = window.home_page
    page.target_group.select("device")
    page._refresh_devices()
    page.device_group.select(PEN_DRIVE)  # bus "USB" -> no pass-through
    datas = [data for _tile, data in page.method_group.tiles()]
    assert nist.AUTO_PURGE not in datas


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


def test_job_keeps_system_awake_and_reports_timing(window, sandbox, monkeypatch):
    import home_page

    calls = []
    monkeypatch.setattr(home_page, "keep_system_awake", calls.append)
    page = window.home_page
    target = sandbox / "evidence.bin"
    target.write_bytes(os.urandom(50_000))
    page.target_group.select("file")
    page.path_edit.setText(str(target))
    page.run_sanitization()
    _wait_for(page)
    assert calls == [True, False]
    assert page.timing_label.text().startswith("Took ")


def test_progress_shows_elapsed_and_time_left(window, monkeypatch):
    import home_page

    page = window.home_page
    clock = [1000.0]
    monkeypatch.setattr(home_page.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(home_page, "keep_system_awake", lambda enabled: None)
    page._set_running(True)
    clock[0] += 30
    page._on_progress(0.25, "Pass 1 of 1: zeros  ·  40.0 MB/s")
    assert page.timing_label.text() == "Elapsed 0:30   ·   about 1:30 left"
    assert "MB/s" in page.status_label.text()
    page._set_running(False)


def test_closing_mid_job_asks_first(window, monkeypatch):
    from PySide6.QtGui import QCloseEvent
    import main

    window.home_page.worker = object()
    monkeypatch.setattr(main.QMessageBox, "warning", lambda *a, **k: main.QMessageBox.No)
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    window.home_page.worker = None


def test_certificate_details_fold_away(window):
    page = window.home_page
    page._show_certificate_fields(True)
    page.fields["operator_name"].setText("A. Examiner")
    page.fields["property_number"].setText("ASSET-0042")
    page._show_certificate_fields(False)
    assert not page.cert_box.isVisibleTo(page)
    assert page.cert_toggle.text() == "Edit"
    assert "A. Examiner" in page.cert_summary.text()
    assert "ASSET-0042" in page.cert_summary.text()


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


def test_startup_scan_is_used_once_then_rescans(app, sandbox, monkeypatch):
    import home_page
    import main

    def must_not_scan():
        raise AssertionError("the start-up scan should have been used")

    monkeypatch.setattr(home_page, "list_devices", must_not_scan)
    win = main.MainWindow(prefetched=([PEN_DRIVE], None))
    try:
        assert win.home_page.devices == [PEN_DRIVE]
        monkeypatch.setattr(home_page, "list_devices", lambda: [SYSTEM_DISK])
        win.home_page._refresh_devices()  # Rescan button: a fresh listing
        assert win.home_page.devices == [SYSTEM_DISK]
    finally:
        win.close()


def test_startup_scan_failure_is_reported_not_raised(app, sandbox, monkeypatch):
    import main

    win = main.MainWindow(prefetched=([], RuntimeError("Get-Disk failed")))
    try:
        assert win.home_page.devices == []
    finally:
        win.close()


def test_intro_video_next_to_the_exe_wins(monkeypatch, tmp_path):
    import intro

    monkeypatch.setattr(intro, "BASE_DIR", str(tmp_path))
    bundled = intro.intro_video_path()
    assert bundled is not None and bundled.endswith(os.path.join("assets", "intro.mp4"))

    (tmp_path / "intro.mp4").write_bytes(b"")  # empty: ignored
    assert intro.intro_video_path() == bundled
    (tmp_path / "intro.mp4").write_bytes(b"not really a video")
    assert intro.intro_video_path() == str(tmp_path / "intro.mp4")


def test_intro_finishes_exactly_once(app):
    pytest.importorskip("PySide6.QtMultimedia")
    import intro

    screen = intro.IntroScreen(intro.intro_video_path())
    ended = []
    screen.finished.connect(lambda: ended.append(True))
    screen._finish()  # end of video
    screen._finish()  # a late click or the safety timer
    assert ended == [True]
    screen.deleteLater()


def test_helper_commands_never_open_a_console(monkeypatch):
    import subprocess

    from src import device

    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

    monkeypatch.setattr(device.subprocess, "run", fake_run)
    device._run("Get-Disk")
    assert seen["stdin"] is subprocess.DEVNULL
    assert seen["creationflags"] == device.NO_WINDOW
    assert device.NO_WINDOW == getattr(subprocess, "CREATE_NO_WINDOW", 0)
