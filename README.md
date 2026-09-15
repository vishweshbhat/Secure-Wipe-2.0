# ByteShift 2.0

Media sanitization and certification tool built to **NIST SP 800-88 Rev. 1,
*Guidelines for Media Sanitization*** (December 2014).

ByteShift sanitizes files, folders and whole storage devices, **verifies the
result by reading the media back**, and issues a digitally signed Certificate of
Sanitization containing the fields NIST Section 4.8 requires.

---

## Contents

- [What ByteShift implements](#what-byteshift-implements)
- [Installation](#installation)
- [Generate the signing key](#generate-the-signing-key-required-once)
- [Running the tool](#running-the-tool)
- [Using the interface](#using-the-interface)
- [Pre-flight checks](#pre-flight-checks)
- [How verification works](#how-verification-works)
- [The certificate](#the-certificate)
- [Verifying a certificate later](#verifying-a-certificate-later)
- [Safety behaviour](#safety-behaviour)
- [Limitations](#limitations-read-before-lab-use)
- [Project layout](#project-layout)

---

## What ByteShift implements

NIST defines three sanitization categories (Section 2.5):

| Category | Meaning | ByteShift |
|---|---|---|
| **Clear** | Logical techniques over all user-addressable locations, protecting against simple non-invasive recovery | Implemented |
| **Purge** | Physical or logical techniques that defeat state-of-the-art laboratory recovery | Implemented on Linux via drive commands |
| **Destroy** | Physical destruction | Out of scope — shredding, disintegration, incineration |

### Methods

| Method | Category | Media | NIST reference | Platform |
|---|---|---|---|---|
| Overwrite — single pass, zeros | Clear | Any | Table A-5 / A-8, Clear | Windows, Linux |
| Overwrite — three pass, pseudorandom with invert | Clear | Any | Table A-5, Purge opt. 1a (three-pass form) | Windows, Linux |
| ATA SECURITY ERASE UNIT (enhanced) | Purge | Magnetic | Table A-5, Purge opt. 2 | Linux (`hdparm`) |
| ATA SANITIZE — block erase | Purge | Flash | Table A-8, Purge opt. 1a | Linux (`hdparm`) |
| **NVMe Sanitize — block erase** | Purge | Flash | Table A-8, Purge opt. 1a; App. C.6 | Linux (`nvme-cli`) |
| **NVMe Sanitize — cryptographic erase** | Purge | Flash | Section 2.6; Table A-8 opt. 1b | Linux (`nvme-cli`) |
| NVMe Format NVM — user data erase | Purge | Flash | Table A-8, Purge; App. C.6 | Linux (`nvme-cli`) |
| Cryptographic Erase | Purge | SED | Section 2.6, App. D | Linux (`hdparm`) |

### Why overwrite is not enough on an SSD

NAND is written in pages but erased in much larger blocks, and a page cannot be
modified in place. When you overwrite an LBA, the controller writes the new data
to a *fresh* physical page and unmaps the old one — the original contents stay in
NAND until garbage collection erases that block, on the controller's schedule,
not yours. Over-provisioning (7–28 % of capacity that is never LBA-addressable),
wear levelling and retired bad blocks all hold data that read/write commands
cannot reach.

**Block Erase and Cryptographic Erase operate below the Flash Translation
Layer**, which is why they are a Purge and overwrite is only a Clear. Prefer
**NVMe Sanitize** over Format NVM: it explicitly covers unmapped and
over-provisioned areas, survives a controller reset, and reports progress.
ByteShift reads the controller's SANICAP field first and refuses an action the
drive does not advertise.

Note that ATA Secure Erase is only a **Clear** on flash media, not a Purge
(Table A-8 Notes) — data may remain in spare cells rotated out of use.

> **A single pass is enough for Clear.** NIST states the Clear pattern "should be
> at least a single write pass with a fixed data value, such as all zeros"
> (Tables A-5, A-8). The 35-pass Gutmann and multi-pass DoD patterns are legacy
> practice aimed at 1990s encoding schemes and are **not** required by SP 800-88.
> The three-pass option is offered because NIST lists it as an optional form, not
> because one pass is insufficient.

The three-pass method writes pattern `P`, then its inverse, then `P` again — so
the media ends holding a **known** value that verification can check for, exactly
as the Table A-5 note describes.

---

## Installation

Requires **Python 3.9+**.

```bash
git clone <repository-url>
cd Secure-Wipe-2.0
python -m venv .venv
```

Activate the environment:

```bash
.venv\Scripts\activate
```

```bash
source .venv/bin/activate
```

Then install dependencies:

```bash
pip install -r ui/requirements.txt
```

For the Linux drive-command methods, also install the vendor tools:

```bash
sudo apt install hdparm nvme-cli
```

---

## Generate the signing key (required once)

Certificates are signed with RSA-PSS/SHA-256. No key ships with the repository —
generate one before the first run:

```bash
python tools/generate_keys.py
```

This writes `keys/private.pem` and `keys/public.pem` and prints the public key
fingerprint. To encrypt the private key at rest:

```bash
python tools/generate_keys.py --passphrase
```

**Back the private key up immediately and keep it secret.** It cannot be
regenerated, and replacing it makes every certificate already issued by this
installation impossible to verify. The script refuses to overwrite an existing
key unless you pass `--force`.

Distribute `keys/public.pem` to anyone who needs to check your certificates.

---

## Running the tool

```bash
python ui/main.py
```

File and folder sanitization runs with ordinary user rights. **Whole-device
sanitization requires elevation** — run the terminal as Administrator on
Windows, or use `sudo` on Linux.

### Or boot the live ISO

For evidentiary work, build the bootable image instead — it is the only
configuration that can sanitize a machine's own system disk, reset HPA/DCO, or
issue drive-level Purge commands:

```bash
sudo ./iso/build.sh
```

See [iso/README.md](iso/README.md) for building, writing to USB, adding
persistence for your signing key, and the commissioning checklist. The image
runs as root with no desktop environment and mounts nothing automatically.

---

## Using the interface

The window has three tabs: **Sanitize**, **Verify** and **Settings**.

### 1. Target

Choose **File**, **Folder** or **Whole device**.

Whole device lists every attached disk with its model, capacity, detected media
type and bus, and marks the system disk. Press **Refresh** after connecting new
media.

Set **Media type** to match the physical media. It selects which Appendix A
table applies and which caveats are printed on the certificate. It is left as
*Unknown* deliberately so the choice is a conscious one; it is filled in
automatically when you pick a device.

### 2. Method and verification

Pick a method — the list is filtered to those valid for the selected media type
and platform. The NIST clause that authorises it, and any caveats NIST attaches,
are shown underneath.

Choose the verification strategy:

- **Full** — reads every addressable byte. NIST calls this the highest assurance
  available outside a laboratory. Use it whenever time permits.
- **Sampling** — the Section 4.7.3 pseudorandom sampling scheme, covering at
  least 10 % of the media.

### 3. Certificate details

Fill in the operator and media fields. These populate the Section 4.8
certificate; blank fields print as `-`. For lab work, at minimum record the
operator, the property/asset number and the media source.

### Dry run

**Dry run is on by default.** It reports exactly what would happen, writes
nothing, and issues a certificate clearly marked as a simulation. Always dry-run
an unfamiliar target first.

A dry run still applies every safety guard and runs the read-only pre-flight
checks, so it tells you whether the live run would actually be *permitted* — a
simulation that reports success on a target the real run would refuse is worse
than no simulation at all. It never changes drive configuration or suspends the
machine; it reports what it *would* do.

Clearing the checkbox switches the banner to red **LIVE MODE**. Starting a live
run requires typing `ERASE` into a confirmation dialog.

---

## Pre-flight checks

Before a device is sanitized, ByteShift checks two conditions that would
otherwise produce a certificate attesting to a partial or failed wipe. Both are
Linux-only; they need `hdparm`.

### Freeze lock

Most firmware issues `SECURITY FREEZE LOCK` to ATA drives at power-on, so the
drive rejects security commands. ByteShift parses the drive's ATA security state
and reports whether it is supported, enabled, locked or frozen, along with the
drive's own erase-time estimate.

A frozen drive **blocks the run**. Tick *Attempt to unfreeze* and ByteShift will
suspend to RAM and resume, which clears the freeze on most firmware. If that
fails it prints the fallback procedure: hot-plug the drive (data cable out,
power out, wait, power back, then data), move it to a different controller, or
check the BIOS for an HDD-security setting.

A drive that is **locked** by an existing ATA password cannot be erased until
it is unlocked with that password.

> USB-SATA bridges frequently drop ATA security and sanitize commands entirely.
> If a drive in an enclosure reports no security support, connect it to a
> motherboard SATA port before concluding the drive is at fault.

### Hidden areas (HPA / DCO)

A Host Protected Area or a Device Configuration Overlay restricts the
addressable capacity, hiding part of the media from **both** the sanitize
operation and the verification that follows. Table A-5 Notes says these should
be reset before sanitizing.

ByteShift reads the current and native max sectors (`hdparm -N`) and the DCO real
max (`--dco-identify`), reports how much capacity is hidden, and **blocks the
run** if either is present. Tick *Reset hidden areas* to restore the drive to
native capacity first — DCO is restored before the HPA reset, since the DCO caps
the native max that the HPA reset targets. The capacity is re-read afterwards and
the result is recorded on the certificate.

On Windows these checks cannot run at all. ByteShift says so on the certificate
rather than staying silent — use the Linux boot media for evidentiary work.

---

## How verification works

Appendix A requires verification for **every** Clear and Purge technique except
degaussing. ByteShift will not report success without it, and a file is never
unlinked until the overwrite has been read back and confirmed.

### Full verification

Reads the entire addressable range and compares every byte against the expected
pattern. Any mismatch fails the run and the offsets are recorded on the
certificate.

### Sampling verification (Section 4.7.3)

Implements the scheme as specified:

- the media is divided into **1000 subsections**;
- **two non-overlapping pseudorandom samples** are drawn per subsection, one from
  each half, using a cryptographic RNG so the locations differ every run;
- each sample covers **at least 5 %** of its subsection, giving **at least 10 %
  total coverage**;
- the **first and last addressable locations** are always included.

On a 4 GB target this produces ~2002 sample locations and exactly 10.00 %
coverage.

### Drive-command methods

After a block erase or Cryptographic Erase the resulting contents are not a
known value, so they cannot be compared against one. ByteShift therefore uses
the before/after comparison Section 4.7.3 prescribes: it samples pseudorandom
locations before issuing the command and re-reads the same locations afterwards,
failing if any are unchanged.

### Secondary verification

Section 4.7.3 asks that at least 20 % of sanitized media be re-verified, ideally
by a different operator or tool. The **Verify** tab's *Independent media
re-verification* reads a target back and confirms it holds only zeros. For a
genuinely independent check, use a second tool from another vendor.

---

## The certificate

Every run issues a JSON certificate and a printable PDF into `reports/`, plus an
entry in the register at `reports/wipe_history.json`.

Both carry the Section 4.8 field set: manufacturer, model, serial number,
property number, media type, media source, pre- and post-sanitization
classification, post-sanitization destination, data backup, sanitization
description (Clear/Purge/Destroy), method used, tool and version, verification
method and result, and named personnel for both sanitization and verification
with printed signature and date lines.

The PDF is banner-coded: green **SANITIZATION VERIFIED**, amber **DRY RUN**, red
**SANITIZATION NOT VERIFIED**. A *Scope and Limitations* section prints the NIST
caveats that apply to the method and media used.

`reports/` is gitignored — certificates name real media, case sources and
operators, and should not be pushed anywhere.

---

## Verifying a certificate later

In the **Verify** tab, select the certificate JSON and optionally a public key
(the installation's own key is used if none is given), then press **Verify
certificate**.

Programmatically:

```python
from src.reports import verify_certificate

valid, message = verify_certificate("reports/BS-....json", "keys/public.pem")
```

The signature covers a canonical serialization (sorted keys, UTF-8, tight
separators) of the certificate body, and the signing key's fingerprint is
recorded in the envelope — so altering any field, including the fingerprint
itself, invalidates the signature.

The same tab searches the register by SHA-256 hash, certificate ID, device
serial number or target path.

---

## Safety behaviour

ByteShift is built to fail closed:

- **Dry run is the default** for every operation.
- **Live runs require typing `ERASE`** into a confirmation dialog.
- **The system/boot disk is refused.** Overwriting the disk you booted from
  cannot complete or be verified. Sanitize it from separate boot media.
- **The disk holding ByteShift itself is refused** — when running from a USB
  stick, that stick is not a target. Sanitizing it would destroy the running
  tool mid-operation and leave no certificate.
- **Live boot media is refused.** A disk mounted at a live-boot medium path
  (`/run/live/medium`, `/run/archiso/bootmnt`, `/cdrom` and similar) is the
  stick you booted from.
- **Disks with mounted filesystems are refused.** Writing underneath a mounted
  filesystem corrupts the operation and cannot be verified reliably. Unmount
  first.
- **Unknown state is treated as unsafe.** If ByteShift cannot determine whether
  a disk hosts the running OS, or cannot enumerate what is mounted on it, it
  refuses rather than guessing.
- **Hidden areas block the run** unless explicitly reset, so no certificate
  attests to a wipe that skipped part of the media.
- **Elevation is checked** before raw device access is attempted.
- **Nothing is deleted before verification.** Files are unlinked only after the
  overwrite has been read back and confirmed.
- **The register is written atomically**, so an interrupted run cannot truncate
  the sanitization history.

---

## Limitations (read before lab use)

**File and folder sanitization has a narrower scope than NIST's Clear.** It
sanitizes the blocks *currently allocated* to the named files. Copies left
elsewhere by filesystem journalling, snapshots, defragmentation, copy-on-write or
SSD wear-levelling are not reached. NIST defines Clear over *all* user-addressable
locations, which means whole-device sanitization. This caveat is printed on every
file-level certificate. **For evidentiary work, sanitize the whole device.**

**Overwrite on flash media is incomplete by nature.** Wear-levelling means an
overwrite may not reach unmapped physical blocks, and it consumes write
endurance. For SSDs, NIST prefers a drive-level Purge (block erase, crypto
erase). Note that ATA Secure Erase is only a **Clear** on flash, not a Purge.

**The drive-command Purge methods are Linux-only and have not been exercised
against real hardware in this repository.** The commands are issued through
`hdparm` and `nvme-cli` and their output is captured onto the certificate. The
output parsers (ATA security state, `hdparm -N`, `--dco-identify`, NVMe SANICAP
and the sanitize log) are unit-tested against captured command output, but no
command has been run against a physical drive here. Validate each one against a
sacrificial drive of the same model before relying on it for casework. NIST
itself recommends confirming a model's ATA Security implementation with the
manufacturer before use.

**HPA/DCO handling is Linux-only.** On Linux, hidden areas are detected, block
the run by default, and can be reset to native capacity. On Windows they cannot
be detected at all — the certificate records that the check did not run.

**Windows raw device writes may require dismounting volumes** on the target disk
first. The underlying OS error is reported rather than being swallowed.

**The live ISO has never been built or booted.** The build scripts in `iso/` are
syntax-checked and the configuration reviewed, but no image has been produced
from them in this repository — there is no Linux build host here. Treat the
first build as commissioning work and follow the checklist in
[iso/README.md](iso/README.md).

---

## Project layout

```
src/
  nist.py          NIST vocabulary, method registry, caveats
  device.py        Device enumeration, media typing, safety guards
  drive_commands.py ATA security/HPA/DCO and NVMe sanitize commands
  wipe_utils.py    Overwrite primitives
  wipe_engine.py   Orchestration: pre-flight -> execute -> verify
  verify.py        Section 4.7.3 verification (full and sampling)
  reports.py       Certificate of Sanitization (JSON + PDF, signed)
  keys.py          RSA key management and signing
  wipe_history.py  Sanitization register
tools/
  generate_keys.py Key generation CLI
iso/
  build.sh         Live ISO build (Debian live-build)
  setup-persistence.sh  Add persistent key/certificate storage to the USB
  config/          Package list, hooks, and files baked into the image
ui/
  main.py          Application entry point
  home_page.py     Sanitize tab
  verify_page.py   Verify tab
  settings_page.py Settings tab
  theme.py         Shared styling
```

---

## Reference

NIST Special Publication 800-88 Revision 1, *Guidelines for Media Sanitization*,
Kissel, Regenscheid, Scholl and Stine, December 2014.
<https://doi.org/10.6028/NIST.SP.800-88r1>

Key clauses used here: Section 2.5 (Clear/Purge/Destroy), Section 2.6
(Cryptographic Erase), Section 4.7 (verification), Section 4.8 (certificate
contents), Table 5-1 (method summary), Appendix A (minimum recommendations by
media type), Appendix G (sample certificate form).

---

## License

MIT License. See LICENSE file.
