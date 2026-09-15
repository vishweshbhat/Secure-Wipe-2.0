"""Vendor drive commands: ATA security, HPA/DCO, and NVMe sanitize.

These reach below the block abstraction that ordinary reads and writes see,
which is what NIST SP 800-88 Rev. 1 requires for a Purge on flash media
(Table A-8) and for sanitizing areas an overwrite cannot address.

Every routine here shells out to hdparm or nvme-cli and is Linux-only. None of
it has been exercised against real hardware in this repository; see the
Limitations section of the README.
"""

import json
import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, asdict, field

HDPARM = "hdparm"
NVME = "nvme"
# hdparm requires this flag for operations that reconfigure or erase a drive.
HDPARM_CONFIRM = "--yes-i-know-what-i-am-doing"

DEFAULT_SECURITY_PASSWORD = "ByteShift"
SANITIZE_POLL_SECONDS = 5


class DriveCommandError(RuntimeError):
    """A drive command failed or is unavailable."""


def tool_available(name):
    return shutil.which(name) is not None


def require_linux_tools(*names):
    """Explain precisely what is missing rather than failing obscurely."""
    if platform.system() != "Linux":
        raise DriveCommandError(
            f"Drive commands are Linux-only; this is {platform.system()}."
        )
    missing = [name for name in names if not tool_available(name)]
    if missing:
        raise DriveCommandError(
            f"Required tool(s) not installed: {', '.join(missing)}. "
            "Install with: sudo apt install hdparm nvme-cli"
        )


def run(argv, timeout=120):
    """Run a command, returning (ok, combined output)."""
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError:
        return False, f"{argv[0]} is not installed on this system"
    except subprocess.TimeoutExpired:
        return False, f"{argv[0]} timed out after {timeout}s"
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    return result.returncode == 0, output


# --- ATA security state (freeze lock) --------------------------------------


@dataclass
class SecurityState:
    """The ATA Security feature set state reported by `hdparm -I`."""

    supported: bool = False
    enabled: bool = False
    locked: bool = False
    frozen: bool = False
    enhanced_erase_supported: bool = False
    erase_minutes: int = 0
    enhanced_erase_minutes: int = 0
    raw: str = ""

    @property
    def erase_blocked(self):
        return self.frozen or self.locked

    def explain(self):
        if not self.supported:
            return "The drive does not report ATA Security feature set support."
        if self.locked:
            return (
                "The drive is LOCKED by an existing ATA password. It must be "
                "unlocked with that password before it can be erased."
            )
        if self.frozen:
            return (
                "The drive is FROZEN. The BIOS issued SECURITY FREEZE LOCK at "
                "power-on, so the drive will reject security commands until it "
                "is power-cycled independently of a reboot."
            )
        return "The drive will accept ATA security commands."

    def as_dict(self):
        data = asdict(self)
        data.pop("raw", None)
        return data


def _parse_security_block(text):
    """Read the indented Security: section of `hdparm -I` output."""
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip().startswith("Security:"))
    except StopIteration:
        return None

    state = SecurityState(raw=text)
    for line in lines[start + 1 :]:
        if line and not line.startswith((" ", "\t")):
            break
        stripped = line.strip()
        if not stripped:
            continue

        negated = stripped.startswith("not")
        flag = stripped[3:].strip() if negated else stripped

        if flag == "supported":
            state.supported = not negated
        elif flag == "enabled":
            state.enabled = not negated
        elif flag == "locked":
            state.locked = not negated
        elif flag == "frozen":
            state.frozen = not negated
        elif flag.startswith("supported: enhanced erase"):
            state.enhanced_erase_supported = not negated

        enhanced = re.search(r"(\d+)\s*min\s+for\s+ENHANCED\s+SECURITY\s+ERASE", stripped, re.I)
        if enhanced:
            state.enhanced_erase_minutes = int(enhanced.group(1))
        plain = re.search(r"(\d+)\s*min\s+for\s+SECURITY\s+ERASE\s+UNIT", stripped, re.I)
        if plain:
            state.erase_minutes = int(plain.group(1))

    return state


def read_security_state(device_path):
    """Query the ATA security state, including whether the drive is frozen."""
    require_linux_tools(HDPARM)
    ok, output = run([HDPARM, "-I", device_path])
    if not ok:
        raise DriveCommandError(f"hdparm -I failed: {output}")
    state = _parse_security_block(output)
    if state is None:
        raise DriveCommandError(
            f"{device_path} did not report an ATA Security section. It may be "
            "an NVMe device, or behind a USB bridge that does not pass ATA "
            "commands through."
        )
    return state


UNFREEZE_INSTRUCTIONS = """A frozen drive must be power-cycled without rebooting the machine. Options,
in order of preference:

  1. Suspend to RAM and resume. Most firmware does not re-issue SECURITY
     FREEZE LOCK on resume. ByteShift can attempt this for you.

  2. Hot-plug the drive. With the machine running, unplug the SATA *data*
     cable, then the *power* cable, wait a few seconds, and reconnect power
     first, then data. The drive re-initializes unfrozen.

  3. Move the drive to a different controller. Some HBAs and add-in cards do
     not freeze attached drives.

  4. Check BIOS/UEFI for a security-freeze or "HDD Security" setting.

USB-SATA bridges frequently drop ATA security commands entirely. If the drive
is in an external enclosure, connect it to a motherboard SATA port instead."""


def attempt_unfreeze(device_path, seconds=5):
    """Suspend to RAM briefly so the drive re-initializes unfrozen.

    Returns (unfrozen, message). Needs rtcwake and a working S3 state; if the
    machine does not resume cleanly this does nothing and the operator falls
    back to hot-plugging.
    """
    require_linux_tools(HDPARM)
    if not tool_available("rtcwake"):
        return False, "rtcwake is not installed; use the hot-plug method instead."

    ok, output = run(["rtcwake", "-m", "mem", "-s", str(seconds)], timeout=seconds + 120)
    if not ok:
        return False, f"Suspend to RAM failed: {output}"

    time.sleep(2)
    try:
        state = read_security_state(device_path)
    except DriveCommandError as exc:
        return False, str(exc)

    if state.frozen:
        return False, "The drive is still frozen after resume; hot-plug it instead."
    return True, "The drive is no longer frozen."


# --- Hidden areas: HPA and DCO ---------------------------------------------


@dataclass
class HiddenAreas:
    """Capacity-restricting configuration that hides part of the media.

    Table A-5 Notes: these should be reset before sanitization, because even a
    dedicated sanitize command may leave them affecting verification.
    """

    hpa_supported: bool = False
    hpa_enabled: bool = False
    current_max_sectors: int = 0
    native_max_sectors: int = 0
    dco_supported: bool = False
    dco_real_max_sectors: int = 0
    notes: list = field(default_factory=list)

    @property
    def dco_restricting(self):
        return bool(
            self.dco_real_max_sectors
            and self.native_max_sectors
            and self.dco_real_max_sectors > self.native_max_sectors
        )

    @property
    def present(self):
        return self.hpa_enabled or self.dco_restricting

    @property
    def hidden_sectors(self):
        visible = self.current_max_sectors
        real = self.dco_real_max_sectors or self.native_max_sectors
        return max(0, real - visible) if visible and real else 0

    def summary(self):
        if not self.present:
            return "No HPA or DCO restriction detected."
        parts = []
        if self.hpa_enabled:
            parts.append(
                f"HPA enabled ({self.current_max_sectors:,} of "
                f"{self.native_max_sectors:,} sectors addressable)"
            )
        if self.dco_restricting:
            parts.append(
                f"DCO restricting capacity (real max {self.dco_real_max_sectors:,} "
                f"sectors vs native {self.native_max_sectors:,})"
            )
        hidden_gb = self.hidden_sectors * 512 / 1024 ** 3
        return "; ".join(parts) + f". Approximately {hidden_gb:.2f} GB is hidden."

    def as_dict(self):
        data = asdict(self)
        data["hidden_sectors"] = self.hidden_sectors
        data["summary"] = self.summary()
        return data


def detect_hidden_areas(device_path):
    """Detect an HPA or a capacity-restricting DCO on an ATA device."""
    require_linux_tools(HDPARM)
    areas = HiddenAreas()

    ok, output = run([HDPARM, "-N", device_path])
    if ok:
        match = re.search(r"max sectors\s*=\s*(\d+)/(\d+)", output)
        if match:
            areas.hpa_supported = True
            areas.current_max_sectors = int(match.group(1))
            areas.native_max_sectors = int(match.group(2))
            if "HPA is enabled" in output:
                areas.hpa_enabled = True
            elif areas.current_max_sectors < areas.native_max_sectors:
                areas.hpa_enabled = True
        if "invalid" in output.lower():
            areas.notes.append(f"hdparm reported an invalid HPA setting: {output.strip()}")
    else:
        areas.notes.append(f"HPA query failed: {output}")

    ok, output = run([HDPARM, "--dco-identify", device_path])
    if ok:
        areas.dco_supported = True
        match = re.search(r"Real max sectors:\s*(\d+)", output)
        if match:
            areas.dco_real_max_sectors = int(match.group(1))
    else:
        areas.notes.append(f"DCO query unavailable: {output}")

    return areas


def reset_hidden_areas(device_path, areas=None):
    """Restore the drive to its full native capacity.

    DCO is restored first because it caps the native max that the HPA reset
    then targets. Returns (ok, list of actions taken).
    """
    require_linux_tools(HDPARM)
    areas = areas or detect_hidden_areas(device_path)
    actions = []

    if areas.dco_restricting:
        ok, output = run([HDPARM, HDPARM_CONFIRM, "--dco-restore", device_path], timeout=300)
        actions.append(f"DCO restore: {'ok' if ok else 'FAILED'} - {output or 'no output'}")
        if not ok:
            return False, actions

    if areas.hpa_enabled and areas.native_max_sectors:
        ok, output = run(
            [HDPARM, HDPARM_CONFIRM, "-N", f"p{areas.native_max_sectors}", device_path],
            timeout=300,
        )
        actions.append(f"HPA reset: {'ok' if ok else 'FAILED'} - {output or 'no output'}")
        if not ok:
            return False, actions

    after = detect_hidden_areas(device_path)
    actions.append(f"After reset: {after.summary()}")
    return not after.present, actions


# --- ATA sanitize and security erase ---------------------------------------


def ata_secure_erase(device_path, password=DEFAULT_SECURITY_PASSWORD, enhanced=True):
    """ATA SECURITY ERASE UNIT (Table A-5, Purge option 2).

    Only a Clear on flash media, per the Table A-8 notes.
    """
    require_linux_tools(HDPARM)
    state = read_security_state(device_path)
    if state.erase_blocked:
        raise DriveCommandError(state.explain() + "\n\n" + UNFREEZE_INSTRUCTIONS)
    if not state.supported:
        raise DriveCommandError(f"{device_path} does not support ATA Security commands.")

    ok, output = run(
        [HDPARM, "--user-master", "u", "--security-set-pass", password, device_path]
    )
    if not ok:
        return False, f"Could not set the ATA security password: {output}"

    mode = (
        "--security-erase-enhanced"
        if enhanced and state.enhanced_erase_supported
        else "--security-erase"
    )
    ok, output = run(
        [HDPARM, "--user-master", "u", mode, password, device_path], timeout=None
    )
    if ok:
        return True, f"{mode} completed. {output}".strip()

    # Leave no password set on a drive that failed to erase.
    run([HDPARM, "--user-master", "u", "--security-disable", password, device_path])
    return False, f"{mode} failed: {output}"


def ata_sanitize(device_path, action="block-erase", poll=None):
    """ATA SANITIZE block erase or crypto scramble (Table A-8, Purge)."""
    require_linux_tools(HDPARM)
    flags = {
        "block-erase": "--sanitize-block-erase",
        "crypto-scramble": "--sanitize-crypto-scramble",
        "overwrite": "--sanitize-overwrite",
    }
    if action not in flags:
        raise DriveCommandError(f"Unknown ATA sanitize action: {action}")

    state = read_security_state(device_path)
    if state.frozen:
        raise DriveCommandError(state.explain() + "\n\n" + UNFREEZE_INSTRUCTIONS)

    ok, output = run([HDPARM, HDPARM_CONFIRM, flags[action], device_path])
    if not ok:
        return False, f"ATA sanitize {action} failed to start: {output}"

    return _poll_ata_sanitize(device_path, poll, f"ATA sanitize {action}")


def _poll_ata_sanitize(device_path, poll, label, timeout=24 * 3600):
    """Wait for an asynchronous ATA sanitize to report completion."""
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        ok, output = run([HDPARM, "--sanitize-status", device_path])
        last = output
        lowered = output.lower()
        if not ok:
            return False, f"{label}: status query failed: {output}"
        if "sanitize operation in progress" in lowered or "sd_state: 0x2" in lowered:
            match = re.search(r"(\d+(?:\.\d+)?)\s*%", output)
            if poll and match:
                poll(float(match.group(1)) / 100.0, f"{label}: {match.group(1)}% complete")
            time.sleep(SANITIZE_POLL_SECONDS)
            continue
        if "failed" in lowered:
            return False, f"{label} reported failure: {output}"
        return True, f"{label} completed. {output}".strip()
    return False, f"{label} did not complete within {timeout}s. Last status: {last}"


# --- NVMe ------------------------------------------------------------------

NVME_SANITIZE_ACTIONS = {
    "exit-failure": 1,
    "block-erase": 2,
    "overwrite": 3,
    "crypto-erase": 4,
}

# Sanitize Capabilities (SANICAP) bits, NVMe Base Specification.
SANICAP_CRYPTO_ERASE = 1 << 0
SANICAP_BLOCK_ERASE = 1 << 1
SANICAP_OVERWRITE = 1 << 2

_SSTAT_LABELS = {
    0: "never sanitized",
    1: "last sanitize completed successfully",
    2: "sanitize in progress",
    3: "last sanitize failed",
    4: "last sanitize completed with forced deallocation",
}


def _nvme_json(argv):
    ok, output = run(argv + ["--output-format=json"])
    if ok:
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass
    return None


def nvme_sanitize_capabilities(device_path):
    """Which NVMe sanitize actions the controller advertises via SANICAP."""
    require_linux_tools(NVME)
    payload = _nvme_json([NVME, "id-ctrl", device_path])
    sanicap = None

    if payload is not None:
        sanicap = payload.get("sanicap")
    if sanicap is None:
        ok, output = run([NVME, "id-ctrl", device_path])
        if not ok:
            raise DriveCommandError(f"nvme id-ctrl failed: {output}")
        match = re.search(r"sanicap\s*:\s*(0x[0-9a-fA-F]+|\d+)", output)
        if not match:
            raise DriveCommandError("Could not read SANICAP from nvme id-ctrl output.")
        raw = match.group(1)
        sanicap = int(raw, 16) if raw.startswith("0x") else int(raw)

    sanicap = int(sanicap)
    return {
        "sanicap": sanicap,
        "crypto-erase": bool(sanicap & SANICAP_CRYPTO_ERASE),
        "block-erase": bool(sanicap & SANICAP_BLOCK_ERASE),
        "overwrite": bool(sanicap & SANICAP_OVERWRITE),
    }


def nvme_sanitize_log(device_path):
    """Current sanitize status and progress from the NVMe sanitize log page."""
    require_linux_tools(NVME)
    payload = _nvme_json([NVME, "sanitize-log", device_path])
    sstat = sprog = None

    if payload is not None:
        sstat = payload.get("sstat")
        sprog = payload.get("sprog")
    if sstat is None:
        ok, output = run([NVME, "sanitize-log", device_path])
        if not ok:
            raise DriveCommandError(f"nvme sanitize-log failed: {output}")
        status = re.search(r"SSTAT\)?\s*:\s*(0x[0-9a-fA-F]+|\d+)", output)
        progress = re.search(r"SPROG\)?\s*:\s*(0x[0-9a-fA-F]+|\d+)", output)
        if not status:
            raise DriveCommandError("Could not parse the NVMe sanitize log.")
        sstat = int(status.group(1), 0)
        sprog = int(progress.group(1), 0) if progress else 0

    sstat = int(sstat)
    sprog = int(sprog or 0)
    state = sstat & 0x7
    return {
        "sstat": sstat,
        "sprog": sprog,
        "state": state,
        "label": _SSTAT_LABELS.get(state, f"unknown status {state}"),
        "in_progress": state == 2,
        "succeeded": state in (1, 4),
        "fraction": min(1.0, sprog / 65536.0),
    }


def nvme_sanitize(device_path, action="block-erase", poll=None, timeout=24 * 3600):
    """Issue an NVMe Sanitize operation and wait for it to complete.

    Sanitize is preferred over Format NVM: it explicitly covers unmapped and
    over-provisioned areas, survives a controller reset, and reports progress.
    """
    require_linux_tools(NVME)
    if action not in NVME_SANITIZE_ACTIONS:
        raise DriveCommandError(f"Unknown NVMe sanitize action: {action}")

    capabilities = nvme_sanitize_capabilities(device_path)
    if not capabilities.get(action):
        supported = [k for k in ("block-erase", "crypto-erase", "overwrite") if capabilities.get(k)]
        raise DriveCommandError(
            f"The controller does not advertise {action} in SANICAP "
            f"(0x{capabilities['sanicap']:x}). Supported: "
            f"{', '.join(supported) if supported else 'none'}."
        )

    ok, output = run(
        [NVME, "sanitize", device_path, "--sanact", str(NVME_SANITIZE_ACTIONS[action])]
    )
    if not ok:
        return False, f"NVMe sanitize {action} failed to start: {output}"

    deadline = time.time() + timeout
    while time.time() < deadline:
        log = nvme_sanitize_log(device_path)
        if log["in_progress"]:
            if poll:
                poll(log["fraction"], f"NVMe sanitize {action}: {log['fraction'] * 100:.1f}%")
            time.sleep(SANITIZE_POLL_SECONDS)
            continue
        if log["succeeded"]:
            return True, f"NVMe sanitize {action} completed ({log['label']})."
        return False, f"NVMe sanitize {action} did not succeed: {log['label']}."

    return False, f"NVMe sanitize {action} did not complete within {timeout}s."


def nvme_format(device_path, secure_erase_setting=1):
    """NVMe Format NVM with user data erase (1) or cryptographic erase (2)."""
    require_linux_tools(NVME)
    ok, output = run(
        [NVME, "format", device_path, f"--ses={secure_erase_setting}", "--force"],
        timeout=3600,
    )
    return ok, output or "completed"
