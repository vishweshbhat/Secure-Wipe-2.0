# Changelog

Notable changes to ByteShift. Dates are UTC.

---

## Unreleased

### Added

- **Start-up intro video.** A full-screen intro (`ui/assets/intro.mp4`) plays
  at launch on black with no window frame or cursor; a click or key skips it,
  `--no-intro` turns it off, and an `intro.mp4` next to the executable replaces
  it. The drive scan runs in the background meanwhile, so the video never
  stutters, and the intro fades out over the main window. A missing or
  unplayable video, or no Qt Multimedia, goes straight to the app.
- **Portable Windows build.** `packaging/build_windows.py` builds a one-folder
  executable (Python, Qt and the video codecs inside), runs its self-test,
  checks the intro and FFmpeg plug-in are bundled, and zips it to share. It
  never includes a signing key or certificates.

- **Auto - strongest Purge** (Linux boot media). Reads the drive's bus and
  queried capabilities (NVMe SANICAP, ATA Sanitize feature set) and resolves the
  strongest NIST Purge the hardware supports, with a plain-language rationale and
  any downgrade caveats. It never recommends a command the bus cannot carry, nor
  a method that is only a Clear on the target media, and fails closed (no Success
  certificate) when nothing qualifies. Resolved in the engine from the same
  pre-flight read the run uses, so the simulation reports the real method.

### Fixed (Windows app)

- **No console windows.** The packaged app flashed a console window for every
  PowerShell and mountvol call; helper commands now run with
  `CREATE_NO_WINDOW` and no inherited stdin.
- **Faster first window.** The drive listing that froze start-up for about
  five seconds now runs in the background.

### Fixed (drive-level Purge, Linux)

- **Bus-aware method selection.** A SATA SSD is no longer offered NVMe commands
  nor an NVMe SSD ATA commands; a USB-bridged drive is offered overwrite only.
  The engine also fail-closed refuses a command whose transport does not match
  the drive's bus, even if the UI is bypassed.
- **Empty-SSD false verification failure.** A correct block erase of an already
  blank or TRIMmed SSD was reported as a failure. Verification now matches the
  method: block erase and Format are checked for a uniform erased readback (a
  blank drive passes), while crypto erase and ATA Secure Erase are checked by
  before/after change and report **inconclusive** - never a false pass - when the
  drive held no distinctive data.
- **Sanitize status race.** A completion is attributed to this invocation only
  after the operation is observed to run (or proven fresh against a pre-issue
  baseline), so a stale status from a previous sanitize can no longer certify a
  wipe that never happened - on both the NVMe and ATA paths.
- **ATA Secure Erase mis-verification.** It no longer requires a uniform readback
  (enhanced/SED variants leave a vendor pattern or random content), which would
  have failed a genuinely purged drive.
- **Unresolved Auto on a failed run** no longer crashes certificate generation.

### Security

- Auto will not resolve ATA Secure Erase for a drive of **unknown** media type
  (it is only a Clear on flash), preventing a Clear from being certified as a
  Purge; the operator must state the media first.

---

## 2.1 — 2026-12-07

### Changed

**Interface redesign.** A sidebar workspace replaces the top tab bar. Sanitize is
a three-step form (target, method, certificate) beside a job summary panel that
holds the Run button, progress and the result verdict. Drives are listed as
cards with media, bus and safety flags; the system disk is shown but cannot be
selected, with the reason on the card. Methods are cards carrying their Clear or
Purge category and NIST reference. Live mode is a red toggle, and the ERASE
confirmation is a dedicated dialog whose button stays disabled until the phrase
is typed. Verify shows the register as a searchable table; double-click opens
the PDF. Operator details can be remembered between sessions.

**Media type for USB drives can be set.** USB bridges do not report the media,
so pen drives were stuck at *Unknown* and their certificates omitted the Table
A-8 flash caveat. The operator's choice now applies whenever the drive itself
reports nothing (`sanitize_device(media_type=...)`); a reported type still wins.

### Security

- **The signing key is passphrase-protected by default.** Previously the
  private key was written unencrypted unless `--passphrase` was given, so
  anyone who copied the key file (for example from the live stick's persistence
  partition) could sign certificates in the lab's name. It is now standard
  encrypted PKCS#8 with PBKDF2-HMAC-SHA256 at 600,000 iterations and
  AES-256-CBC. The library's own encrypted PEM was not used: it fixes PBKDF2 at
  2,048 iterations, and PKCS#12 adds a 2,048-iteration password MAC, either of
  which makes offline guessing about 300 times cheaper. `--no-passphrase` opts
  out.
- The interface asks for the passphrase once per session, before the first
  job, and keeps the unlocked key in memory only. Settings shows whether the
  key is protected and locked, with Unlock and Lock now buttons; generating a
  key from Settings requires a passphrase.

### Added

- **Long-job feedback.** Progress shows write and read-back speed in MB/s,
  elapsed time, and an estimate of the time left based on the last minute.
- **Windows stays awake while a job runs**, and closing the window mid-job asks
  first, because closing leaves a drive partly overwritten with no certificate.
- **Certificate details fold away** once filled in, with a one-line summary.
- The register shows "Not run (simulation)" instead of "None: Failed" for a
  simulation's verification.
- README screenshots in `docs/images/`.
- The live image was built for the first time (2026-12-08, commit `8f4c587`)
  and written to a stick; not yet booted.
- **Dismount volumes** for a selected non-system drive (`mountvol /p` on
  Windows, `umount` on Linux). Erases nothing; refuses the system disk and the
  disk ByteShift runs from.
- Automated tests: `pytest` covers file and folder wipes, certificate signing
  and tamper detection, sampling alignment, every safety guard, and the UI flow.

### Fixed

- **Sampling verification failed on Windows drives.** Sample offsets and sizes
  were not sector-aligned, and raw `\\.\PhysicalDriveN` handles reject unaligned
  reads. Samples are now aligned to 512 bytes.
- **Drive size on Windows** is read with `IOCTL_DISK_GET_DRIVE_GEOMETRY_EX`
  instead of seeking to the end of the handle. A size of zero now fails the job
  instead of passing verification over 0 bytes.
- **Startup hang.** `pytz` scanned every zoneinfo file on import, which took
  over a minute when the virtualenv sat in a OneDrive folder. Timestamps now use
  the machine's local time zone, and `pytz` is no longer a dependency.

---

## 2.0 — 2026-09-15

Rebuilt around NIST SP 800-88 Rev. 1 after reading the standard end to end.

### The reason for the rebuild

The tool claimed NIST compliance but **never verified a wipe**. It hashed files
*before* overwriting them and never read the media back. Appendix A requires
verification for every Clear and Purge except degaussing, so nothing it produced
was a compliant sanitization record.

### Added

**Verification** ([`src/verify.py`](src/verify.py)) — §4.7.3 implemented in full:

- Full read-back, byte-for-byte, with mismatch offsets recorded
- Representative sampling: 1000 subsections, two non-overlapping pseudorandom
  samples each, ≥5 % per sample, ≥10 % total coverage, first and last LBA always
  included. Measured at 2002 locations and 10.00 % coverage on a 4 GiB target
- Before/after sample comparison for drive commands, whose post-erase contents
  are not a known value
- Standalone re-verification in the Verify tab

**Drive-level Purge** ([`src/drive_commands.py`](src/drive_commands.py), Linux):

- ATA SECURITY ERASE UNIT (enhanced)
- ATA SANITIZE block erase and crypto scramble, with status polling
- NVMe Sanitize block erase and cryptographic erase — SANICAP-gated, progress
  polled from the sanitize log page
- NVMe Format NVM as a fallback
- ATA freeze-lock detection with guided suspend-to-RAM unfreeze
- HPA and DCO detection and reset to native capacity

**Safety** ([`src/device.py`](src/device.py)):

- Device enumeration with media typing, serial, bus and capacity
- Refusal of the system disk, the disk holding ByteShift itself, live boot
  media, disks with mounted filesystems, and any device whose state cannot be
  determined
- Type-to-confirm (`ERASE`) before live runs
- Pre-flight checks that block on hidden areas rather than certify a partial wipe

**Certificates** ([`src/reports.py`](src/reports.py)):

- Full §4.8 field set, up from three fields
- RSA-PSS/SHA-256 signature over a canonical serialization, with the signing key
  fingerprint in the envelope
- Two-page PDF with banner-coded status and printed signature lines
- `verify_certificate()` for offline verification
- Pre-flight findings and NIST caveats recorded on every certificate

**Key management** ([`src/keys.py`](src/keys.py),
[`tools/generate_keys.py`](tools/generate_keys.py)):

- RSA-4096 by default, optional passphrase encryption
- Refuses to overwrite an existing key, which would invalidate every certificate
  already issued

**Live ISO** ([`iso/`](iso/)) — Debian live-build image that boots as root and
mounts nothing. Empty fstab, swap masked, no desktop environment, no udisks2,
mdadm and LVM auto-activation disabled. `BUILD_INFO` ties each certificate to the
image build and git commit that issued it.

**Documentation** ([`docs/`](docs/)) — clause-by-clause NIST mapping, verification
maths, certificate specification, media-type guidance, safety reference,
validation protocol, troubleshooting and architecture.

### Changed

- **Dropped the DoD/Gutmann framing.** Tables A-5 and A-8 define Clear as "at
  least a single write pass with a fixed data value". The optional three-pass
  form now writes `P`, `~P`, `P` so the media ends on a *known* value that
  verification can check for — as Table A-5 Notes describes.
- **Files are no longer unlinked before verification.** A failed verification
  leaves the file in place.
- **Dry runs now run the full safety guard** and read-only pre-flight. A
  simulation that reported success on a target the live run would refuse was
  worse than no simulation.
- Reports moved to `reports/` at the project root, resolved from the module
  rather than the working directory. The register is written atomically.
- UI rebuilt: target and method selection, verification choice, certificate
  metadata form, background worker so long wipes do not freeze the interface.
- `start_wipe.sh` fixed — it referenced a directory that does not exist.

### Fixed

- **`pytz` was missing from `requirements.txt`** while `verify_page.py` imported
  it — a fresh install crashed on startup.
- **`wipe_partition()` was not a wipe.** It called `os.remove()` in a loop,
  deleting directory entries without overwriting any data, while the interface
  presented it as sanitization. Replaced with folder sanitization that overwrites
  and verifies each file.
- **`wipe_os()` could never work.** It invoked Linux `dd` against `/dev/sda` and
  was reachable from the running OS on Windows.
- Enums are now plain `Enum` rather than `str, Enum`: Qt flattened them to bare
  strings through widget item data, silently breaking `.value` access.
- Windows device enumeration used a non-existent `Get-PhysicalDisk -Number`
  parameter.

### Security

- `keys/` and `reports/` are gitignored. Certificates name real media, case
  sources and operators.
- Private keys are written `0600` where the platform supports it.

### Known gaps

- Drive commands and the live ISO have **never been run against physical
  hardware**. Parsers are unit-tested; the commands are not validated.
- No TCG Opal / Enterprise SSC support (Table A-5 Purge option 3, Table A-8
  Purge option 2).
- Secondary verification is not independent — §4.7.3 asks for a tool from a
  separate developer.
- No third-party certification. See [docs/validation.md](docs/validation.md).

---

## 1.0 and earlier

Pre-rebuild history is in the git log. The tool supported file wiping with
multi-pass overwrite, a directory-delete "partition wipe", and a three-field
signed report.
