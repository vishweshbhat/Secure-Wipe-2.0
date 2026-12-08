# ByteShift live ISO

A bootable Debian image that runs ByteShift as root with **no desktop
environment and nothing auto-mounted**. This is the configuration intended for
evidentiary work: it can sanitize a machine's internal system disk, and it can
reset HPA/DCO and issue drive-level Purge commands, none of which are possible
from a running Windows install.

> **Built, not yet booted.** The first image was built on 2026-12-08 from
> commit `8f4c587` (Debian 12.15, kernel 6.1.0-57, 894 MB) under WSL2 with
> Debian's own `live-build` 1:20230502, and written to a USB stick with a
> persistence partition. The application passed its import self-test inside the
> image, and the UEFI bootloader is the Microsoft-signed shim. It has not been
> booted yet: treat the first boot as commissioning work and follow the
> checklist at the end.
>
> Ubuntu's own `live-build` package is an older fork that cannot build Debian
> bookworm; install Debian's package on an Ubuntu or WSL host.

---

## Why a live image

| | Running from Windows | Live ISO |
|---|---|---|
| Sanitize the machine's own system disk | No | **Yes** |
| Reset HPA / DCO | No — `hdparm` is Linux-only | **Yes** |
| ATA Secure Erase, ATA/NVMe Sanitize | No | **Yes** |
| Unfreeze a frozen drive | No | **Yes** (suspend to RAM) |
| Guarantee nothing auto-mounts the target | No | **Yes** |

---

## Building

Needs a Debian or Ubuntu host with `live-build`. The build downloads packages,
so it needs network access, and takes 15–40 minutes.

```bash
sudo apt install live-build xorriso
```

```bash
sudo ./iso/build.sh
```

Options:

```
--distribution NAME   Debian suite (default: bookworm)
--architecture ARCH   Target architecture (default: amd64)
--output DIR          Where to place the ISO (default: iso/out)
--keep-build          Keep the build tree for inspection
```

The result is `iso/out/byteshift-<version>-<commit>-amd64.iso` plus a `.sha256`.
Expect roughly 1.2–1.6 GB.

### Reproducibility

The ISO filename and the `BUILD_INFO` file inside the image both carry the git
commit the build came from. If the working tree is dirty at build time the
commit is suffixed `-dirty` and the script warns, because such an image cannot
be reproduced from the recorded commit alone. **Commit before building an image
you intend to use for casework.**

`/opt/byteshift/BUILD_INFO.packages` inside the image records the exact version
of every Python dependency (`pip freeze`), and `BUILD_INFO` records the Debian
release, kernel, and the `hdparm`/`nvme-cli` versions that will issue the drive
commands.

ByteShift reads `BUILD_INFO` at startup, so the **Tool Used** field on every
certificate names the image build that issued it — which is what lets you tie a
certificate back to a known environment.

---

## Writing to a USB stick

```bash
sudo dd if=iso/out/byteshift-*.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Check `lsblk` first and be certain of the device. `dd` will not ask.

### Adding persistence

Without persistence the signing key is regenerated on every boot, which makes
certificates from different sessions unverifiable against each other. For lab
use you want persistence.

```bash
sudo ./iso/setup-persistence.sh /dev/sdX
```

This adds one partition in the free space after the image, formats it ext4 with
the label `persistence`, and configures live-boot to persist exactly two paths:

```
/opt/byteshift/keys      the signing key
/opt/byteshift/reports   issued certificates and the register
```

The operating system itself stays read-only and reproducible — only your key
and your certificates persist. Existing partitions are not touched, and the
script refuses to run on a device that does not already carry the ByteShift
image, or that has mounted filesystems.

### First boot

Generate the lab signing key once:

```bash
/opt/byteshift/.venv/bin/python /opt/byteshift/tools/generate_keys.py
```

It asks for a passphrase and stores the private key encrypted with it, so the
persistence partition never holds a usable key: whoever copies the stick gets
an encrypted file that cannot sign anything without the passphrase. ByteShift
asks for the passphrase once per boot, before the first job.

A key generated elsewhere can be copied into the persistence partition's
`byteshift/keys/` directory instead; copy `private.pem` and `public.pem`
together.

Then **back the private key up somewhere off the stick**. If the stick is lost
or the key is replaced, every certificate it signed becomes unverifiable.

> The persistence partition itself is not encrypted. Issued certificates and the
> register in `byteshift/reports` are signed, so they cannot be altered without
> detection, but anyone holding the stick can read them.

---

## What the image does at boot

- Boots BIOS or UEFI (hybrid ISO).
- Starts `byteshift.service` on tty1, which runs X and the ByteShift GUI as root.
- Mounts **nothing** automatically: `/etc/fstab` is empty, `swap.target` is
  masked, `udisks2` and friends are masked, mdadm auto-assembly is off, and LVM
  auto-activation is disabled.
- Never blanks the screen or suspends, since a wipe may run for hours.

Switch to a console with **Alt+F2** for `hdparm`, `nvme`, `smartctl`, `lsblk`.
Application log: `journalctl -u byteshift -f`.

### Why nothing is mounted

Two reasons. Mounting a target writes to it before you have chosen to, which on
seized media is unacceptable. And ByteShift's own guard refuses any disk with
mounted filesystems — so an eager automounter would block legitimate targets as
well as risking evidence.

The boot stick itself is always refused as a target: it is both the disk holding
the running tool and a mounted live medium.

---

## Boot parameters

The default append line is:

```
boot=live components quiet splash noeject noswap persistence persistence-encryption=none
```

At the boot menu press **Tab** (BIOS) or **e** (UEFI) to edit. Useful additions:

| Parameter | Effect |
|---|---|
| `toram` | Copy the image to RAM so the USB can be removed. Needs ~2 GB free. |
| `nomodeset` | For machines where X fails to start on the console graphics. |
| `nopersistence` | Ignore the persistence partition for this boot. |
| `persistence-read-only` | Use persistence but do not write to it. |

---

## Commissioning checklist

Before the first real job, on sacrificial hardware:

1. Build the ISO from a **clean, committed** tree. Record the SHA256.
2. Boot it on the bench machine — confirm BIOS and UEFI both work.
3. Confirm `lsblk` shows attached drives with **no mountpoints**.
4. Generate the signing key; reboot; confirm the same key fingerprint appears in
   Settings (proves persistence works).
5. Run a **dry run** against a sacrificial drive. Confirm the pre-flight section
   reports freeze state and HPA/DCO correctly.
6. Write known data to the sacrificial drive, sanitize it for real, and verify.
7. Attempt recovery with an independent tool (`photorec`, FTK Imager, Autopsy)
   and confirm nothing comes back. Keep the output as validation evidence.
8. Confirm the certificate's **Tool Used** field names the ISO build.
9. Repeat 5–7 for each drive class you handle: SATA HDD, SATA SSD, NVMe, and a
   drive with an HPA set.

Steps 6–7 are what turns "the code looks right" into validation evidence an
assessor will accept.

---

## Known gaps

- **Not yet booted.** The image has been built but not booted on hardware.
- **amd64 only** by default. ARM would need a different bootloader path.
- **Secure Boot** uses Debian's Microsoft-signed shim, which needs the firmware
  to trust the Microsoft third-party UEFI CA. Some machines disable that by
  default; allow it in firmware, or turn Secure Boot off.
- **The fail-safe boot entry does not enable persistence**, so the signing key
  is not loaded in that mode.
- **The drive commands remain unvalidated** against physical hardware — the live
  image makes them *reachable*, it does not make them *proven*. See the
  Limitations section of the main README.
