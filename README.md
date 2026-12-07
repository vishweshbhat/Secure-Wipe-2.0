# ByteShift

**Media sanitization and certification to [NIST SP 800-88 Rev. 1][spec].**

ByteShift sanitizes files, folders and whole storage devices, **verifies the
result by reading the media back**, and issues a digitally signed Certificate of
Sanitization carrying the field set NIST Section 4.8 requires.

It is built for forensic and IT-asset-disposal work, where the certificate has
to survive scrutiny — so every method names the clause of the standard that
authorises it, verification is mandatory rather than optional, and the tool
refuses to certify a wipe it could not confirm.

---

## Status

| Area | State |
|---|---|
| File / folder sanitization + verification | Working, tested |
| Whole-device overwrite + verification | Working, tested on Windows and Linux |
| Certificates, signing, register | Working, tested |
| Safety guards | Working, tested |
| ATA / NVMe drive commands (Purge) | Implemented, **parsers tested, commands never run on real hardware** |
| Live ISO | Scripts written and syntax-checked, **never built or booted** |
| Third-party certification | **None.** See [validation](docs/validation.md) |

Read [Limitations](#limitations) before using this on anything that matters.

---

## Quick start

Requires Python 3.9+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r ui/requirements.txt
```

Generate the signing key (once — back it up, it cannot be regenerated):

```bash
python tools/generate_keys.py
```

Run it:

```bash
python ui/main.py
```

Simulation is on by default. Whole-device work needs Administrator (Windows) or
root (Linux). For evidentiary work, build the bootable image instead:

```bash
sudo ./iso/build.sh
```

Full instructions: **[Installation](docs/installation.md)**.

Run the tests (no hardware needed; nothing outside a temp folder is written):

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

---

## Documentation

**For operators**

| Document | What it covers |
|---|---|
| [Installation](docs/installation.md) | Dependencies, platform notes, building the live ISO |
| [Operator guide](docs/operator-guide.md) | Running a job end to end, reading the results |
| [Media types](docs/media-types.md) | HDD vs SSD vs SED, and why overwriting an SSD is not enough |
| [Safety behaviour](docs/safety.md) | Every guard, what trips it, how to clear it |
| [Troubleshooting](docs/troubleshooting.md) | Frozen drives, USB bridges, mount errors, failed verification |

**For assessors and auditors**

| Document | What it covers |
|---|---|
| [NIST SP 800-88 compliance](docs/nist-compliance.md) | Clause-by-clause mapping, and what is deliberately out of scope |
| [Verification](docs/verification.md) | How each method is verified, including the Section 4.7.3 sampling maths |
| [Certificates](docs/certificates.md) | Field mapping, JSON structure, signature scheme, how to verify one |
| [Validation](docs/validation.md) | Protocol for commissioning the tool in an accredited lab |

**For maintainers**

| Document | What it covers |
|---|---|
| [Architecture](docs/architecture.md) | Module map, data flow, how to add a method |
| [Changelog](CHANGELOG.md) | Version history |

---

## What it implements

NIST defines three sanitization categories (Section 2.5):

| Category | Meaning | ByteShift |
|---|---|---|
| **Clear** | Logical techniques over all user-addressable locations | Implemented |
| **Purge** | Techniques that defeat state-of-the-art laboratory recovery | Implemented on Linux via drive commands |
| **Destroy** | Physical destruction | Out of scope — shredding, disintegration, incineration |

### Methods

| Method | Category | Media | NIST reference | Platform |
|---|---|---|---|---|
| Overwrite — single pass, zeros | Clear | Any | Table A-5 / A-8, Clear | Windows, Linux |
| Overwrite — three pass, invert | Clear | Any | Table A-5, Purge opt. 1a (three-pass form) | Windows, Linux |
| ATA SECURITY ERASE UNIT | Purge | Magnetic | Table A-5, Purge opt. 2 | Linux |
| ATA SANITIZE — block erase | Purge | Flash | Table A-8, Purge opt. 1a | Linux |
| NVMe Sanitize — block erase | Purge | Flash | Table A-8, Purge opt. 1a | Linux |
| NVMe Sanitize — crypto erase | Purge | Flash | Section 2.6; Table A-8 opt. 1b | Linux |
| NVMe Format NVM | Purge | Flash | Table A-8, Purge | Linux |
| Cryptographic Erase | Purge | SED | Section 2.6, Appendix D | Linux |

Details and caveats: [NIST compliance](docs/nist-compliance.md).

---

## Three decisions worth knowing

**A single pass is enough for Clear.** Tables A-5 and A-8 say the Clear pattern
"should be at least a single write pass with a fixed data value, such as all
zeros." The 35-pass Gutmann and multi-pass DoD patterns target 1990s encoding
schemes and are not required by SP 800-88. The three-pass option exists because
NIST lists it as an optional form — it writes `P`, `~P`, `P`, so the media ends
holding a **known** value that verification can check for.

**Verification is mandatory.** Appendix A requires it for every Clear and Purge
except degaussing. ByteShift will not report success without it, and a file is
never unlinked until the overwrite has been read back and confirmed. See
[Verification](docs/verification.md).

**Guards fail closed.** If the tool cannot determine whether a disk hosts the
running OS, or cannot enumerate what is mounted on it, it refuses. On a forensic
bench the cost of a false negative is the examiner's own machine — or evidence.
See [Safety behaviour](docs/safety.md).

---

## Limitations

- **File-level wipes are narrower than NIST's Clear.** They sanitize the blocks
  *currently allocated* to the named files. Copies left by journalling,
  snapshots, copy-on-write or wear levelling are not reached. For evidentiary
  work, sanitize the whole device.
- **Overwriting flash is incomplete by nature.** Wear levelling means an
  overwrite cannot reach unmapped physical blocks. Use a drive-level Purge.
  See [Media types](docs/media-types.md).
- **The drive commands have never run against physical hardware here.** Their
  output parsers are unit-tested against captured command output; the commands
  themselves are not validated. See [Validation](docs/validation.md).
- **The live ISO has never been built or booted.** No Linux build host was
  available. Treat the first build as commissioning work.
- **No independent certification.** For accredited casework this is the gap that
  code cannot close; it requires a paid external assessment.
- **Verification sees through the FTL.** On flash, read-back confirms the
  LBA-visible view, not physical NAND. No software tool clears that bar.

---

## Project layout

```
src/          Sanitization engine, verification, certificates, device handling
ui/           PySide6 interface (Sanitize / Verify / Settings)
tests/        pytest suite for the engine, certificates, guards and UI
tools/        Key generation CLI
iso/          Live ISO build (Debian live-build)
docs/         Documentation
```

See [Architecture](docs/architecture.md) for the module map.

---

## Reference

NIST Special Publication 800-88 Revision 1, *Guidelines for Media Sanitization*,
Kissel, Regenscheid, Scholl and Stine, December 2014.
<https://doi.org/10.6028/NIST.SP.800-88r1>

---

## License

MIT. See [LICENSE](LICENSE).

[spec]: https://doi.org/10.6028/NIST.SP.800-88r1
