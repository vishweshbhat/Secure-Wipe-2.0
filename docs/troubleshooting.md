# Troubleshooting

---

## Frozen drive

```
Drive is frozen; ATA security commands will be rejected.
```

The BIOS issued `SECURITY FREEZE LOCK` at power-on. The drive will reject
security commands until it is power-cycled **independently of a reboot** — a
warm reboot does not clear it, because the firmware re-issues the freeze.

In order of preference:

1. **Suspend to RAM.** Tick *Attempt to unfreeze* in the interface, or manually:

   ```bash
   rtcwake -m mem -s 5
   hdparm -I /dev/sdX | grep -i frozen
   ```

   Most firmware does not re-issue the freeze on resume.

2. **Hot-plug the drive.** With the machine running, unplug the SATA **data**
   cable, then the **power** cable. Wait a few seconds. Reconnect **power
   first**, then data. The drive re-initializes unfrozen.

3. **Move it to a different controller.** Some HBAs and add-in cards do not
   freeze attached drives.

4. **Check BIOS/UEFI** for an HDD Security or security-freeze setting.

If none work, use an overwrite method (Clear) instead and record on the
certificate that a Purge was not achievable — or destroy the media physically if
the confidentiality level requires a Purge.

---

## Drive reports no ATA security support

```
/dev/sdX did not report an ATA Security section.
```

Almost always a **USB-SATA bridge**. Most consumer enclosures and docks do not
pass ATA security and sanitize commands through to the drive.

**Connect the drive to a motherboard SATA port.** This is not optional for
drive-level Purge work — an enclosure will either refuse the command or, worse,
report success without issuing it.

If the device is genuinely NVMe, ATA commands do not apply; ByteShift queries
`nvme id-ctrl` instead.

---

## Disk has mounted filesystems

```
/dev/sdX has mounted filesystems (/mnt/evidence). Unmount them before sanitizing.
```

```bash
lsblk /dev/sdX                 # see what is mounted
umount /dev/sdX1               # repeat per partition
swapoff /dev/sdX2              # if a swap partition is active
```

If a mount is busy, `lsof +f -- /dev/sdX1` or `fuser -m /dev/sdX1` will name the
process holding it.

On the live ISO nothing should be mounted automatically. If something is, report
it — the hardening in the image is meant to prevent exactly that.

---

## HPA or DCO detected

```
HPA enabled (234,441,648 of 488,397,168 sectors addressable).
Approximately 121.10 GB is hidden.
```

Part of the drive is not addressable and would be neither sanitized nor
verified. Tick **Reset hidden areas** to restore native capacity first.

To inspect manually:

```bash
hdparm -N /dev/sdX              # current/native max sectors
hdparm --dco-identify /dev/sdX  # DCO real max sectors
```

If the reset fails, the drive may be frozen — clear the freeze first, since DCO
restore typically requires an unfrozen drive.

> An HPA may hold an OEM recovery image and a DCO reset is not generally
> reversible. On a drive scheduled for sanitization that is the intent; on one
> you mean to return intact, check before resetting.

---

## Verification failed

```
Verification failed: device does not hold the expected pattern
```

**Do not simply re-run.** A failed verification is information. The certificate
records the first 32 mismatching offsets with expected and found values — read
them first.

| Pattern in the mismatches | Likely cause |
|---|---|
| Mismatches clustered at one offset range | Bad sectors, or a region the drive silently remapped |
| Everything past a certain offset mismatches | Write truncated — check for a capacity limit (HPA/DCO) or a controller error |
| Scattered single-byte mismatches | Failing media; check `smartctl -a` |
| Nothing matches at all | The write did not reach the device — filesystem mounted, or a bridge that discarded writes |

Check the kernel log for I/O errors:

```bash
dmesg | tail -50
smartctl -a /dev/sdX
```

A drive that cannot be verified cannot be certified. §5 notes that destruction
may be the only option when Clear or Purge verification fails:

> The application of Destructive techniques may be the only option when the media
> fails and other Clear or Purge techniques cannot be effectively applied to the
> media, or when the verification of Clear or Purge methods fails.

---

## Raw device write fails on Windows

```
Overwrite failed: [Errno 13] Permission denied. Volumes on the device may need
to be dismounted before raw writes are permitted.
```

Windows locks volumes that have mounted filesystems. Either:

- dismount them in Disk Management (right-click → Change Drive Letter and Paths
  → Remove), or
- use `diskpart` → `select disk N` → `offline disk`, or
- **use the live ISO**, which is the better answer for device work anyway.

Confirm the terminal is running as Administrator — the Settings tab shows the
current privilege state.

---

## NVMe sanitize refused

```
The controller does not advertise block-erase in SANICAP (0x1).
Supported: crypto-erase.
```

ByteShift reads the controller's capability field and refuses actions the drive
does not support, rather than issuing a command that silently does nothing.

Check what the controller offers:

```bash
nvme id-ctrl /dev/nvme0 | grep -i sanicap
```

| SANICAP bit | Meaning |
|---|---|
| `0x1` | Crypto erase supported |
| `0x2` | Block erase supported |
| `0x4` | Overwrite supported |

If Sanitize is unsupported entirely, fall back to NVMe Format NVM — weaker,
because it does not guarantee coverage of unmapped areas and reports no
progress.

---

## Sanitize appears to hang

Block erase is usually fast. Overwrite sanitize on a large drive can take hours,
and ATA secure erase reports its own estimate:

```bash
hdparm -I /dev/sdX | grep -i "for SECURITY ERASE"
```

Progress is polled and displayed. To check independently:

```bash
nvme sanitize-log /dev/nvme0        # NVMe
hdparm --sanitize-status /dev/sdX   # ATA
```

**Do not power-cycle mid-sanitize.** An interrupted ATA sanitize can leave the
drive in a sanitize-frozen state requiring an explicit exit-failure-mode command.

Conversely, a secure erase that finishes *far faster* than the drive's own
estimate is suspicious — some implementations return success without doing the
work. That is exactly what the validation protocol is for.

---

## Certificate fails to verify

```
Signature does not match the certificate contents
```

The certificate was modified after signing — even a whitespace change inside a
value, or an edited field. This is the intended behaviour.

```
Certificate was signed by a different key (certificate: ..., supplied key: ...)
```

You have the wrong public key. The fingerprint in the certificate envelope tells
you which key signed it; find that installation's `public.pem`.

```
Document is not a signed ByteShift certificate
```

Wrong file — this is probably the register (`wipe_history.json`) or a
pre-2.0 report rather than a certificate.

---

## Signing key missing

```
No signing key was found.
```

```bash
python tools/generate_keys.py
```

On the live ISO without persistence, the key is regenerated every boot and
certificates from different sessions cannot be verified against each other. Set
up persistence — see [iso/README.md](../iso/README.md).

---

## GUI will not start on the live ISO

Switch to a console with **Alt+F2** and check:

```bash
journalctl -u byteshift -f
```

Common causes:

- **Graphics driver.** Reboot and add `nomodeset` at the boot menu (Tab on BIOS,
  `e` on UEFI).
- **Missing Qt libraries.** Should not happen in a correctly built image; if it
  does, the package list in `iso/config/package-lists/` is incomplete for that
  base distribution.

Run it manually to see the error directly:

```bash
cd /opt/byteshift && ./.venv/bin/python ui/main.py
```

---

## Live ISO will not boot

- **Secure Boot.** The image is unsigned. Disable Secure Boot in firmware, or
  sign the bootloader yourself.
- **Legacy vs UEFI.** The image is hybrid and should boot either way. If one
  fails, try the other explicitly from the firmware boot menu.
- **Bad write.** Verify the stick against the published checksum:

  ```bash
  sha256sum -c byteshift-*.iso.sha256
  ```

---

## Getting diagnostic detail

The Settings tab reports platform, Python version, privilege state, available
methods per media type, and — on the live ISO — the image build, kernel, and the
`hdparm`/`nvme-cli` versions that will issue the commands. Include that when
reporting a problem.
