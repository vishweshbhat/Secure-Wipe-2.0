# Certificates

Implemented in [`src/reports.py`](../src/reports.py). Format and field set follow
NIST SP 800-88 Rev. 1 §4.8 and the sample form in Appendix G.

Each job produces a signed JSON certificate, a printable PDF, and a register
entry.

---

## Where they go

```
reports/
  BS-20260915T062422Z-case_evidence.dat.json   signed, machine-verifiable
  BS-20260915T062422Z-case_evidence.dat.pdf    printable
  wipe_history.json                            the register
```

`reports/` is gitignored — certificates name real media, case sources and
operators, and should not be committed or pushed anywhere.

The certificate ID is `BS-<UTC timestamp>-<target basename>`, unique per job and
stable across the JSON, the PDF and the register.

---

## JSON structure

```json
{
  "certificate": {
    "certificate_id": "BS-20260915T062422Z-case_evidence.dat",
    "standard": "NIST SP 800-88 Rev. 1",
    "tool_used": "ByteShift 2.0 (live ISO 2026.09.15, commit 9fbdb57)",
    "dry_run": false,
    "media": {
      "manufacturer": "", "model": "", "serial_number": "Z9A1BCDE",
      "property_number": "LAB-0042", "media_type": "Magnetic",
      "media_source": "Case 2026-114 seized workstation",
      "pre_sanitization_classification": "Moderate",
      "post_sanitization_classification": "",
      "post_sanitization_destination": "Internal reuse",
      "data_backup": ""
    },
    "sanitization": {
      "target": "/dev/sdb", "target_type": "Device",
      "description": "Clear",
      "method_used": "Overwrite - single pass, zeros",
      "method_reference": "Table A-5 / Table A-8, Clear",
      "passes_applied": ["Pass 1 of 1: zeros"],
      "bytes_written": 160000, "target_size_bytes": 160000,
      "pre_sanitization_sha256": "1478d696...",
      "started_at": "2026-09-15T06:24:22.509978+00:00",
      "completed_at": "2026-09-15T06:24:22.537263+00:00",
      "result": "Success", "error": ""
    },
    "verification": {
      "verification_method": "Full", "result": "Passed",
      "locations_checked": 1, "bytes_checked": 160000,
      "target_size_bytes": 160000, "coverage_percent": 100.0,
      "mismatching_bytes": 0, "first_mismatches": [], "note": ""
    },
    "preflight": {
      "device": "/dev/sdb",
      "ata_security": { "supported": true, "frozen": false, "locked": false },
      "hidden_areas": { "hpa_enabled": false, "hidden_sectors": 0 },
      "nvme_sanitize_capabilities": null,
      "actions_taken": [], "blockers": [], "warnings": [],
      "summary": "No blocking conditions detected."
    },
    "personnel": {
      "sanitized_by": { "name": "V. Bhat", "title": "Forensic Examiner",
                        "organization": "Vedicon", "location": "Lab 1",
                        "contact": "+91-..." },
      "verified_by":  { "...": "..." }
    },
    "caveats": ["..."],
    "notes": ""
  },
  "signature": {
    "algorithm": "RSASSA-PSS with SHA-256",
    "canonicalization": "UTF-8 JSON, sorted keys, separators (',', ':')",
    "public_key_fingerprint": "16bc:ec3e:94a2:...",
    "value": "372ff62f2c292f3e..."
  }
}
```

The `certificate` object is the signed payload. The `signature` object is the
envelope and is **not** covered by the signature — which is why the key
fingerprint inside it is cross-checked against the supplied public key during
verification.

---

## §4.8 field mapping

| §4.8 field | JSON path |
|---|---|
| Manufacturer | `certificate.media.manufacturer` |
| Model | `certificate.media.model` |
| Serial Number | `certificate.media.serial_number` |
| Property Number | `certificate.media.property_number` |
| Media Type | `certificate.media.media_type` |
| Media Source | `certificate.media.media_source` |
| Pre-Sanitization Classification | `certificate.media.pre_sanitization_classification` |
| Sanitization Description | `certificate.sanitization.description` |
| Method Used | `certificate.sanitization.method_used` |
| Tool Used (including version) | `certificate.tool_used` |
| Verification Method | `certificate.verification.verification_method` |
| Post-Sanitization Classification | `certificate.media.post_sanitization_classification` |
| Post-Sanitization Destination | `certificate.media.post_sanitization_destination` |
| Data Backup | `certificate.media.data_backup` |
| Name / Title / Location / Contact | `certificate.personnel.{sanitized,verified}_by.*` |
| Date | `certificate.sanitization.completed_at` |
| Signature | PDF signature line + `signature.value` |

Fields beyond the required set — NIST clause reference, passes applied,
verification coverage and mismatches, pre-flight findings, caveats — are
additions, not substitutions.

---

## The PDF

Two pages, banner-coded at the top:

| Banner | Meaning |
|---|---|
| Green — **SANITIZATION VERIFIED** | Operation and verification both succeeded |
| Amber — **DRY RUN, NO DATA WAS DESTROYED** | Simulation only |
| Red — **SANITIZATION NOT VERIFIED** | Finished without a passing verification |

Sections: Media Information, Sanitization Details, Verification, Pre-flight
Checks, Pre-Sanitization Digest, Personnel, Digital Signature, Scope and
Limitations, Notes.

Personnel blocks carry printed **Signature** and **Date** lines for both the
person who sanitized and the person who verified, since §4.8 asks for a
signature. The *Scope and Limitations* section prints the NIST caveats that
apply to the method and media used — for example the flash unmapped-media
caveat, or the file-scope caveat.

---

## Signature scheme

| Property | Value |
|---|---|
| Algorithm | RSASSA-PSS, SHA-256, MGF1-SHA256, maximum salt length |
| Key size | 4096-bit RSA by default (2048 and 3072 selectable) |
| Signed bytes | Canonical JSON of the `certificate` object |
| Canonicalization | UTF-8, `sort_keys=True`, separators `(",", ":")` |
| Key identification | SHA-256 of the DER SubjectPublicKeyInfo, in colon-separated groups |

Canonicalization is what makes verification reproducible: the signed bytes are
regenerated deterministically from the parsed object, so formatting or key order
in the stored file is irrelevant while any change to a *value* invalidates the
signature.

The fingerprint in the envelope is compared against the supplied public key
before signature verification, so a certificate signed by a different key is
reported as such rather than simply "invalid".

---

## Verifying a certificate

**In the interface** — Verify tab, select the JSON, optionally supply a public
key (the installation's own is used otherwise), press *Verify certificate*.

**In Python:**

```python
from src.reports import verify_certificate

valid, message = verify_certificate(
    "reports/BS-20260915T062422Z-case_evidence.dat.json",
    "keys/public.pem",
)
print(valid, message)
```

**Tampering is detected.** Changing any field — a serial number, a timestamp,
the verification result, even the fingerprint in the envelope — produces
`Signature does not match the certificate contents`. This is covered by the test
suite.

Distribute `keys/public.pem` to anyone who needs to verify your certificates.
Publishing the fingerprint separately (on letterhead, a website, or a signed
email) lets a recipient confirm they have the right key.

---

## The register

`reports/wipe_history.json` is an append-only list, one condensed entry per
certificate:

```json
{
  "certificate_id": "BS-20260915T062422Z-case_evidence.dat",
  "target": "/dev/sdb", "target_type": "Device",
  "media_type": "Magnetic", "serial_number": "Z9A1BCDE",
  "sanitization_description": "Clear",
  "method_used": "Overwrite - single pass, zeros",
  "result": "Success",
  "verification_method": "Full", "verification_result": "Passed",
  "pre_sanitization_sha256": "1478d696...",
  "completed_at": "2026-09-15T06:24:22+00:00",
  "dry_run": false,
  "public_key_fingerprint": "16bc:ec3e:...",
  "json_certificate": "...", "pdf_certificate": "..."
}
```

Written atomically — the file is replaced in one step, so an interrupted run
cannot truncate the history. Searchable by hash, certificate ID, serial or
target path.

§4.8 notes that the value of certificates depends on records being kept across
the media lifecycle, not just at sanitization:

> If records are maintained when the media is introduced to the environment,
> when the media leaves the place it was last used, and when it reaches the
> sanitization destination, the organization can most effectively identify how
> well media sanitization is being applied across the enterprise.

The register covers the sanitization event. The rest is your asset tracking.

---

## Retention

- **Keep the JSON**, not just the PDF. Only the JSON can be machine-verified.
- **Keep the public key** alongside your archive, or the certificates become
  unverifiable when the installation is gone.
- **Never replace the private key** without retiring it deliberately —
  `tools/generate_keys.py` refuses to overwrite one for this reason. If you must
  rotate, archive the old public key with the certificates it signed.
- On the live ISO, keys and certificates live on the persistence partition. Back
  that up; a lost USB stick takes the signing key with it.
