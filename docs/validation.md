# Validation

A protocol for commissioning ByteShift in a lab where the certificates will be
relied upon.

NIST §4.7.1 requires verification of sanitization *equipment*, not only of
sanitization *results*. Accreditation schemes (ISO/IEC 17025, and NABL in India)
generally require documented evidence that a tool does what it claims **on the
hardware you actually use**. This document is the protocol; executing it and
retaining the records is the lab's responsibility.

> **Nothing here has been executed in this repository.** No Linux host and no
> sacrificial drives were available. Every drive-level command and the live ISO
> are unvalidated. Treat this as the work that must happen before first use.

---

## What is already tested, and what is not

| Component | Evidence |
|---|---|
| Overwrite methods (file, folder, device) | Executed and verified |
| Verification, full and sampling | Executed; §4.7.3 layout measured |
| Certificate generation, signing, tamper detection | Executed |
| Safety guards | All paths exercised |
| ATA/NVMe output parsers | Unit-tested against captured command output |
| **ATA/NVMe commands themselves** | **Never issued to a physical drive** |
| **HPA/DCO reset** | **Never executed** |
| **Suspend-to-RAM unfreeze** | **Never executed** |
| **Live ISO** | **Never built or booted** |

The distinction matters: a parser test proves ByteShift reads `hdparm` output
correctly. It does not prove `hdparm` erased anything.

---

## Equipment needed

**A Linux host.** The drive-level commands are Linux-only. A spare workstation is
ideal; a VM needs PCIe or controller passthrough, and a USB-passthrough VM is
**not** adequate because USB-SATA bridges alter command behaviour.

**Sacrificial drives — one per class you handle:**

| Class | Why it must be tested separately |
|---|---|
| SATA HDD (magnetic) | ATA Secure Erase path; overwrite is genuinely sufficient here |
| SATA SSD (flash) | ATA Sanitize block erase; overwrite is *not* sufficient |
| NVMe SSD | Different command set entirely (`nvme sanitize`) |
| SED / Opal drive | Cryptographic Erase path |
| A drive with an HPA set | The only way to test detection and reset |

Set an HPA for testing with `hdparm -N` — on a sacrificial drive only.

**An independent recovery tool** from a different developer: `photorec`,
`testdisk`, Autopsy, FTK Imager. §4.7.3 is explicit that secondary verification
should use a separate developer's tool.

**A write blocker** if you will repeat any test against real evidence media.

---

## Protocol

Run per drive model, not per drive class — firmware behaviour varies between
models from the same vendor.

### Step 1 — Record the baseline

```bash
hdparm -I /dev/sdX > baseline-hdparm.txt        # ATA
nvme id-ctrl /dev/nvmeXn1 > baseline-nvme.txt   # NVMe
smartctl -a /dev/sdX > baseline-smart.txt
```

Record make, model, firmware revision, serial, capacity. **Firmware revision
matters** — a firmware update can change sanitize behaviour and invalidates
prior validation.

### Step 2 — Confirm the manufacturer's position

NIST recommends this explicitly for ATA Security:

> use of this command is not recommended without first consulting with the
> manufacturer to verify that the storage device's model-specific implementation
> meets the needs of the organization.

For SEDs, Appendix D lists attributes a device must satisfy before Cryptographic
Erase can be relied on as a Purge. Get the vendor's statement in writing where
you can, and file it with the validation record.

### Step 3 — Write known data

Fill the drive with a recognisable, searchable pattern — not zeros, or you
cannot distinguish "erased" from "never written".

```bash
# A repeating marker across the whole device
yes "BYTESHIFT-VALIDATION-MARKER-2026" | dd of=/dev/sdX bs=1M status=progress
sync
```

Confirm it is present:

```bash
strings -a /dev/sdX | grep -c "BYTESHIFT-VALIDATION-MARKER" 
```

Also create a filesystem with real files on it, so file-carving tools have
recoverable structures to find.

### Step 4 — Pre-flight dry run

In ByteShift, select the drive, set the media type, choose the method, and run a
**dry run**. Confirm:

- the drive is correctly identified (serial matches the label)
- media type detection is correct
- freeze state is reported and matches `hdparm -I`
- HPA/DCO detection matches `hdparm -N` and `--dco-identify`
- for NVMe, advertised sanitize capabilities match `nvme id-ctrl` SANICAP

Record any mismatch — that is a finding, not a nuisance.

### Step 5 — Live sanitization

Run for real. Record wall-clock duration and compare against the drive's own
estimate (`hdparm -I` reports one for ATA security erase). A secure erase that
finishes far faster than the drive's estimate is a red flag — some
implementations return success without doing the work.

### Step 6 — Verify with ByteShift

Confirm the certificate reports verification **Passed** and note the coverage.
Use full verification during validation, even if you will use sampling in
production.

### Step 7 — Attempt recovery independently

**This is the step that produces the evidence an assessor wants.**

```bash
strings -a /dev/sdX | grep -c "BYTESHIFT-VALIDATION-MARKER"   # expect 0
photorec /d recovery-output /dev/sdX                          # expect nothing
```

Also image the drive and examine it with your normal forensic suite. Record:

- occurrences of the marker found (expect zero)
- files carved (expect none)
- any readable structures at all

If **anything** comes back, the method failed for that drive model. Do not use
it for that model; escalate to a stronger method or to physical destruction.

### Step 8 — Verify the certificate

```python
from src.reports import verify_certificate
print(verify_certificate("reports/BS-....json", "keys/public.pem"))
```

Confirm the **Tool Used** field names the expected version — and on the live
ISO, the expected image build and commit.

### Step 9 — Record

File together: baseline output, the ByteShift certificate (JSON and PDF), the
recovery attempt output, duration, operator, date, and the tool/ISO version.
That set is your validation record for that drive model.

---

## Live ISO commissioning

Additionally, before first use:

1. Build from a **clean, committed** tree. Record the ISO SHA-256.
2. Boot on the bench machine. Confirm **both** BIOS and UEFI boot.
3. `lsblk` — confirm attached drives show **no mountpoints**.
4. Generate the signing key, reboot, confirm the same fingerprint appears in
   Settings. This proves persistence works; without it every boot produces a new
   key and certificates cannot be verified against each other.
5. Confirm the certificate's **Tool Used** names the ISO build.
6. Run the full protocol above from the booted image.

---

## Re-validation triggers

Repeat for the affected drive model or the whole set when:

- **Drive firmware is updated** — sanitize behaviour can change
- **A new drive model** enters the workflow
- **ByteShift is updated** — at minimum re-run steps 3–7 on one drive per class
- **The live ISO is rebuilt** — `hdparm`/`nvme-cli` versions change with the base
  distribution
- **Annually**, or on whatever cycle your quality system mandates

`BUILD_INFO` inside the ISO records the exact `hdparm` and `nvme-cli` versions,
which is what lets you tell whether a rebuild changed the tooling.

---

## What validation cannot establish

**Sanitization below the FTL.** Verification and recovery attempts both go
through the drive's own interface. Data in unmapped or over-provisioned NAND is
invisible to both. Only chip-off analysis settles it, and no software tool —
commercial ones included — clears that bar.

**Third-party certification.** Internal validation demonstrates the tool works
on your hardware. It is not the same as independent assessment (ADISA or
equivalent), which some frameworks and tenders require. That is a paid external
engagement and no amount of code substitutes for it.

Where the confidentiality impact is high enough that residual risk in
over-provisioned flash is unacceptable, §5 is clear that Destroy — disintegrate,
shred, incinerate — is the applicable option.
