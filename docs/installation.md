# Installation

---

## Requirements

- **Python 3.9 or later**
- **Windows 10/11** or **Linux**
- For device work: Administrator (Windows) or root (Linux)
- For drive-level Purge methods: Linux with `hdparm` and `nvme-cli`

---

## From source

```bash
git clone https://github.com/vishweshbhat/Secure-Wipe-2.0
cd Secure-Wipe-2.0
python -m venv .venv
```

Activate:

```bash
.venv\Scripts\activate
```

```bash
source .venv/bin/activate
```

Install:

```bash
pip install -r ui/requirements.txt
```

| Package | Used for |
|---|---|
| `PySide6` | Interface |
| `cryptography` | RSA-PSS certificate signing |
| `reportlab` | PDF certificates |

On Linux, add the drive utilities:

```bash
sudo apt install hdparm nvme-cli smartmontools
```

Without these, only the overwrite methods are available; the drive-level Purge
methods and the HPA/DCO and freeze-lock checks are unavailable and the
certificate records that they did not run.

---

## Generate the signing key

Required once before the first job. No key ships with the repository.

```bash
python tools/generate_keys.py
```

Prompts for a passphrase (at least 12 characters; several unrelated words work
well), then writes `keys/private.pem` and `keys/public.pem` and prints the
public key fingerprint.

The private key is encrypted with that passphrase: standard encrypted PKCS#8,
AES-256-CBC, key derived with PBKDF2-HMAC-SHA256 at 600,000 iterations. A
copied key file cannot sign anything without the passphrase, and each guess
costs an attacker 600,000 hash rounds. The passphrase is never stored; the
interface asks for it once per session, before the first job, and keeps the
unlocked key in memory only. **It cannot be recovered if forgotten.**

Options:

| Flag | Effect |
|---|---|
| `--key-dir DIR` | Write elsewhere (default `keys/`) |
| `--key-size {2048,3072,4096}` | Default 4096 |
| `--no-passphrase` | Store the private key unencrypted. Anyone who copies it can sign as you |
| `--force` | Replace an existing key — **invalidates certificates already issued** |

**Back up the private key immediately.** It cannot be regenerated. Replacing it
makes every certificate already issued by this installation unverifiable, which
is why the script refuses to overwrite one without `--force`.

On Windows, restrict access:

```bash
icacls "keys\private.pem" /inheritance:r /grant:r "%USERNAME%:R"
```

Distribute `keys/public.pem` to anyone who needs to verify your certificates.

---

## Run

```bash
python ui/main.py
```

File and folder work runs with ordinary user rights. Device work needs
elevation:

```bash
sudo .venv/bin/python ui/main.py
```

On Windows, launch the terminal as Administrator first. The Settings tab shows
whether the current process is elevated.

---

## Live ISO

For evidentiary work, build the bootable image. It is the only configuration
that can sanitize a machine's own system disk, reset HPA/DCO, or issue
drive-level Purge commands — and it mounts nothing automatically.

On a Debian or Ubuntu host:

```bash
sudo apt install live-build xorriso
sudo ./iso/build.sh
```

Produces `iso/out/byteshift-<version>-<commit>-amd64.iso` plus a SHA-256.
Expect 1.2–1.6 GB and 15–40 minutes.

Write it to a USB stick:

```bash
sudo dd if=iso/out/byteshift-*.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Check `lsblk` first. `dd` will not ask.

Add persistence so the signing key and certificates survive a reboot:

```bash
sudo ./iso/setup-persistence.sh /dev/sdX
```

Full details, boot parameters and the commissioning checklist:
[iso/README.md](../iso/README.md).

> The ISO has never been built or booted from this repository — no Linux build
> host was available. Treat the first build as commissioning work.

---

## Platform differences

| Capability | Windows | Linux |
|---|---|---|
| File / folder sanitization | Yes | Yes |
| Device overwrite (Clear) | Yes | Yes |
| Verification, full and sampling | Yes | Yes |
| Certificates and signing | Yes | Yes |
| ATA Secure Erase / Sanitize | No | Yes |
| NVMe Sanitize / Format | No | Yes |
| Cryptographic Erase | No | Yes |
| HPA / DCO detection and reset | No | Yes |
| Freeze-lock detection and unfreeze | No | Yes |
| Sanitize the running system disk | No | Live ISO only |

On Windows the pre-flight checks cannot run at all. ByteShift records that on
the certificate rather than staying silent — but it means a Windows certificate
cannot rule out hidden areas. **Use the Linux live image for evidentiary work.**

---

## Where things are written

| Path | Contents |
|---|---|
| `keys/` | Signing keypair — gitignored, back it up |
| `reports/` | Certificates and the register — gitignored |
| `reports/wipe_history.json` | The sanitization register |

Both are gitignored: certificates name real media, case sources and operators.

---

## Verifying the install

```bash
python -c "import sys; sys.path.insert(0,'.'); \
from src import nist, verify, device, wipe_engine, keys, reports, drive_commands; \
print('ByteShift', nist.TOOL_VERSION, '-', len(nist.METHODS), 'methods')"
```

Then run a dry run against a scratch file. It should report success, leave the
file intact, and issue a certificate marked as a simulation.

---

## Troubleshooting installation

**`ModuleNotFoundError: No module named 'PySide6'`** — the virtualenv is not
activated, or `pip install -r ui/requirements.txt` was run against a different
interpreter.

**Qt fails to start on Linux** with `could not load the Qt platform plugin
"xcb"` — install the X libraries Qt needs:

```bash
sudo apt install libxcb-cursor0 libxcb-xinerama0 libxkbcommon-x11-0 \
  libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
  libxcb-render-util0 libxcb-shape0
```

**No devices listed on Linux** — `lsblk` must be present and the process needs
permission to read block devices. Run with `sudo`.

**No devices listed on Windows** — device enumeration uses PowerShell
`Get-Disk`, which needs the Storage module (present on Windows 8 and later).

More: [troubleshooting.md](troubleshooting.md).
