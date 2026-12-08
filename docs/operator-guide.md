# Operator guide

Running a sanitization job end to end.

---

## Before the first job

1. **Generate the signing key** (once per installation):

   ```bash
   python tools/generate_keys.py
   ```

   Choose a passphrase of at least 12 characters when prompted; the private key
   is stored encrypted with it, and ByteShift asks for it once per session.
   Back up `keys/private.pem` somewhere off the machine. It cannot be
   regenerated, and replacing it makes every certificate already issued
   unverifiable.

2. **Check the Settings tab.** It shows the key fingerprint, where certificates
   are written, whether the process is elevated, and which methods are available
   for each media type on this platform.

3. **Dry-run an unfamiliar target** before doing anything irreversible.

---

## The interface

Three tabs:

| Tab | Purpose |
|---|---|
| **Sanitize** | Run a job and issue a certificate |
| **Verify** | Check a certificate signature, search the register, re-verify media |
| **Settings** | Key management, paths, environment, available methods |

---

## Running a job

### 1. Target

Choose **File**, **Folder** or **Whole device**.

Whole device lists every attached disk with model, capacity, detected media type
and bus. Flags in the listing:

| Flag | Meaning |
|---|---|
| `SYSTEM` | Hosts the running OS — will be refused |
| `BOOT MEDIA` | Holds this ByteShift installation, or is mounted live media — refused |
| `mounted` | Has mounted filesystems — refused until unmounted |
| `removable` | Reported as removable (USB) |

Press **Refresh** after connecting new media.

**Set the media type deliberately.** It selects which Appendix A table applies
and which caveats are printed on the certificate. It is auto-filled when you
select a device, but left as *Unknown* for file and folder targets — because
the file may live on media other than the system disk. See
[media-types.md](media-types.md).

### 2. Method and verification

The method list is filtered to those valid for the selected media type and
platform. The NIST clause authorising the method, and any caveats NIST attaches
to it, appear underneath.

Verification:

- **Full** — reads every addressable byte. NIST calls this the highest assurance
  available outside a laboratory. Default; use it whenever time permits.
- **Sampling** — the §4.7.3 scheme, at least 10 % coverage. For large devices
  where a full read is impractical.

Two options apply to device targets on Linux:

- **Reset hidden areas (HPA/DCO)** — restores the drive to native capacity
  before sanitizing. Without it, a drive with hidden areas is refused rather
  than partially wiped.
- **Attempt to unfreeze a frozen drive** — suspends to RAM and resumes, which
  clears the BIOS freeze lock on most firmware.

### 3. Certificate details

Fill in operator and media fields. These populate the §4.8 certificate; blank
fields print as `-`.

At minimum record:

- **Operator name** and **position/title** — §4.8 requires named personnel
- **Property / asset number** — how your organization tracks the media
- **Media source** — the case, user or system the media came from

Also useful: pre- and post-sanitization classification, post-sanitization
destination (reuse, return, disposal), and whether the data was backed up.

### 4. Dry run, then live

**Dry run is on by default.** It reports what would happen, writes nothing, and
issues a certificate clearly marked as a simulation.

A dry run applies **every safety guard** and runs the read-only pre-flight
checks, so it tells you whether the live run would actually be permitted. It
never changes drive configuration or suspends the machine — it reports what it
*would* do.

Clearing the checkbox turns the banner red. Starting a live run requires typing
`ERASE` into a confirmation dialog.

---

## Reading the result

The result panel reports:

```
Certificate ID : BS-20260915T062422Z-case_evidence.dat
Target         : /dev/sdb
Media type     : Flash Memory
Description    : Purge
Method         : NVMe Sanitize - block erase
NIST reference : Table A-8, Purge option 1a; Appendix C.6
Result         : Success
Pre-flight     : No blocking conditions detected.
Passes         : NVMe Sanitize block-erase: completed
Verification   : Representative Sampling verification PASSED - 2002 location(s),
                 429,499,904 bytes checked (10.00% of target), 0 mismatching byte(s)
```

Check three things:

1. **Result: Success** — the operation completed.
2. **Verification: PASSED** — and at what coverage. A sampling verification is
   not a full one; the percentage is stated.
3. **Pre-flight** — no hidden areas, drive not frozen.

A green **SANITIZATION VERIFIED** banner on the PDF means both the operation and
the verification succeeded. Amber means dry run. Red means the job finished
without verification and the certificate should not be relied on.

---

## Certificates

Each job writes to `reports/`:

- `BS-<timestamp>-<target>.json` — signed, machine-verifiable
- `BS-<timestamp>-<target>.pdf` — printable, with signature lines
- an entry in `reports/wipe_history.json`

The PDF carries printed **Signature** and **Date** lines for both the person who
sanitized and the person who verified, because §4.8 asks for them. Sign the
printed copy if your procedure requires a wet signature.

Details: [certificates.md](certificates.md).

---

## Verifying later

In the **Verify** tab:

**Certificate signature** — select the JSON and press *Verify certificate*. It
reports whether the signature is valid and which key signed it. Any edit to any
field invalidates it.

**Register search** — look up by SHA-256 hash, certificate ID, device serial or
target path.

**Independent media re-verification** — read a target back and confirm it holds
only zeros. Note this checks for zeros, so it applies to media sanitized with
the single-pass zero method, not the three-pass one.

> §4.7.3 asks that at least 20 % of sanitized media be re-verified **with a tool
> from a separate developer**. ByteShift re-verifying its own work does not
> satisfy that. Use a second vendor's tool for the sample.

---

## Job checklist

For casework, a defensible sequence:

1. Record the media identifiers (make, model, serial) before connecting it.
2. Connect the drive to a motherboard port, not a USB bridge, if you intend to
   use a drive-level Purge.
3. Refresh the device list; confirm the target's serial matches the drive.
4. Select the correct media type.
5. Choose the method — Purge for evidentiary disposal, Clear where a Clear is
   sufficient and documented as such.
6. Fill in the certificate fields.
7. **Dry run.** Confirm the pre-flight is clean and the target is the one you
   intend.
8. Live run, typing `ERASE`.
9. Confirm verification passed and at what coverage.
10. File the PDF; keep the JSON for machine verification.
11. For the 20 % secondary sample, re-verify with an independent tool.

---

## Common situations

| Situation | What to do |
|---|---|
| Target is the system disk | Boot the live ISO and sanitize from there |
| Drive is frozen | Tick *Attempt to unfreeze*, or hot-plug it |
| HPA or DCO present | Tick *Reset hidden areas* |
| Disk has mounted filesystems | Press **Dismount volumes** under the drive list (erases nothing; reconnect the drive to remount) |
| USB drive shows media type *Unknown* | Set it yourself: pen drives and memory cards are Flash Memory, a USB hard-disk enclosure is Magnetic |
| Drive in a USB enclosure reports no ATA support | Connect to a motherboard SATA port |
| Verification failed | Do not re-run blindly — see [troubleshooting.md](troubleshooting.md) |

Full list: [safety.md](safety.md) and [troubleshooting.md](troubleshooting.md).
