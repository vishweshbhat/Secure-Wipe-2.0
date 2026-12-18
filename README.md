# ByteShift

**Media sanitization and certification to [NIST SP 800-88 Rev. 1][spec].**

ByteShift wipes files, folders and whole HDDs and SSDs, **verifies the result by
reading the media back**, and issues a digitally signed Certificate of
Sanitization carrying the field set NIST Section 4.8 requires.

It is built for forensic and IT-asset-disposal work, where the certificate has
to survive scrutiny. Every method names the clause of the standard that
authorises it, verification is mandatory, and the tool refuses to certify a
wipe it could not confirm.

![Sanitize page with an external drive selected](docs/images/sanitize-drive.png)

---

## Status

| Area | State |
|---|---|
| File and folder wipe + verification | Working, tested on Windows |
| Whole-drive overwrite + verification | Working on Windows and Linux |
| Certificates, signing, register | Working, tested |
| Signing key protected by passphrase | Working, tested |
| Safety guards | Working, tested |
| Live USB image | **Built** 2026-12-08 (commit `8f4c587`) and written to a stick; **not yet boot-tested** |
| ATA / NVMe drive commands (Purge) | Implemented with bus-aware auto-selection; parsers and logic unit-tested, **never run on real hardware** |
| Third-party certification | **None.** See [validation](docs/validation.md) |

Read [Limitations](#limitations) before using this on anything that matters.

---

## Screenshots

| | |
|---|---|
| ![A whole-drive wipe in progress](docs/images/drive-wipe-progress.png) | ![A verified file wipe](docs/images/file-wipe-verified.png) |
| **Drive wipe in progress**: speed, elapsed time and time left; the laptop is kept awake | **Verified result**: the overwrite was read back before the file was deleted |
| ![Verify page with the register](docs/images/verify.png) | ![Settings page](docs/images/settings.png) |
| **Verify**: check a certificate's signature, re-read media, search the register | **Settings**: signing key, environment, file locations, available methods |
| ![Type ERASE to confirm](docs/images/confirm-erase.png) | ![Unlock the signing key](docs/images/unlock-key.png) |
| **Type-to-confirm** before anything is destroyed | **Passphrase** unlocks the signing key once per session |

---

## Quick start (Windows)

Needs Python 3.9 or later.

```powershell
git clone https://github.com/vishweshbhat/Secure-Wipe-2.0
cd Secure-Wipe-2.0
python -m venv .venv
.venv\Scripts\activate
pip install -r ui/requirements.txt
```

Create the signing key once. It asks for a passphrase of at least 12
characters; the private key is stored encrypted with it. **Back the key up and
keep the passphrase safe; neither can be recovered.**

```powershell
python tools/generate_keys.py
```

Start ByteShift:

```powershell
python ui/main.py
```

Files and folders work from a normal terminal. **Whole drives need an
Administrator terminal** (right-click Start, then Terminal (Admin)).

On Linux use `source .venv/bin/activate` and `sudo .venv/bin/python ui/main.py`
for drives. Full instructions: [Installation](docs/installation.md).

ByteShift opens with a full-screen intro video (`ui/assets/intro.mp4`; click or
press any key to skip, or start with `--no-intro`). An `intro.mp4` next to
`ByteShift.exe`, or in the repository root, replaces it.

### Portable Windows build

To give ByteShift to another Windows PC without installing Python:

```powershell
pip install -r requirements-dev.txt
python packaging/build_windows.py
```

This writes `dist\ByteShift-<version>-windows.zip`. On the other PC, unzip it
somewhere writable (Desktop, Documents, a USB stick) and run `ByteShift.exe`.
It asks for Administrator access once at launch, shows no console windows, and
keeps its keys and certificates in `keys` and `reports` next to the exe. The
zip never contains a key: create one in Settings on the new PC, or copy your
`keys` folder over yourself. The build is not code-signed, so SmartScreen asks
once: More info, then Run anyway.

---

## How to use it

Every job is the same three steps, then a simulation, then the real thing.

**1. Choose what to sanitize**

- **File**: overwritten, read back, then deleted.
- **Folder**: every file inside is wiped and verified, then the empty folders
  are removed. One certificate covers the folder.
- **Whole drive**: an external HDD, SSD or pen drive. The drive running Windows
  is shown but cannot be selected. Check the serial number against the label.
  If the drive is mounted, press **Dismount volumes** (this erases nothing).

Set the **media type** (Magnetic for hard disks, Flash Memory for SSDs and pen
drives). It decides which NIST caveats the certificate carries.

**2. Method and verification**

**Overwrite – single pass, zeros** is the NIST Clear method and is enough for
hard disks. **Full** verification reads every byte back; **Sampling** reads at
least 10 % following NIST Section 4.7.3 and is faster on large drives.

**3. Certificate details**

Operator, organisation, asset number and media source. They can be remembered
between sessions; the section folds away once filled in.

**Then**

1. Leave **Simulation** selected and press **Run simulation**. Every safety
   check runs and nothing is written.
2. Switch to **Live wipe**, press **Erase permanently** and type `ERASE`.
3. Look for the green **Sanitization verified**. The signed JSON and printable
   PDF certificate are in `reports/`.

A whole drive takes hours: roughly the drive's size divided by its write speed,
and the same again for a full read-back. Keep the laptop plugged in and the lid
open. ByteShift keeps Windows from sleeping while a job runs and warns you if
you try to close it mid-wipe.

Step-by-step guide: [Operator guide](docs/operator-guide.md).

---

## The bootable USB stick

For a machine's own system disk, for hidden areas (HPA/DCO), and for
drive-level Purge commands, boot ByteShift from USB instead of Windows. The
image is Debian 12 with no desktop, starts straight into ByteShift, mounts
nothing automatically, and boots on BIOS and UEFI including Secure Boot.

Build it on Debian or Ubuntu (WSL works):

```bash
sudo apt install live-build xorriso
sudo ./iso/build.sh
```

The stick carries a small `persistence` partition that keeps the signing key
and certificates across reboots. The key on it is passphrase-encrypted, so
copying the stick does not give anyone the ability to sign certificates.

Details, boot options and the commissioning checklist: [iso/README.md](iso/README.md).

> **The internal disk is not protected when you boot from the stick.** It is no
> longer the running system, so it is a selectable target. Check the serial
> number of every drive before a live wipe.

---

## How the wipe works

```
select drive ──> safety guards ──> pre-flight ──> wipe ──> verify ──> sign certificate
                  (fail closed)     (Linux only)              (mandatory)
```

1. **Safety guards** refuse the system disk, the disk ByteShift runs from, live
   boot media, anything mounted, and anything whose state cannot be
   determined.
2. **Pre-flight** (Linux): `hdparm -I` for frozen or password-locked drives,
   `hdparm -N` and `--dco-identify` for hidden capacity, `nvme id-ctrl` for the
   sanitize actions an NVMe controller supports.
3. **Overwrite**: a 512-byte tile is written from the first sector to the last
   in 4 MiB blocks, flushed after each pass. Single pass writes zeros; the
   three-pass option writes a random pattern, its inverse, then the pattern
   again.
4. **Verify**: every byte (or a NIST 4.7.3 sample) is compared with the pattern
   that should be there. A file is deleted only after it verifies.
5. **Drive commands** (Linux): ATA Secure Erase for hard disks; ATA Sanitize
   block erase for SATA SSDs; NVMe Sanitize block or crypto erase for NVMe.
   These are verified by sampling the same locations before and after.
6. **Certificate**: JSON signed with RSA-PSS / SHA-256, plus a PDF with
   signature lines. Anyone with the public key can check it, with ByteShift or
   OpenSSL.

---

## What it implements

| Method | Category | Media | NIST reference | Platform |
|---|---|---|---|---|
| Overwrite – single pass, zeros | Clear | Any | Table A-5 / A-8, Clear | Windows, Linux |
| Overwrite – three pass, invert | Clear | Any | Table A-5, Purge opt. 1a (three-pass form) | Windows, Linux |
| ATA SECURITY ERASE UNIT | Purge | Magnetic | Table A-5, Purge opt. 2 | Linux |
| ATA SANITIZE – block erase | Purge | Flash | Table A-8, Purge opt. 1a | Linux |
| NVMe Sanitize – block erase | Purge | Flash | Table A-8, Purge opt. 1a | Linux |
| NVMe Sanitize – crypto erase | Purge | Flash | Section 2.6; Table A-8 opt. 1b | Linux |
| NVMe Format NVM | Purge | Flash | Table A-8, Purge | Linux |
| Cryptographic Erase | Purge | SED | Section 2.6, Appendix D | Linux |

**A single pass is enough for Clear.** Tables A-5 and A-8 call for "at least a
single write pass with a fixed data value, such as all zeros". The 35-pass
Gutmann and multi-pass DoD patterns target 1990s encoding schemes and are not
required by SP 800-88.

**Overwriting an SSD is not a Purge.** The controller remaps writes, so old data
survives in spare and retired flash blocks that no overwrite reaches. Use a
drive-level Purge from the USB stick. See [Media types](docs/media-types.md).

---

## Signing key

- Created by `tools/generate_keys.py`, or **Settings → Generate keypair**.
- The private key is standard encrypted PKCS#8: AES-256-CBC, key derived with
  PBKDF2-HMAC-SHA256 at **600,000 iterations**. A copied key file cannot sign
  anything without the passphrase.
- The passphrase is asked once per session, before the first job, and kept in
  memory only. **Settings → Lock now** forgets it.
- Give clients the **public** key and its fingerprint so they can verify your
  certificates.
- Replacing the key makes every certificate already issued unverifiable.

---

## Limitations

- **File and folder wipes are narrower than NIST Clear.** They overwrite the
  blocks currently holding the file. Copies in OneDrive or other cloud
  storage, the Recycle Bin, shadow copies, temporary files, filesystem
  journals and old SSD blocks are not reached. For evidentiary work, wipe the
  whole drive.
- **Overwriting flash is incomplete by nature.** See above.
- **On Windows, hidden areas (HPA/DCO) and retired sectors are not checked.**
  Use the USB stick for evidentiary work.
- **The drive commands have never run against physical hardware here.**
- **The USB image has been built but not yet booted.** Treat the first boot as
  commissioning; follow the checklist in [iso/README.md](iso/README.md).
- **No independent certification.** For accredited casework this is the gap
  that code cannot close; it requires an external assessment (for example
  ADISA or Common Criteria).
- **Verification sees what the controller exposes.** On flash, read-back
  confirms the logical view, not the physical NAND.

### Drive-level Purge: auto-selection and verification

On the Linux boot media, **Auto - strongest Purge** reads the drive's bus and
queried capabilities and issues the strongest NIST Purge the hardware actually
supports: NVMe Sanitize block (or crypto) erase, ATA Sanitize block erase for
SATA flash, or ATA Secure Erase for magnetic disks. It never offers a command
the bus cannot carry, and never a method that is only a Clear on the target
media (so it refuses, rather than mislabel, ATA Secure Erase on flash). When no
Purge qualifies it says so instead of downgrading silently.

Verification matches the method: block erase and Format are checked for a
uniform erased readback with no residual data (so an already-blank SSD passes),
while crypto erase and ATA Secure Erase are checked by before/after change and
report **inconclusive** - never a false pass - when the drive held no
distinctive data to compare. A sanitize is accepted only once it is observed to
run for this invocation, so a stale status from a previous sanitize cannot
certify a wipe that never happened.

> **Still unvalidated on hardware.** This logic has unit tests but has never run
> against a physical drive. Treat the first real run as commissioning, and
> confirm the result with an independent recovery test.

---

## Testing

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

42 tests: file and folder wipes, sampling alignment, every safety guard,
certificate signing and tamper detection, key protection, and the interface
flow. No hardware is needed and nothing outside a temporary folder is written.

---

## Documentation

| For | Document |
|---|---|
| Operators | [Installation](docs/installation.md) · [Operator guide](docs/operator-guide.md) · [Media types](docs/media-types.md) · [Safety](docs/safety.md) · [Troubleshooting](docs/troubleshooting.md) |
| Assessors | [NIST compliance](docs/nist-compliance.md) · [Verification](docs/verification.md) · [Certificates](docs/certificates.md) · [Validation](docs/validation.md) |
| Maintainers | [Architecture](docs/architecture.md) · [Changelog](CHANGELOG.md) |

## Project layout

```
src/          Wipe engine, verification, certificates, keys, device handling
ui/           PySide6 interface (Sanitize / Verify / Settings)
tests/        pytest suite
tools/        Key generation
iso/          Bootable USB image (Debian live-build)
docs/         Documentation and screenshots
```

## Reference

NIST Special Publication 800-88 Revision 1, *Guidelines for Media Sanitization*,
Kissel, Regenscheid, Scholl and Stine, December 2014.
<https://doi.org/10.6028/NIST.SP.800-88r1>

## License

MIT. See [LICENSE](LICENSE).

[spec]: https://doi.org/10.6028/NIST.SP.800-88r1
