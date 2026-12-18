"""Storage device discovery, media typing and target safety guards.

Media type drives which Appendix A table applies, so it is recorded on every
certificate. The system/boot flags exist to keep the tool from sanitizing the
machine it is running from.
"""

import ctypes
import json
import os
import platform
import subprocess
from dataclasses import dataclass, asdict

from src.nist import MediaType

SYSTEM = platform.system()

# Run helper commands (PowerShell, mountvol) without a console window. The
# packaged app has no console of its own, so Windows would otherwise flash a
# new one for every call. 0 on other platforms, where the flag does not exist.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class SafetyError(RuntimeError):
    """Raised when a requested target fails a safety guard."""


# Mountpoints used by live-boot images for the medium they booted from.
# A disk mounted at one of these is the stick ByteShift is running from.
LIVE_MEDIA_MOUNTPOINTS = (
    "/run/live/medium",
    "/lib/live/mount/medium",
    "/run/initramfs/live",
    "/run/archiso/bootmnt",
    "/cdrom",
)


@dataclass
class Device:
    path: str
    name: str = ""
    model: str = ""
    serial: str = ""
    size: int = 0
    media_type: MediaType = MediaType.UNKNOWN
    bus: str = ""
    # None means detection failed; guards treat that as unsafe.
    is_system: object = None
    is_boot: object = None
    removable: bool = False
    # None means the mount state could not be determined.
    mountpoints: object = None
    hosts_tool: bool = False

    @property
    def size_human(self):
        size = float(self.size)
        for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
            if size < 1024 or unit == "PB":
                return f"{size:.1f} {unit}"
            size /= 1024

    @property
    def is_live_media(self):
        if not self.mountpoints:
            return False
        return any(
            point == live or point.startswith(live + "/")
            for point in self.mountpoints
            for live in LIVE_MEDIA_MOUNTPOINTS
        )

    def label(self):
        flags = []
        if self.is_system or self.is_boot:
            flags.append("SYSTEM")
        if self.hosts_tool or self.is_live_media:
            flags.append("BOOT MEDIA")
        elif self.mountpoints:
            flags.append("mounted")
        if self.removable:
            flags.append("removable")
        suffix = f" [{', '.join(flags)}]" if flags else ""
        model = self.model or self.name
        return f"{self.path} - {model} ({self.size_human}, {self.media_type.value}){suffix}"

    def as_dict(self):
        data = asdict(self)
        data["media_type"] = self.media_type.value
        data["size_human"] = self.size_human
        return data


def _run(command, shell_exe=None):
    executable = shell_exe or ("powershell.exe" if SYSTEM == "Windows" else "/bin/sh")
    if SYSTEM == "Windows":
        argv = [executable, "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        argv = [executable, "-c", command]
    result = subprocess.run(
        argv, capture_output=True, text=True, timeout=60,
        stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "device query failed")
    return result.stdout


_WINDOWS_DISK_QUERY = """
Get-Disk | Select-Object Number,
  @{N='FriendlyName';E={[string]$_.FriendlyName}},
  @{N='SerialNumber';E={[string]$_.SerialNumber}},
  @{N='Size';E={[uint64]$_.Size}},
  @{N='BusType';E={[string]$_.BusType}},
  @{N='IsSystem';E={[bool]$_.IsSystem}},
  @{N='IsBoot';E={[bool]$_.IsBoot}} | ConvertTo-Json -Depth 3
"""

_WINDOWS_PHYSICAL_QUERY = """
Get-PhysicalDisk | Select-Object
  @{N='DeviceId';E={[string]$_.DeviceId}},
  @{N='MediaType';E={[string]$_.MediaType}} | ConvertTo-Json -Depth 3
"""


def _as_list(raw):
    payload = json.loads(raw or "[]")
    if isinstance(payload, dict):
        return [payload]
    return payload or []


def _windows_media_type(raw, bus):
    value = (raw or "").strip().lower()
    if value == "ssd":
        return MediaType.FLASH
    if value == "hdd":
        return MediaType.MAGNETIC
    if value == "scm":
        return MediaType.FLASH
    if (bus or "").strip().lower() in ("nvme", "usb"):
        return MediaType.FLASH if bus.lower() == "nvme" else MediaType.UNKNOWN
    return MediaType.UNKNOWN


def _list_windows():
    disks = _as_list(_run(_WINDOWS_DISK_QUERY))
    try:
        media_by_id = {
            str(p.get("DeviceId")): p.get("MediaType")
            for p in _as_list(_run(_WINDOWS_PHYSICAL_QUERY))
        }
    except (RuntimeError, ValueError):
        media_by_id = {}

    mounts = _windows_mount_map()
    tool_disk = _windows_disk_hosting(_tool_install_path())

    devices = []
    for entry in disks:
        bus = entry.get("BusType", "")
        number = entry.get("Number")
        raw_media = media_by_id.get(str(number))
        devices.append(
            Device(
                path=f"\\\\.\\PhysicalDrive{number}",
                name=f"PhysicalDrive{number}",
                model=entry.get("FriendlyName", ""),
                serial=(entry.get("SerialNumber") or "").strip(),
                size=int(entry.get("Size") or 0),
                media_type=_windows_media_type(raw_media, bus),
                bus=bus,
                is_system=bool(entry.get("IsSystem")),
                is_boot=bool(entry.get("IsBoot")),
                removable=bus.lower() == "usb",
                mountpoints=None if mounts is None else mounts.get(int(number), []),
                hosts_tool=tool_disk is not None and int(number) == tool_disk,
            )
        )
    return devices


def _tool_install_path():
    """A path inside this ByteShift installation, used to find its own disk."""
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _windows_disk_hosting(path):
    """Disk number backing a filesystem path, or None if it cannot be resolved."""
    drive = os.path.splitdrive(os.path.abspath(path))[0].rstrip(":")
    if not drive:
        return None
    try:
        output = _run(
            f"(Get-Partition -DriveLetter {drive} -ErrorAction Stop).DiskNumber"
        ).strip()
    except RuntimeError:
        return None
    return int(output.splitlines()[0]) if output.strip().isdigit() else None


def _windows_mount_map():
    """Disk number -> drive letters and access paths currently mounted."""
    query = """
    Get-Partition | Where-Object { $_.DriveLetter -or $_.AccessPaths } |
      Select-Object DiskNumber,
        @{N='DriveLetter';E={[string]$_.DriveLetter}},
        @{N='AccessPaths';E={@($_.AccessPaths) -join '|'}} | ConvertTo-Json -Depth 3
    """
    mounts = {}
    try:
        for entry in _as_list(_run(query)):
            number = entry.get("DiskNumber")
            if number is None:
                continue
            points = mounts.setdefault(int(number), [])
            # PowerShell reports a NUL character for partitions with no letter.
            letter = (entry.get("DriveLetter") or "").strip().strip("\x00")
            if letter.isalpha():
                points.append(f"{letter}:")
            for access in (entry.get("AccessPaths") or "").split("|"):
                access = access.strip().rstrip("\\")
                if access and not access.startswith("\\\\?\\") and access not in points:
                    points.append(access)
    except (RuntimeError, ValueError):
        return None
    return mounts


def _linux_mount_map():
    """Disk kernel name -> every mountpoint on it, including partitions."""
    try:
        payload = json.loads(_run("lsblk -J -o NAME,TYPE,MOUNTPOINT"))
    except (RuntimeError, ValueError):
        return None

    mounts = {}

    def walk(node, disk):
        point = node.get("mountpoint")
        if point:
            mounts.setdefault(disk, []).append(point)
        for child in node.get("children", []) or []:
            walk(child, disk)

    for entry in payload.get("blockdevices", []):
        if entry.get("type") != "disk":
            continue
        name = entry.get("name", "")
        mounts.setdefault(name, [])
        walk(entry, name)
    return mounts


def _linux_disk_hosting(path):
    """Disk kernel name backing a filesystem path."""
    try:
        source = _run(f"findmnt -n -o SOURCE --target {path!r}").strip().splitlines()
        if not source:
            return ""
        device = source[0].strip()
        if not device.startswith("/dev/"):
            return ""
        parent = _run(f"lsblk -no PKNAME {device} 2>/dev/null || true").strip()
        return parent.splitlines()[0].strip() if parent else os.path.basename(device)
    except (RuntimeError, IndexError):
        return ""


def _linux_root_disk():
    """The kernel name of the disk backing the root filesystem."""
    try:
        output = _run("findmnt -n -o SOURCE /")
        source = output.strip()
        if not source:
            return ""
        name = _run(f"lsblk -no PKNAME {source} 2>/dev/null || true").strip()
        return name.splitlines()[0].strip() if name else os.path.basename(source)
    except Exception:
        return ""


def _list_linux():
    payload = json.loads(
        _run("lsblk -J -b -d -o NAME,PATH,TYPE,SIZE,MODEL,SERIAL,ROTA,RM,TRAN")
    )
    root_disk = _linux_root_disk()
    mounts = _linux_mount_map()
    tool_disk = _linux_disk_hosting(_tool_install_path())

    devices = []
    for entry in payload.get("blockdevices", []):
        if entry.get("type") != "disk":
            continue
        rotational = entry.get("rota")
        transport = (entry.get("tran") or "").lower()
        if rotational in (True, 1, "1"):
            media = MediaType.MAGNETIC
        elif rotational in (False, 0, "0"):
            media = MediaType.FLASH
        elif transport == "nvme":
            media = MediaType.FLASH
        else:
            media = MediaType.UNKNOWN

        name = entry.get("name", "")
        is_system = bool(root_disk) and name == root_disk
        devices.append(
            Device(
                path=entry.get("path") or f"/dev/{name}",
                name=name,
                model=(entry.get("model") or "").strip(),
                serial=(entry.get("serial") or "").strip(),
                size=int(entry.get("size") or 0),
                media_type=media,
                bus=transport,
                # Without a resolvable root disk the flag stays unknown so the
                # guard fails closed rather than assuming the disk is safe.
                is_system=is_system if root_disk else None,
                is_boot=is_system if root_disk else None,
                removable=entry.get("rm") in (True, 1, "1"),
                mountpoints=None if mounts is None else mounts.get(name, []),
                hosts_tool=bool(tool_disk) and name == tool_disk,
            )
        )
    return devices


def list_devices():
    """Enumerate whole storage devices attached to this machine."""
    if SYSTEM == "Windows":
        return _list_windows()
    if SYSTEM == "Linux":
        return _list_linux()
    raise RuntimeError(f"Device enumeration is not implemented for {SYSTEM}")


def find_device(path):
    for device in list_devices():
        if device.path.lower() == path.lower():
            return device
    return None


def is_elevated():
    """Whether the process can open raw device handles."""
    if SYSTEM == "Windows":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return os.geteuid() == 0


def device_size(path):
    """Addressable size of a block device in bytes."""
    if SYSTEM == "Windows" and path.startswith("\\\\.\\"):
        return _windows_disk_length(path)
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        return handle.tell()


def _windows_disk_length(path):
    """Disk size from IOCTL_DISK_GET_DRIVE_GEOMETRY_EX.

    Seeking to the end of a raw disk handle does not report its size on
    Windows. This IOCTL needs no read access, so it also works unelevated.
    """
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    file_share_read_write = 0x3
    open_existing = 3
    ioctl_disk_get_drive_geometry_ex = 0x000700A0

    handle = kernel32.CreateFileW(path, 0, file_share_read_write, None, open_existing, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer = ctypes.create_string_buffer(256)
        returned = wintypes.DWORD(0)
        ok = kernel32.DeviceIoControl(
            handle, ioctl_disk_get_drive_geometry_ex, None, 0,
            buffer, ctypes.sizeof(buffer), ctypes.byref(returned), None,
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        # DISK_GEOMETRY_EX: a 24-byte DISK_GEOMETRY followed by LARGE_INTEGER DiskSize.
        return ctypes.c_longlong.from_buffer_copy(buffer.raw[24:32]).value
    finally:
        kernel32.CloseHandle(handle)


def dismount_volumes(device):
    """Take every mounted volume on a non-system disk offline.

    Raw writes beneath a mounted volume are refused (Windows) or race the page
    cache (Linux), so a disk must be dismounted before a whole-device wipe.
    Nothing is erased: on Windows the volume is taken offline with
    `mountvol /p` and returns when the drive is unplugged and reconnected.
    """
    if device.is_system is None or device.is_boot is None:
        raise SafetyError(
            f"Cannot confirm whether {device.path} hosts the running operating "
            "system. Refusing to dismount it."
        )
    if device.is_system or device.is_boot or device.hosts_tool or device.is_live_media:
        raise SafetyError(
            f"{device.path} hosts the running system or this ByteShift "
            "installation. Refusing to dismount it."
        )
    if not is_elevated():
        raise SafetyError(
            "Dismounting volumes requires elevation. Re-run as Administrator "
            "(Windows) or root (Linux)."
        )

    dismounted, failures = [], []
    for point in device.mountpoints or []:
        if SYSTEM == "Windows":
            argv = ["mountvol", point.rstrip("\\") + "\\", "/p"]
        else:
            argv = ["umount", point]
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=120,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
        if result.returncode == 0:
            dismounted.append(point)
        else:
            detail = (result.stderr or result.stdout).strip() or f"exit code {result.returncode}"
            failures.append(f"{point}: {detail}")

    if failures:
        raise RuntimeError("Could not dismount " + "; ".join(failures))
    return dismounted


def assert_safe_target(device, allow_system=False):
    """Refuse targets that would destroy the running system or its boot media.

    Every check fails closed: unknown state is treated as unsafe, because on a
    forensic bench the cost of a false negative is the examiner's own machine
    or the USB stick the tool is running from.
    """
    if device.is_system is None or device.is_boot is None:
        raise SafetyError(
            f"Cannot confirm whether {device.path} hosts the running operating "
            "system. Refusing to continue. Sanitize this device from bootable "
            "media where it is not the system disk."
        )

    if (device.is_system or device.is_boot) and not allow_system:
        raise SafetyError(
            f"{device.path} is the system/boot disk of the machine you are "
            "running on. Overwriting it from inside the running OS cannot "
            "complete or be verified. Boot the target from separate media and "
            "run ByteShift there."
        )

    if device.hosts_tool and not allow_system:
        raise SafetyError(
            f"{device.path} holds this ByteShift installation - it is the "
            "media you booted from. Sanitizing it would destroy the running "
            "tool mid-operation and leave no certificate."
        )

    if device.is_live_media and not allow_system:
        raise SafetyError(
            f"{device.path} is mounted as live boot media "
            f"({', '.join(device.mountpoints)}). This is the stick you booted "
            "from, not a target."
        )

    if device.mountpoints is None and not allow_system:
        raise SafetyError(
            f"Could not determine which filesystems are mounted on "
            f"{device.path}. Refusing to continue rather than risk wiping "
            "mounted media."
        )

    if device.mountpoints and not allow_system:
        raise SafetyError(
            f"{device.path} has mounted filesystems ("
            f"{', '.join(device.mountpoints)}). Unmount them before "
            "sanitizing; writing under a mounted filesystem corrupts the "
            "operation and cannot be verified reliably."
        )

    if not is_elevated():
        raise SafetyError(
            "Raw device access requires elevation. Re-run as Administrator "
            "(Windows) or root (Linux)."
        )
