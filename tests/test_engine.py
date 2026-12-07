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
