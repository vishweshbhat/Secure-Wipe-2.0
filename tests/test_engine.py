import json
import os

import pytest

from src import nist, reports, verify, wipe_engine
from src.device import Device, SafetyError, assert_safe_target, dismount_volumes
from src.nist import MediaType


def _write(path, size=200_000):
    data = os.urandom(size)
    path.write_bytes(data)
    return data


def test_file_dry_run_leaves_file_untouched(tmp_path):
    target = tmp_path / "evidence.bin"
    data = _write(target)
    outcome = wipe_engine.sanitize_file(str(target), dry_run=True)
    assert outcome.success and outcome.dry_run
    assert not outcome.verified
    assert target.read_bytes() == data


@pytest.mark.parametrize("method", [m.key for m in nist.OVERWRITE_METHODS])
def test_live_file_wipe_verifies_then_deletes(tmp_path, method):
    target = tmp_path / "evidence.bin"
    _write(target, 1_234_567)
    outcome = wipe_engine.sanitize_file(str(target), method_key=method, dry_run=False)
    assert outcome.success, outcome.error
    assert outcome.verified
    assert outcome.verification.bytes_checked == 1_234_567
    assert outcome.bytes_written == 1_234_567 * nist.METHODS[method].passes
    assert not target.exists()


def test_folder_wipe_removes_every_file(tmp_path):
    root = tmp_path / "case"
    (root / "nested").mkdir(parents=True)
    for name in ("a.txt", "b.bin", "nested/c.dat"):
        _write(root / name, 10_000)
    outcomes = wipe_engine.sanitize_folder(str(root), dry_run=False)
    combined = wipe_engine.aggregate_outcomes(
        str(root), outcomes, nist.DEFAULT_METHOD, MediaType.UNKNOWN, False
    )
    assert combined.success and combined.verified
    assert not any(path.is_file() for path in root.rglob("*"))


def test_certificate_is_signed_and_detects_tampering(sandbox):
    target = sandbox / "evidence.bin"
    _write(target)
    outcome = wipe_engine.sanitize_file(str(target), dry_run=False)
    json_path, pdf_path, _document = reports.generate_certificate(outcome)
    assert os.path.getsize(pdf_path) > 0
    assert reports.verify_certificate(json_path)[0]

    with open(json_path, encoding="utf-8") as handle:
        document = json.load(handle)
    document["certificate"]["sanitization"]["result"] = "Failed"
    valid, message = reports.verify_certificate(document)
    assert not valid and "does not match" in message


@pytest.mark.parametrize("length", [4096, 512 * 2_000_003, 123_009_761_280])
def test_sampling_reads_on_disks_are_sector_aligned(length):
    # Raw Windows disk handles reject unaligned reads; disk sizes are whole sectors.
    for offset, size in verify.sample_locations(length):
        assert offset % verify.SECTOR == 0
        assert size % verify.SECTOR == 0


@pytest.mark.parametrize("length", [4096, 1_000_000, 512 * 2_000_003, 123_009_761_280])
def test_sampling_covers_ten_percent_within_bounds(length):
    locations = verify.sample_locations(length)
    assert all(offset + size <= length for offset, size in locations)
    covered = sum(size for _offset, size in locations)
    assert covered / length >= 0.10
    assert locations[0][0] == 0
    assert locations[-1][0] + locations[-1][1] == length


def test_sampling_verification_of_zeroed_target(tmp_path):
    target = tmp_path / "zeros.img"
    target.write_bytes(b"\x00" * 512 * 4000)
    assert wipe_engine.verify_only(str(target)).passed
    target.write_bytes(b"\x00" * 512 * 3999 + b"\x01" * 512)
    assert not wipe_engine.verify_only(str(target)).passed


def test_verify_only_refuses_empty_target(tmp_path):
    target = tmp_path / "empty.img"
    target.write_bytes(b"")
    with pytest.raises(OSError):
        wipe_engine.verify_only(str(target))


def _usb(**overrides):
    fields = dict(
        path="/dev/sdz", model="Pen drive", size=8 * 1024**3, removable=True,
        is_system=False, is_boot=False, mountpoints=[],
    )
    fields.update(overrides)
    return Device(**fields)


@pytest.mark.parametrize(
    "device, reason",
    [
        (_usb(is_system=None), "Cannot confirm"),
        (_usb(is_system=True, is_boot=True), "system/boot disk"),
        (_usb(hosts_tool=True), "ByteShift installation"),
        (_usb(mountpoints=["/run/live/medium"]), "live boot media"),
        (_usb(mountpoints=None), "Could not determine"),
        (_usb(mountpoints=["E:"]), "mounted filesystems"),
    ],
)
def test_safety_guard_refuses_unsafe_targets(device, reason):
    with pytest.raises(SafetyError, match=reason):
        assert_safe_target(device)


@pytest.mark.parametrize(
    "device",
    [_usb(is_system=True, is_boot=True, mountpoints=["C:"]), _usb(hosts_tool=True, mountpoints=["E:"])],
)
def test_dismount_refuses_system_and_tool_disks(device):
    with pytest.raises(SafetyError):
        dismount_volumes(device)


def test_operator_media_type_applies_when_drive_does_not_report_one(monkeypatch):
    device = _usb(media_type=MediaType.UNKNOWN)
    monkeypatch.setattr(wipe_engine, "find_device", lambda _path: device)
    monkeypatch.setattr(wipe_engine, "assert_safe_target", lambda *_a, **_k: None)
    outcome = wipe_engine.sanitize_device(device.path, dry_run=True, media_type=MediaType.FLASH)
    assert outcome.success and outcome.dry_run
    assert outcome.media_type is MediaType.FLASH
    assert nist.FLASH_OVERWRITE_CAVEAT in outcome.caveats


def test_detected_media_type_is_not_overridden(monkeypatch):
    device = _usb(media_type=MediaType.MAGNETIC)
    monkeypatch.setattr(wipe_engine, "find_device", lambda _path: device)
    monkeypatch.setattr(wipe_engine, "assert_safe_target", lambda *_a, **_k: None)
    outcome = wipe_engine.sanitize_device(device.path, dry_run=True, media_type=MediaType.FLASH)
    assert outcome.media_type is MediaType.MAGNETIC


# --- bus-aware method selection (bug #3) --------------------------------------

@pytest.mark.parametrize(
    "bus, media, expected_absent",
    [
        ("nvme", MediaType.FLASH, nist.ATA_SANITIZE_BLOCK_ERASE.key),
        ("sata", MediaType.FLASH, nist.NVME_SANITIZE_BLOCK_ERASE.key),
    ],
)
def test_methods_for_excludes_wrong_bus(bus, media, expected_absent):
    keys = [m.key for m in nist.methods_for(media, "Linux", bus=bus)]
    assert expected_absent not in keys


def test_methods_for_usb_is_overwrite_only():
    keys = {m.key for m in nist.methods_for(MediaType.FLASH, "Linux", bus="usb")}
    assert keys == {m.key for m in nist.OVERWRITE_METHODS}


# --- Auto Purge selection (pure recommender) ----------------------------------

def _linux(monkeypatch):
    monkeypatch.setattr(wipe_engine.platform, "system", lambda: "Linux")


@pytest.mark.parametrize(
    "bus, media, nvme, security, expected",
    [
        ("nvme", MediaType.FLASH, {"block-erase": True, "sanicap": 0x2}, None, nist.NVME_SANITIZE_BLOCK_ERASE.key),
        ("nvme", MediaType.FLASH, {"block-erase": False, "crypto-erase": True, "sanicap": 0x1}, None, nist.NVME_SANITIZE_CRYPTO_ERASE.key),
        ("nvme", MediaType.FLASH, {"block-erase": False, "crypto-erase": False, "sanicap": 0x0}, None, nist.NVME_FORMAT.key),
    ],
)
def test_recommend_nvme(monkeypatch, bus, media, nvme, security, expected):
    _linux(monkeypatch)
    device = _usb(bus=bus, media_type=media)
    caps = wipe_engine.DriveCapabilities(device.path, bus, nist.bus_transport(bus), nvme=nvme)
    rec = wipe_engine.recommend_purge_method(device, caps, media)
    assert rec.ok and rec.method_key == expected


def _security(**kw):
    from src.drive_commands import SecurityState
    return SecurityState(**kw)


def test_recommend_sata_flash_block_erase(monkeypatch):
    _linux(monkeypatch)
    device = _usb(bus="sata", media_type=MediaType.FLASH)
    caps = wipe_engine.DriveCapabilities(
        device.path, "sata", "ata",
        security=_security(supported=True, sanitize_supported=True, sanitize_block_erase_supported=True),
    )
    rec = wipe_engine.recommend_purge_method(device, caps, MediaType.FLASH)
    assert rec.ok and rec.method_key == nist.ATA_SANITIZE_BLOCK_ERASE.key


def test_recommend_sata_flash_without_sanitize_is_unavailable(monkeypatch):
    _linux(monkeypatch)
    device = _usb(bus="sata", media_type=MediaType.FLASH)
    caps = wipe_engine.DriveCapabilities(device.path, "sata", "ata", security=_security(supported=True))
    rec = wipe_engine.recommend_purge_method(device, caps, MediaType.FLASH)
    assert not rec.ok and "Clear" in rec.reason_unavailable


def test_recommend_magnetic_secure_erase(monkeypatch):
    _linux(monkeypatch)
    device = _usb(bus="sata", media_type=MediaType.MAGNETIC)
    caps = wipe_engine.DriveCapabilities(
        device.path, "sata", "ata",
        security=_security(supported=True, enhanced_erase_supported=True),
    )
    rec = wipe_engine.recommend_purge_method(device, caps, MediaType.MAGNETIC)
    assert rec.ok and rec.method_key == nist.ATA_SECURE_ERASE.key


def test_recommend_usb_bridge_unavailable(monkeypatch):
    _linux(monkeypatch)
    device = _usb(bus="usb", media_type=MediaType.FLASH)
    rec = wipe_engine.recommend_purge_method(device, wipe_engine.DriveCapabilities(device.path, "usb", None), MediaType.FLASH)
    assert not rec.ok and "bridge" in rec.reason_unavailable.lower()


def test_recommend_never_picks_secure_erase_for_flash(monkeypatch):
    _linux(monkeypatch)
    device = _usb(bus="sata", media_type=MediaType.FLASH)
    caps = wipe_engine.DriveCapabilities(device.path, "sata", "ata", security=_security(supported=True))
    rec = wipe_engine.recommend_purge_method(device, caps, MediaType.FLASH)
    assert rec.method_key != nist.ATA_SECURE_ERASE.key  # Clear-only on flash


def test_probe_does_nothing_off_linux(monkeypatch):
    monkeypatch.setattr(wipe_engine.platform, "system", lambda: "Windows")
    monkeypatch.setattr(wipe_engine.drive_commands, "nvme_sanitize_capabilities",
                        lambda *a: (_ for _ in ()).throw(AssertionError("probed on Windows")))
    caps = wipe_engine.probe_drive_capabilities(_usb(bus="nvme"))
    assert not caps.probed


# --- engine dispatch: bus guard, Auto resolution, family verification ---------

def _drive(monkeypatch, tmp_path, bus, media, content, nvme=None, security=None):
    from src.wipe_engine import PreflightResult
    path = tmp_path / "disk.img"
    path.write_bytes(content)
    device = Device(path=str(path), model="Disk", size=len(content), media_type=media,
                    bus=bus, is_system=False, is_boot=False, mountpoints=[])
    monkeypatch.setattr(wipe_engine.platform, "system", lambda: "Linux")
    monkeypatch.setattr(wipe_engine, "assert_safe_target", lambda *a, **k: None)
    monkeypatch.setattr(wipe_engine, "find_device", lambda _p: device)
    monkeypatch.setattr(wipe_engine, "run_preflight",
                        lambda *a, **k: PreflightResult(device_path=device.path, nvme_capabilities=nvme, security=security))
    return device


def _fake_erase(fill):
    def erase(path, *a, **k):
        with open(path, "r+b") as handle:
            length = os.path.getsize(path)
            handle.seek(0)
            handle.write(fill(length))
        return True, "completed"
    return erase


def test_bus_guard_refuses_wrong_bus(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "sata", MediaType.FLASH, b"\x00" * 100_000)
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.NVME_SANITIZE_BLOCK_ERASE.key, dry_run=True
    )
    assert not outcome.success and "cannot run on" in outcome.error


def test_block_erase_blank_ssd_verifies(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, b"\x00" * 600_000)
    monkeypatch.setattr(wipe_engine.drive_commands, "nvme_sanitize", _fake_erase(lambda n: b"\x00" * n))
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.NVME_SANITIZE_BLOCK_ERASE.key, dry_run=False
    )
    assert outcome.success and outcome.verified  # regression: blank SSD must pass


def test_block_erase_with_data_verifies(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, os.urandom(600_000))
    monkeypatch.setattr(wipe_engine.drive_commands, "nvme_sanitize", _fake_erase(lambda n: b"\x00" * n))
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.NVME_SANITIZE_BLOCK_ERASE.key, dry_run=False
    )
    assert outcome.success and outcome.verified


def test_crypto_erase_blank_is_inconclusive_not_certified(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, b"\x00" * 600_000)
    monkeypatch.setattr(wipe_engine.drive_commands, "nvme_sanitize", _fake_erase(lambda n: os.urandom(n)))
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.NVME_SANITIZE_CRYPTO_ERASE.key, dry_run=False
    )
    assert not outcome.success and not outcome.verified
    assert outcome.verification.inconclusive and "inconclusive" in outcome.error.lower()


def test_crypto_erase_with_data_verifies(monkeypatch, tmp_path):
    # Large enough that sampling yields sparse (non-merged) informative regions,
    # as on a real multi-GB SSD; a tiny device collapses to one merged sample.
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, os.urandom(16 * 1024 * 1024))
    monkeypatch.setattr(wipe_engine.drive_commands, "nvme_sanitize", _fake_erase(lambda n: os.urandom(n)))
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.NVME_SANITIZE_CRYPTO_ERASE.key, dry_run=False
    )
    assert outcome.success and outcome.verified


def test_auto_resolves_to_concrete_method(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, b"\x00" * 600_000,
                    nvme={"block-erase": True, "sanicap": 0x2})
    outcome = wipe_engine.sanitize_device(device.path, method_key=nist.AUTO_PURGE.key, dry_run=True)
    assert outcome.success and outcome.dry_run
    assert outcome.method.key == nist.NVME_SANITIZE_BLOCK_ERASE.key
    assert outcome.category is nist.Category.PURGE


def test_auto_fails_closed_without_capability(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, b"\x00" * 600_000, nvme=None)
    outcome = wipe_engine.sanitize_device(device.path, method_key=nist.AUTO_PURGE.key, dry_run=True)
    assert not outcome.success and "Auto Purge" in outcome.error


def test_failed_auto_outcome_builds_certificate(monkeypatch, tmp_path):
    # A blocked/failed Auto run keeps the unresolved auto key; outcome.method and
    # certificate generation must not crash on it.
    device = _drive(monkeypatch, tmp_path, "nvme", MediaType.FLASH, b"\x00" * 600_000, nvme=None)
    outcome = wipe_engine.sanitize_device(device.path, method_key=nist.AUTO_PURGE.key, dry_run=True)
    assert not outcome.success
    assert outcome.method is nist.AUTO_PURGE  # no KeyError
    document = reports.build_certificate(outcome)
    assert document["sanitization"]["method_used"] == nist.AUTO_PURGE.label


def test_recommend_ata_unknown_media_refuses(monkeypatch):
    # ATA Secure Erase is a Purge only on confirmed magnetic media; UNKNOWN must
    # not resolve to it (it would be Clear on flash, sold as Purge).
    monkeypatch.setattr(wipe_engine.platform, "system", lambda: "Linux")
    device = _usb(bus="sata", media_type=MediaType.UNKNOWN)
    caps = wipe_engine.DriveCapabilities(device.path, "sata", "ata", security=_security(supported=True))
    rec = wipe_engine.recommend_purge_method(device, caps, MediaType.UNKNOWN)
    assert not rec.ok and "unknown" in rec.reason_unavailable.lower()


def test_secure_erase_with_data_verifies_by_change(monkeypatch, tmp_path):
    # ATA Secure Erase has no guaranteed uniform readback; a non-uniform result
    # on a drive that held data must verify (by change), not be a false failure.
    device = _drive(monkeypatch, tmp_path, "sata", MediaType.MAGNETIC, os.urandom(16 * 1024 * 1024))
    monkeypatch.setattr(wipe_engine.drive_commands, "ata_secure_erase", _fake_erase(lambda n: os.urandom(n)))
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.ATA_SECURE_ERASE.key, dry_run=False
    )
    assert outcome.success and outcome.verified


def test_secure_erase_blank_is_inconclusive(monkeypatch, tmp_path):
    device = _drive(monkeypatch, tmp_path, "sata", MediaType.MAGNETIC, b"\x00" * 600_000)
    monkeypatch.setattr(wipe_engine.drive_commands, "ata_secure_erase", _fake_erase(lambda n: b"\x00" * n))
    outcome = wipe_engine.sanitize_device(
        device.path, method_key=nist.ATA_SECURE_ERASE.key, dry_run=False
    )
    assert not outcome.success and outcome.verification.inconclusive
