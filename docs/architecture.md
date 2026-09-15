# Architecture

For maintainers. How the pieces fit and where to extend.

---

## Module map

```
src/
  nist.py            Vocabulary, method registry, caveats, build identity
  device.py          Enumeration, media typing, safety guards
  drive_commands.py  ATA security / HPA / DCO / NVMe sanitize (Linux)
  wipe_utils.py      Overwrite primitives
  verify.py          Section 4.7.3 verification
  wipe_engine.py     Orchestration
  reports.py         Certificate generation, signing, PDF rendering
  keys.py            RSA key management
  wipe_history.py    The register

ui/
  main.py            Entry point, window, navigation
  home_page.py       Sanitize tab
  verify_page.py     Verify tab
  settings_page.py   Settings tab
  theme.py           Shared stylesheet
  navigation.py      Tab bar

tools/generate_keys.py   Key generation CLI
iso/                     Live image build
```

Dependency direction is strictly one-way: `ui` → `src`, and within `src`,
`wipe_engine` depends on everything else while `nist` depends on nothing. There
are no cycles, and no `src` module imports from `ui`.

---

## `nist.py` — the standard as data

The single source of truth for what the tool claims. Everything else reads from
here.

- `Category` — Clear / Purge / Destroy (§2.5)
- `MediaType` — Magnetic / Flash / Hybrid / Unknown (Appendix A)
- `VerificationType` — Full / Sampling / None (§4.7.3)
- `Method` — a frozen dataclass carrying `category`, applicable `media`, the
  NIST `reference` that authorises it, `platforms`, and `caveats`
- `METHODS` — the registry, keyed by method id
- `build_overwrite_plan()` — expands a method into an ordered pass list plus the
  tile verification should expect
- `caveats_for()` — caveats for a method/media combination

> **The enums are deliberately plain `Enum`, not `str, Enum`.** Qt flattens a
> str-Enum to a bare `str` when it round-trips through widget item data, which
> silently breaks `.value` access and identity comparisons. This cost real
> debugging time; do not "simplify" it back.

`TOOL_IDENTIFIER` is assembled at import from `BUILD_INFO` if present, so on the
live ISO the certificate's Tool Used field names the image build and commit.

### Adding a method

1. Define a `Method` in `nist.py` with its NIST reference and caveats.
2. Add it to `METHODS` and, if it is a drive command, to
   `DRIVE_COMMAND_METHODS`.
3. For an overwrite method, extend `build_overwrite_plan()` with its pass
   sequence — **the final pass must write a value the caller knows**, or it
   cannot be verified.
4. For a drive command, implement it in `drive_commands.py` and bind it in
   `wipe_engine._drive_command()`.

The UI picks it up automatically: the method list is generated from
`methods_for(media_type, platform)`.

---

## `verify.py` — Section 4.7.3

Pure functions over a file-like object, so files and raw devices verify through
the same code path.

- `verify_full(stream, length, tile)` — every byte
- `sample_locations(length, subsections)` — the §4.7.3 layout, separated from
  the reading so it can be unit-tested against the standard's requirements
- `verify_sampling(...)` — read and compare at those locations
- `read_samples()` / `verify_crypto_erase()` — before/after comparison for drive
  commands, where the post-erase value is unknown
- `expected_bytes(tile, offset, length)` — the expected value at an arbitrary
  absolute offset, which is what makes sampling possible

Patterns are repeating 512-byte tiles aligned from offset 0, so the expected
byte at offset `O` is `tile[O mod 512]`.

---

## `device.py` — enumeration and guards

Platform-specific enumeration behind one `Device` dataclass.

| Platform | Source |
|---|---|
| Windows | PowerShell `Get-Disk` + `Get-PhysicalDisk`, joined on disk number |
| Linux | `lsblk -J`, plus `findmnt` for the root disk |

`Device.is_system`, `is_boot` and `mountpoints` are **tri-state** — `None` means
detection failed, and `assert_safe_target()` treats that as unsafe. That is
deliberate; see [safety.md](safety.md).

`assert_safe_target()` is the single chokepoint. Every device operation passes
through it, including dry runs.

---

## `drive_commands.py` — vendor commands

Shells out to `hdparm` and `nvme-cli`. Linux only; `require_linux_tools()`
produces an actionable message rather than an obscure failure.

Structure: **parse** and **act** are separate, so the parsers are unit-testable
against captured command output without any hardware.

- `_parse_security_block()` — the `hdparm -I` Security section, handling the
  `not<TAB>flag` negation format
- `detect_hidden_areas()` / `reset_hidden_areas()` — HPA and DCO. DCO is restored
  before the HPA reset, because the DCO caps the native max the HPA reset targets
- `attempt_unfreeze()` — suspend to RAM via `rtcwake`
- `nvme_sanitize()` — checks SANICAP, issues, then polls the sanitize log until
  SSTAT leaves the in-progress state
- `ata_sanitize()` — same shape for ATA

These commands are asynchronous. Polling is not optional: issuing and assuming
success is how you certify a wipe that never happened.

---

## `wipe_engine.py` — orchestration

The only module that knows the whole sequence.

```
sanitize_device()
  ├─ validate method, check platform support
  ├─ assert_safe_target()          ← runs for dry runs too
  ├─ run_preflight()               ← read-only when dry_run
  │    ├─ ATA security state (frozen? locked?)
  │    ├─ HPA / DCO detection, optional reset
  │    └─ NVMe SANICAP
  ├─ if dry_run: describe and return
  ├─ execute: _overwrite_device() or _hardware_sanitize()
  └─ verify, then finish
```

`sanitize_file()` follows the same shape, with one ordering rule that matters:
**verify before unlink**. A failed verification leaves the file in place.

Everything returns a `SanitizationOutcome`, which is the sole input to
certificate generation. If a fact should appear on a certificate, it belongs on
the outcome.

`PreflightResult` distinguishes **blockers** (refuse) from **warnings** (proceed,
but record on the certificate). Windows produces a warning for the checks it
cannot run rather than a blocker, or the tool would be unusable there.

---

## `reports.py` — certificates

```
build_certificate(outcome, media, sanitized_by, verified_by, notes)
  → dict, the §4.8 payload
sign_certificate(certificate, private_key_path)
  → {"certificate": ..., "signature": {...}}
render_pdf(document, path)
generate_certificate(...)   ← does all of the above and writes both files
```

Signing covers a canonical serialization — `sort_keys=True`, separators
`(",", ":")`, UTF-8 — so the signed bytes are reproducible from the parsed
object. The signature envelope sits *outside* the signed payload, which is why
`verify_certificate()` cross-checks the fingerprint against the supplied key
rather than trusting it.

PDF rendering uses reportlab platypus so content flows across pages instead of
being clipped.

---

## UI

PySide6, three pages in a `QStackedWidget`.

Sanitization runs on a `QThread` (`SanitizeWorker`) — a device wipe can run for
hours and must not block the event loop. Progress arrives as a signal carrying
`(fraction, message)`.

The certificate metadata form is built from a dict of field keys, so adding a
field is a one-line change in `_certificate_group()` plus the mapping in
`_on_completed()`.

`theme.py` holds the stylesheet. Note that Qt needs explicit
`QCheckBox::indicator` / `QRadioButton::indicator` styling on a dark palette —
the platform default is nearly invisible.

---

## Testing

There is no automated suite in the repository. Current coverage is manual,
exercised during development:

- **Core** — key generation and overwrite refusal, dry run leaving data intact,
  both overwrite methods with full verification, verification catching tampering,
  the §4.7.3 sampling layout, certificate signing and tamper detection
- **Drive commands** — parser tests against captured `hdparm` and `nvme` output
  for frozen/ready/locked drives, HPA-shrunk and DCO-restricted drives, all
  SANICAP combinations, all SSTAT states
- **Guards** — all seven refusal paths
- **End to end** — the real UI widgets driven through dry run, live wipe,
  certificate issue, register lookup and signature verification

Converting these to `pytest` under `tests/` is the obvious next step. The
parsers and `sample_locations()` are pure functions and would port directly.

---

## Conventions

- **Cite the standard.** Anything implementing a NIST requirement names the
  clause, in a `reference` field where it reaches the certificate, otherwise in a
  short comment. The citation is the justification.
- **Fail closed.** Unknown safety state refuses.
- **Never certify what was not verified.** No path sets `success=True` without a
  verification result.
- **State scope on the certificate** rather than quietly narrowing it.
- Comments explain *why*, not *what*. Most functions need none.
