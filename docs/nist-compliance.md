# NIST SP 800-88 Rev. 1 compliance

Clause-by-clause mapping between *Guidelines for Media Sanitization* (December
2014) and what ByteShift implements. Section and table numbers refer to that
publication throughout.

This document states what the tool does and, equally, what it does not. A claim
of conformance that glosses over gaps is worse than no claim, because it is the
gaps an assessor will test.

---

## Conformance summary

| Clause | Subject | State |
|---|---|---|
| §2.5 | Clear / Purge / Destroy | Clear and Purge implemented; Destroy out of scope |
| §2.6 | Cryptographic Erase | Implemented; §2.6.1 prohibitions surfaced to the operator |
| §2.8 | Sanitization scope | Whole-device and file-level, with scope stated on the certificate |
| §4.7.1 | Verification of equipment | **Operator responsibility** — not automated |
| §4.7.2 | Verification of personnel | **Operator responsibility** — not automated |
| §4.7.3 | Verification of results | Implemented: full and sampling |
| §4.8 | Documentation | Implemented: full field set |
| Table 5-1 | Method summary | Clear and Purge implemented |
| Table A-5 | Magnetic media | Clear and Purge implemented |
| Table A-7 | Optical media | **Not applicable** — no optical support |
| Table A-8 | Flash memory | Clear and Purge implemented |
| Table A-9 | RAM / ROM | **Not applicable** |
| Tables A-1..A-4, A-6 | Hard copy, networking, mobile, equipment, peripheral | **Not applicable** |
| Appendix D | Cryptographic Erase device guidelines | Considerations surfaced; device attestation is the operator's |
| Appendix G | Certificate form | Implemented as JSON + PDF |

---

## §2.5 — Types of sanitization

> *Clear applies logical techniques to sanitize data in all user-addressable
> storage locations for protection against simple non-invasive data recovery
> techniques.*

Implemented as overwrite through the standard read/write interface, in two
forms (see Table A-5 / A-8 below). The category appears on the certificate as
the **Sanitization Description** field.

> *Purge applies physical or logical techniques that render Target Data recovery
> infeasible using state of the art laboratory techniques.*

Implemented as drive-level commands issued through `hdparm` and `nvme-cli`:
ATA SECURITY ERASE UNIT, ATA SANITIZE, NVMe Sanitize and Cryptographic Erase.
Linux only.

> *Destroy renders Target Data recovery infeasible … and results in the
> subsequent inability to use the media for storage of data.*

**Out of scope.** Shredding, disintegration, pulverizing, incineration and
degaussing are physical processes outside a software tool. Where Clear or Purge
cannot be applied or fails verification, Section 5 directs that Destroy may be
the only option — ByteShift reports the failure and leaves that decision to the
operator.

---

## §2.6 — Cryptographic Erase

Implemented via ATA sanitize crypto scramble and NVMe Sanitize crypto erase.

§2.6.1 states CE **must not** be used where encryption was enabled after
sensitive data was already stored unencrypted, or where that is unknown. This is
a property of the media's history that no tool can determine, so ByteShift
surfaces it as a caveat attached to the method and prints it in the *Scope and
Limitations* section of the certificate. The determination remains the
operator's.

§2.6.3 notes that escrowed or backed-up keys undermine CE. Also out of the
tool's knowledge, also surfaced as a caveat.

Verification of CE follows §4.7.3's before/after sampling comparison rather than
comparing against a known value — see [verification.md](verification.md).

Appendix D lists attributes a device must satisfy before CE can be relied upon.
ByteShift does not attest to these; confirming them with the manufacturer is
part of commissioning a drive model. See [validation.md](validation.md).

---

## §2.8 — Sanitization scope

Section 2.8 distinguishes sanitizing an entire device from sanitizing part of
one. ByteShift supports both and **states which was done on the certificate**:

- **Device** — the whole addressable media.
- **File / Folder** — only the blocks currently allocated to the named files.

Every file-level certificate carries this caveat verbatim:

> This operation sanitized the blocks currently allocated to the named file(s)
> only. NIST defines Clear over all user-addressable locations (Table 5-1);
> earlier copies left by filesystem journalling, snapshots, defragmentation or
> copy-on-write are outside the scope of a file-level overwrite and are not
> covered by this certificate.

For evidentiary work, sanitize the whole device.

---

## §4.7 — Verify methods

### §4.7.1 Verification of equipment — *operator responsibility*

> *If the organization is using sanitization tools … then equipment calibration,
> as well as equipment testing, and scheduled maintenance, is also needed.*

Not automated. [validation.md](validation.md) provides a protocol for
commissioning the tool and re-validating it.

### §4.7.2 Verification of personnel competencies — *operator responsibility*

> *Organizations should ensure that equipment operators are competent to perform
> sanitization functions.*

Not automated. The certificate records the named operator and their
position/title for both sanitization and verification, which is the record NIST
asks for; competence itself is an organizational control.

### §4.7.3 Verification of sanitization results — **implemented**

> *the highest level of assurance of effective sanitization (outside of a
> laboratory) is typically achieved by a full reading of all accessible areas to
> verify that the expected sanitized value is in all addressable locations.*

Implemented as **Full** verification.

> *Select pseudorandom locations … The suggested minimum number of subsections
> for a storage device leveraging LBA addressing is one thousand. Select at least
> two non-overlapping pseudorandom locations from within each subsection … In
> addition … include the first and last addressable location … the resulting
> verification should cover at least 10 % of the media.*

Implemented as **Sampling** verification, to the letter. Measured on a 4 GB
target: 2002 locations, 10.00 % coverage, first and last LBA included, no two
samples overlapping. Full derivation in [verification.md](verification.md).

> *Cryptographic Erase has different verification considerations … read the
> pseudorandom locations prior to Cryptographic Erase, and then again following
> Cryptographic Erase to compare the results.*

Implemented for every drive-level command, not only CE, because the post-erase
contents of a block erase are equally not a known value.

> *a subset of media items should be selected at random for secondary
> verification using a different verification tool … At least 20 % of sanitized
> media should be verified.*

The Verify tab provides independent re-verification of a target. **True
independence requires a second tool from a different developer** — NIST is
explicit about this, and ByteShift re-verifying its own work does not satisfy
it. The 20 % sampling rate is an organizational procedure, not something the
tool enforces.

---

## §4.8 — Documentation

> *Following sanitization, a certificate of media disposition should be completed
> for each piece of electronic media that has been sanitized.*

Implemented. Field mapping:

| §4.8 field | Certificate location |
|---|---|
| Manufacturer | `media.manufacturer` |
| Model | `media.model` |
| Serial Number | `media.serial_number` |
| Organizationally Assigned Media or Property Number | `media.property_number` |
| Media Type | `media.media_type` |
| Media Source | `media.media_source` |
| Pre-Sanitization Confidentiality Categorization | `media.pre_sanitization_classification` |
| Sanitization Description (Clear / Purge / Destroy) | `sanitization.description` |
| Method Used | `sanitization.method_used` |
| Tool Used (including version) | `tool_used` |
| Verification Method | `verification.verification_method` |
| Post-Sanitization Confidentiality Categorization | `media.post_sanitization_classification` |
| Post-Sanitization Destination | `media.post_sanitization_destination` |
| Data Backup (optional) | `media.data_backup` |
| Name of Person | `personnel.{sanitized,verified}_by.name` |
| Position/Title of Person | `personnel.{sanitized,verified}_by.title` |
| Date | `sanitization.completed_at` + printed date line |
| Location | `personnel.{sanitized,verified}_by.location` |
| Phone or Other Contact Information | `personnel.{sanitized,verified}_by.contact` |
| Signature | Printed signature line on the PDF, plus the digital signature |

Beyond the required set, the certificate also records the NIST clause the method
came from, the passes applied, verification coverage and mismatch counts,
pre-sanitization digest, pre-flight findings (HPA/DCO, ATA security state), and
the caveats that apply to the method and media.

On the live ISO, **Tool Used** names the image build and git commit, so a
certificate traces to the exact environment that produced it.

Details: [certificates.md](certificates.md).

---

## Table 5-1 — Summary of sanitization methods

| Method | Implemented |
|---|---|
| Clear — overwrite user-addressable space | Yes |
| Clear — factory reset where rewriting is unsupported | No (no device classes that require it) |
| Purge — overwrite, block erase, Cryptographic Erase via dedicated commands | Yes, Linux |
| Purge — degauss | No (physical) |
| Destroy — disintegrate, pulverize, melt, incinerate, shred | No (physical) |

---

## Appendix A — Minimum sanitization recommendations

### Table A-5 — Magnetic media

**ATA Hard Disk Drives**

| NIST option | ByteShift |
|---|---|
| Clear: overwrite, at least one pass of a fixed value | `Overwrite - single pass, zeros` |
| Clear: multiple passes or more complex values, optional | `Overwrite - three pass, pseudorandom with invert` |
| Purge 1: ATA Sanitize Device (overwrite EXT / crypto scramble) | `ATA SANITIZE`, `Cryptographic Erase` |
| Purge 2: ATA Security SECURITY ERASE UNIT, enhanced mode | `ATA SECURITY ERASE UNIT (enhanced)` |
| Purge 3: TCG Opal / Enterprise SSC crypto erase | Not implemented — no TCG/`sedutil` support |
| Purge 4: degauss | Not applicable (physical) |
| Destroy | Not applicable (physical) |

Table A-5 Notes are honoured as follows:

- *"Verification must be performed for each technique within Clear and Purge,
  except degaussing."* — enforced; no certificate reports success unverified.
- *"When using the three pass … invert option, the verification process would
  simply search for the original pattern (which would have been written again
  during the third pass)."* — this is exactly why the three-pass method writes
  `P`, `~P`, `P` and verifies against `P`.
- *"Any configuration options limiting the ability to access the entire
  addressable area … should be reset prior to applying the sanitization
  technique."* — HPA and DCO are detected and **block the run** by default; the
  operator can opt to reset the drive to native capacity first. See
  [safety.md](safety.md).
- *"use of this command is not recommended without first consulting with the
  manufacturer"* (SECURITY ERASE UNIT) — surfaced as a caveat on the method and
  printed on the certificate.

**Floppies, magnetic tape, other magnetic disks** — not separately supported;
any device exposed as a block device can be overwritten and verified.

### Table A-8 — Flash memory-based storage

**ATA and SCSI Solid State Drives, NVMe**

| NIST option | ByteShift |
|---|---|
| Clear 1: overwrite, at least one pass of a fixed value | `Overwrite - single pass, zeros` |
| Clear 2: ATA SECURITY ERASE UNIT | `ATA SECURITY ERASE UNIT` — classified **Clear** on flash |
| Purge 1a: ATA Sanitize block erase | `ATA SANITIZE - block erase` |
| Purge 1b: ATA Sanitize crypto scramble | `Cryptographic Erase` |
| Purge: NVMe block erase / crypto erase | `NVMe Sanitize - block erase`, `- cryptographic erase` |
| Purge 2: TCG Opal / Enterprise SSC | Not implemented |
| Destroy | Not applicable (physical) |

Table A-8 Notes are honoured as follows:

- *"overwrite on flash-based media may significantly reduce the effective
  lifetime of the media and it may not sanitize the data in unmapped physical
  media"* — printed on every certificate where an overwrite method is applied to
  flash or hybrid media.
- *"Whereas ATA Secure Erase was a Purge mechanism for magnetic media, it is only
  a Clear mechanism for flash memory"* — the method registry classifies it as
  Purge for magnetic media only, and the downgrade is stated as a caveat.
- *"Degaussing must not be solely relied upon … on flash memory-based storage
  devices."* — degaussing is not implemented at all.

NVMe Sanitize is preferred over Format NVM and is offered first: Sanitize
explicitly covers unmapped and over-provisioned areas, survives a controller
reset, and reports progress. ByteShift reads the controller's `SANICAP` field
and **refuses an action the drive does not advertise** rather than issuing a
command that will silently do nothing.

### Tables A-1 to A-4, A-6, A-7, A-9 — not applicable

Hard copy, networking devices, mobile devices, office equipment, peripherally
attached storage, optical media, and RAM/ROM are outside scope. ByteShift
operates on block devices and filesystem paths only.

---

## Deliberate departures from common practice

**No DoD 5220.22-M or Gutmann presets.** SP 800-88 supersedes the multi-pass
approach for modern media; Tables A-5 and A-8 are explicit that one pass of a
fixed value satisfies Clear. Offering a 35-pass option would imply the standard
requires it. Where a customer or tender names these schemes contractually, they
can be added as labelled presets — but they are not a NIST requirement and
should not be presented as one.

**No "verified" claim beyond what was measured.** Coverage percentage,
locations checked and mismatch count are printed on the certificate. A sampling
verification says so; it is never described as a full verification.

**Dry runs run the full guard.** A simulation that reports success on a target
the live run would refuse is misleading, so the safety guard and read-only
pre-flight checks execute in dry-run mode too.

---

## Known gaps

1. **No TCG Opal / Enterprise SSC support.** Table A-5 Purge option 3 and
   Table A-8 Purge option 2 are unimplemented. Drives whose only Purge path is
   TCG cannot be purged by this tool.
2. **Drive commands unvalidated on hardware.** Parsers are unit-tested against
   captured output; no command has been issued to a physical drive in this
   repository.
3. **Secondary verification is not independent.** §4.7.3 asks for a tool from a
   separate developer; ByteShift can only re-verify its own work.
4. **Equipment and personnel verification (§4.7.1, §4.7.2)** are organizational
   controls the tool does not and cannot automate.
5. **No third-party certification.** See [validation.md](validation.md).

---

## Reference

NIST Special Publication 800-88 Revision 1, *Guidelines for Media Sanitization*,
Richard Kissel, Andrew Regenscheid, Matthew Scholl, Kevin Stine, December 2014.
<https://doi.org/10.6028/NIST.SP.800-88r1>
