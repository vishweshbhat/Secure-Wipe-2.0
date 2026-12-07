# Safety behaviour

Every guard, what trips it, and how to clear it. Implemented in
[`src/device.py`](../src/device.py) and [`src/wipe_engine.py`](../src/wipe_engine.py).

---

## Design principle: fail closed

Where the tool cannot determine whether an action is safe, it **refuses**.

On a forensic bench the asymmetry is stark: a false positive costs a few minutes
of investigation, while a false negative destroys the examiner's own machine or
irreplaceable evidence. Every guard below therefore treats *unknown* as *unsafe*.

This produces occasional refusals that look over-cautious. That is the intended
trade.

---

## Target guards

Applied to every device target, in both live and dry-run mode.

### System / boot disk

```
/dev/sda is the system/boot disk of the machine you are running on.
```

**Why.** Overwriting the disk you booted from cannot complete — the OS is paged
from it — and cannot be verified.

**Detected by:** `IsSystem`/`IsBoot` from `Get-Disk` (Windows); the disk backing
`/` via `findmnt` (Linux).

**Resolution.** Boot the [live ISO](../iso/README.md) and sanitize from there.

### The disk holding ByteShift itself

```
/dev/sdc holds this ByteShift installation - it is the media you booted from.
```

**Why.** Sanitizing it destroys the running tool mid-operation, leaving no
certificate and an indeterminate drive state. When running from a USB stick,
that stick is not a target.

**Detected by:** resolving the disk backing the installation directory.

### Live boot media

```
/dev/sdd is mounted as live boot media (/run/live/medium).
```

**Why.** Same as above, caught by a second route for live-boot images where the
installation path is an overlay rather than the physical medium.

**Detected by:** mountpoints matching `/run/live/medium`,
`/lib/live/mount/medium`, `/run/initramfs/live`, `/run/archiso/bootmnt`,
`/cdrom`.

### Mounted filesystems

```
/dev/sde has mounted filesystems (/mnt/evidence). Unmount them before sanitizing.
```

**Why.** Writing beneath a mounted filesystem races the kernel's page cache:
the filesystem may write back cached blocks over your pattern, and verification
may read cached data rather than the media. The result is neither a reliable
wipe nor a reliable verification.

**Resolution.** Press **Dismount volumes** below the drive list, or `umount`
every filesystem on the device yourself, then Rescan. The button refuses the
system disk and the disk ByteShift runs from, and erases nothing: on Windows it
runs `mountvol <letter>:\ /p`, and the volume returns when the drive is
reconnected.

> This is also why the live image mounts nothing automatically. An eager
> automounter would block legitimate targets as well as risking evidence.

### Unknown mount state

```
Could not determine which filesystems are mounted on /dev/sdf.
```

**Why.** Fail-closed. If enumeration failed, the tool cannot rule out that the
device is in use.

### Unknown system state

```
Cannot confirm whether /dev/sdg hosts the running operating system.
```

**Why.** Fail-closed, and the most important instance of it.

### Elevation

```
Raw device access requires elevation.
```

**Resolution.** Administrator terminal (Windows) or `sudo` (Linux). File and
folder work does not need it.

---

## Pre-flight checks

Run after the target guards, before any write. Linux only — they need `hdparm`.
On Windows they cannot run, and the certificate records that they did not.

### Frozen drive — blocks

```
Drive is frozen; ATA security commands will be rejected.
```

**Why.** Most firmware issues `SECURITY FREEZE LOCK` at power-on to stop malware
setting drive passwords. A frozen drive rejects security commands, so a Purge
would fail — or worse, appear to succeed.

**Resolution.** Tick *Attempt to unfreeze*, which suspends to RAM and resumes.
If that fails, see [troubleshooting.md](troubleshooting.md#frozen-drive).

### Locked drive — blocks

```
The drive is LOCKED by an existing ATA password.
```

**Resolution.** Unlock with the existing password. ByteShift will not attempt to
guess or clear it.

### Hidden areas (HPA / DCO) — blocks

```
HPA enabled (234,441,648 of 488,397,168 sectors addressable).
Approximately 121.10 GB is hidden.
```

**Why.** A Host Protected Area or Device Configuration Overlay restricts the
addressable capacity. The hidden region is invisible to **both** the sanitize
operation and the verification that follows — so proceeding would issue a
certificate attesting to a wipe that skipped a fifth of the drive. Table A-5
Notes:

> Any configuration options limiting the ability to access the entire
> addressable area of the storage media should be reset prior to applying the
> sanitization technique.

**Resolution.** Tick *Reset hidden areas*, which restores native capacity. DCO
is restored first, because the DCO caps the native maximum the HPA reset
targets. Capacity is re-read afterwards and the result recorded on the
certificate.

> Resetting a DCO is not reversible in the general case, and an HPA may hold an
> OEM recovery image. On a drive scheduled for sanitization that is the point;
> on a drive you intend to return intact, check first.

---

## Operational guards

### Dry run is the default

Every operation starts in dry-run mode. It writes nothing, changes no drive
configuration, and issues a certificate marked as a simulation.

A dry run runs the **full** safety guard and the read-only pre-flight checks —
so it reports whether the live run would be permitted. A simulation that
reported success on a target the real run would refuse would be worse than no
simulation.

### Type-to-confirm

Live runs require typing `ERASE` into a dialog that names the target. A
mis-click cannot start a destructive operation.

### Verify before delete

Files are unlinked only after the overwrite has been read back and confirmed. A
failed verification leaves the file in place — you keep the evidence of the
failure rather than destroying the only copy of the problem.

### Atomic register writes

`reports/wipe_history.json` is written to a temporary file, fsynced, then
renamed over the original. An interrupted write cannot truncate the history.

### Signing key protection

`tools/generate_keys.py` refuses to overwrite an existing private key without
`--force`, because replacing it makes every certificate already issued
unverifiable. The GUI equivalent warns explicitly and defaults to *No*.

---

## Live image hardening

The [live ISO](../iso/README.md) additionally:

- installs no desktop environment, no `udisks2`, no `gvfs`
- ships an empty `/etc/fstab`
- masks `swap.target` — never swap onto an attached disk
- disables mdadm auto-assembly and LVM auto-activation, so a foreign RAID member
  on a target drive is not assembled and modified
- marks every block device ignore-able via udev
- disables screen blanking and suspend, since a wipe may run for hours

---

## What the guards do not protect against

- **Choosing the wrong drive.** Every guard passes for a healthy, unmounted,
  non-system disk — including one holding data you meant to keep. Check the
  serial number against the physical label.
- **Hardware that lies.** A drive reporting success for a sanitize command it
  did not perform will pass verification if it also returns the expected pattern
  on read-back. This is why commissioning a drive model
  ([validation.md](validation.md)) matters.
- **Flash beneath the FTL.** Verification confirms the LBA-visible view. See
  [verification.md](verification.md#what-verification-cannot-prove).
