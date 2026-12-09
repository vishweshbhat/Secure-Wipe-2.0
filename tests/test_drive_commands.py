import pytest

from src import drive_commands as dc
from src.drive_commands import DriveCommandError, SecurityState


class FakeTime:
    """Deterministic clock: sleep advances time, so the started-gate windows
    elapse predictably without real waiting."""

    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(dc, "time", FakeTime())
    monkeypatch.setattr(dc, "require_linux_tools", lambda *a, **k: None)
    monkeypatch.setattr(dc, "SANITIZE_START_CONFIRM_SECONDS", 1.0)
    monkeypatch.setattr(dc, "SANITIZE_START_POLL_SECONDS", 0.5)
    monkeypatch.setattr(dc, "SANITIZE_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(dc, "SANITIZE_POLL_SECONDS", 0.5)
    return monkeypatch


def nvme_log(state, sprog=0):
    labels = {0: "never sanitized", 1: "completed successfully", 2: "in progress", 3: "failed"}
    return {
        "sstat": state, "sprog": sprog, "state": state, "label": labels[state],
        "in_progress": state == 2, "succeeded": state in (1, 4),
        "fraction": min(1.0, sprog / 65536.0),
    }


def _nvme_setup(fast, log_sequence):
    fast.setattr(dc, "nvme_sanitize_capabilities",
                 lambda path: {"block-erase": True, "crypto-erase": True, "sanicap": 0x6})
    fast.setattr(dc, "run", lambda argv, **k: (True, ""))
    seq = iter(log_sequence)
    fast.setattr(dc, "nvme_sanitize_log", lambda path: next(seq))


# --- NVMe status-race: a stale prior status is never mistaken for this op -----

def test_nvme_stale_success_then_real_run(fast):
    # Baseline already "completed" (prior op); must NOT accept it as this op's.
    _nvme_setup(fast, [nvme_log(1), nvme_log(1), nvme_log(2, 32768), nvme_log(1)])
    poll = []
    ok, msg = dc.nvme_sanitize("/dev/nvme0n1", "block-erase", poll=lambda f, m: poll.append(f))
    assert ok and "completed" in msg
    assert poll and all(0.0 <= f <= 1.0 for f in poll)


def test_nvme_stale_failure_does_not_abort_before_start(fast):
    _nvme_setup(fast, [nvme_log(3), nvme_log(3), nvme_log(2, 10000), nvme_log(1)])
    ok, _msg = dc.nvme_sanitize("/dev/nvme0n1", "block-erase")
    assert ok


def test_nvme_never_starts_from_prior_success_is_not_certified(fast):
    # Baseline success, drive silently ignores the command (status never changes).
    _nvme_setup(fast, [nvme_log(1), nvme_log(1), nvme_log(1), nvme_log(1), nvme_log(1)])
    ok, msg = dc.nvme_sanitize("/dev/nvme0n1", "block-erase")
    assert not ok and "could not confirm" in msg.lower()


def test_nvme_fast_crypto_erase_fresh_success(fast):
    # Baseline "never", too fast to observe in-progress, settle reads success.
    _nvme_setup(fast, [nvme_log(0), nvme_log(0), nvme_log(0), nvme_log(0), nvme_log(1)])
    ok, _msg = dc.nvme_sanitize("/dev/nvme0n1", "crypto-erase")
    assert ok


def test_nvme_real_failure_after_start(fast):
    _nvme_setup(fast, [nvme_log(0), nvme_log(2, 5000), nvme_log(3)])
    ok, msg = dc.nvme_sanitize("/dev/nvme0n1", "block-erase")
    assert not ok and "did not succeed" in msg


def test_nvme_refuses_unadvertised_action(fast):
    fast.setattr(dc, "nvme_sanitize_capabilities", lambda path: {"block-erase": False, "sanicap": 0x0})
    with pytest.raises(DriveCommandError, match="SANICAP"):
        dc.nvme_sanitize("/dev/nvme0n1", "block-erase")


# --- ATA status-race ----------------------------------------------------------

def ata_status(**kw):
    base = {"ok": True, "output": "", "in_progress": False, "failed": False,
            "succeeded": False, "percent": None}
    base.update(kw)
    return base


def _ata_setup(fast, status_sequence):
    fast.setattr(dc, "read_security_state", lambda path: SecurityState(supported=True, frozen=False))
    fast.setattr(dc, "run", lambda argv, **k: (True, ""))
    seq = iter(status_sequence)
    fast.setattr(dc, "_ata_sanitize_status", lambda path: next(seq))


def test_ata_stale_then_real_run(fast):
    _ata_setup(fast, [
        ata_status(succeeded=True),               # baseline (prior op complete)
        ata_status(succeeded=True),               # stale, before start
        ata_status(in_progress=True, percent=40),
        ata_status(in_progress=True, percent=100),
        ata_status(succeeded=True),               # genuine completion this op
    ])
    poll = []
    ok, _msg = dc.ata_sanitize("/dev/sdb", "block-erase", poll=lambda f, m: poll.append(f))
    assert ok and 0.4 in poll and 1.0 in poll


def test_ata_never_starts_from_prior_success_not_certified(fast):
    _ata_setup(fast, [ata_status(succeeded=True)] * 5)
    ok, msg = dc.ata_sanitize("/dev/sdb", "block-erase")
    assert not ok and "could not confirm" in msg.lower()


def test_ata_fast_crypto_fresh_success(fast):
    _ata_setup(fast, [
        ata_status(succeeded=False),  # baseline not complete
        ata_status(succeeded=False),
        ata_status(succeeded=False),
        ata_status(succeeded=False),
        ata_status(succeeded=True),   # settle reread: fresh completion
    ])
    ok, _msg = dc.ata_sanitize("/dev/sdb", "crypto-scramble")
    assert ok


def test_ata_fast_path_rejects_stale_when_baseline_unreadable(fast):
    # Baseline read failed, so a lingering prior-success must NOT be attributed
    # to this invocation (the dangerous false-success case).
    _ata_setup(fast, [
        ata_status(ok=False, output="device busy"),  # baseline unreadable
        ata_status(succeeded=True),                   # stale prior success
        ata_status(succeeded=True),
        ata_status(succeeded=True),
        ata_status(succeeded=True),                   # settle reread: still stale
    ])
    ok, msg = dc.ata_sanitize("/dev/sdb", "block-erase")
    assert not ok and "could not confirm" in msg.lower()


def test_ata_status_query_failure(fast):
    _ata_setup(fast, [ata_status(succeeded=True), ata_status(ok=False, output="I/O error")])
    ok, msg = dc.ata_sanitize("/dev/sdb", "block-erase")
    assert not ok and "status query failed" in msg


def test_ata_frozen_drive_refused(fast):
    fast.setattr(dc, "read_security_state", lambda path: SecurityState(supported=True, frozen=True))
    with pytest.raises(DriveCommandError):
        dc.ata_sanitize("/dev/sdb", "block-erase")


# --- ATA sanitize feature-set parsing ----------------------------------------

HDPARM_WITH_SANITIZE = """
ATA device, with non-removable media
Commands/features:
   Enabled Supported:
      *    SANITIZE feature set
      *    BLOCK ERASE EXT command
      *    CRYPTO SCRAMBLE EXT command
Security:
   supported
   not  enabled
"""

HDPARM_WITHOUT_SANITIZE = """
Commands/features:
   Enabled Supported:
      *    SMART feature set
Security:
   supported
"""


def test_parse_sanitize_support_present():
    state = SecurityState()
    dc._parse_sanitize_support(HDPARM_WITH_SANITIZE, state)
    assert state.sanitize_supported
    assert state.sanitize_block_erase_supported
    assert state.sanitize_crypto_supported
    assert not state.sanitize_overwrite_supported


def test_parse_sanitize_support_absent():
    state = SecurityState()
    dc._parse_sanitize_support(HDPARM_WITHOUT_SANITIZE, state)
    assert not state.sanitize_supported
    assert not state.sanitize_block_erase_supported
    assert not state.sanitize_crypto_supported
