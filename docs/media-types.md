# Media types and method selection

Which Appendix A table applies, and why the right method differs by media. The
media type you select in the interface determines the caveats printed on the
certificate, so set it deliberately.

---

## Quick guidance

| Media | Clear | Purge | Notes |
|---|---|---|---|
| Magnetic HDD (SATA/SAS) | Overwrite, 1 pass | ATA Secure Erase (enhanced) | Overwrite is genuinely sufficient |
| SATA SSD | Overwrite (incomplete) | ATA Sanitize block erase | Overwrite cannot reach unmapped blocks |
| NVMe SSD | Overwrite (incomplete) | **NVMe Sanitize block erase** | Preferred over Format NVM |
| Self-encrypting drive | — | Cryptographic Erase | Only if §2.6.1 conditions are met |
| Hybrid (SSHD) | Overwrite (incomplete) | Media-specific per component | Treat the flash component as flash |
| Unknown | Overwrite, 1 pass | — | Determine the type before casework |

---

## Magnetic media (Table A-5)

Conventional hard drives store data as magnetic domains that are genuinely
rewritten in place. An overwrite through the normal write path replaces the data
where it sits.

**One pass of zeros is sufficient for Clear.** Table A-5:

> The Clear pattern should be at least a single write pass with a fixed data
> value, such as all zeros. Multiple write passes or more complex values may
> optionally be used.

The multi-pass folklore — DoD 5220.22-M's three passes, Gutmann's 35 — targets
MFM and RLL encoding on drives from the late 1980s and early 1990s. On modern
perpendicular-recording drives with densities that make residual-magnetism
recovery impractical, additional passes buy nothing. They cost time proportional
to capacity.

**For Purge**, use ATA SECURITY ERASE UNIT in enhanced mode, which also covers
reallocated sectors that an overwrite cannot address. NIST cautions:

> Given the variability in implementation of the ATA Security feature set
> SECURITY ERASE UNIT command, use of this command is not recommended without
> first consulting with the manufacturer.

That caveat is printed on the certificate. Confirm behaviour per drive model
during commissioning.

### Emerging magnetic media

Table A-5 warns that HAMR and hybrid drives may not be identifiable from the
label and may not behave as legacy magnetic media. If a drive's technology is
uncertain, refer to the manufacturer before treating it as conventional
magnetic.

---

## Flash memory (Table A-8)

### Why overwriting an SSD does not work

NAND flash is **written in pages** (typically 4–16 KB) but **erased in blocks**
(128+ pages, 1–4 MB). A page cannot be modified in place — to change it, the
controller must write elsewhere.

So when you overwrite LBA 12345:

1. The controller writes your new data to a **fresh physical page**.
2. It updates the Flash Translation Layer so LBA 12345 now points there.
3. The **old page still holds the original data**, marked invalid.
4. That page is only cleared when garbage collection erases its whole block —
   on the controller's schedule, not yours.

Three mechanisms make this worse:

**Over-provisioning.** SSDs ship with more physical NAND than advertised
capacity — from ~7 % (the GB vs GiB difference) to 28 % or more on enterprise
drives. That spare area is never LBA-addressable, so no overwrite can reach it.

**Wear levelling.** To spread erase cycles, the controller relocates data. Old
copies are left in blocks no longer mapped to any LBA.

**Retired blocks.** Blocks that fail are unmapped but may still be readable by
vendor-mode commands or chip-off analysis.

Table A-8 states it plainly:

> It is important to note that overwrite on flash-based media may significantly
> reduce the effective lifetime of the media and it may not sanitize the data in
> unmapped physical media (i.e., the old data may still remain on the media).

### What works instead

**Block Erase** (ATA SANITIZE BLOCK ERASE, NVMe Sanitize) issues the NAND-level
erase to *every* block — mapped, unmapped, over-provisioned, retired. It operates
below the FTL, which is precisely why it reaches what overwrite cannot. This is
a **Purge**.

**Cryptographic Erase** destroys or regenerates the Media Encryption Key,
rendering all remaining ciphertext undecryptable. It completes in under a second
regardless of capacity. This is a **Purge**, subject to the §2.6.1 conditions
below.

**ATA SECURITY ERASE UNIT is only a Clear on flash.** Table A-8 Notes:

> Whereas ATA Secure Erase was a Purge mechanism for magnetic media, it is only
> a Clear mechanism for flash memory due to variability in implementation and
> the possibility that sensitive data may remain in areas such as spare cells
> that have been rotated out of use.

ByteShift's method registry reflects this: ATA Secure Erase is offered as a
Purge for magnetic media only.

### NVMe: Sanitize, not Format

NVMe offers both `Format NVM` (with a secure-erase setting) and, since NVMe 1.3,
a dedicated `Sanitize` command. **Prefer Sanitize.** It:

- explicitly covers unmapped and over-provisioned areas,
- is not interrupted by a controller reset,
- reports progress through the sanitize log page.

ByteShift reads the controller's `SANICAP` capability field first and **refuses
an action the drive does not advertise**, rather than issuing a command that
will silently do nothing. Format NVM remains available as a fallback for
controllers that do not implement Sanitize.

### Degaussing does not work on flash

Table A-8:

> Degaussing must not be solely relied upon as a sanitization technique on flash
> memory-based storage devices.

Flash stores charge, not magnetic orientation. Degaussing is not implemented in
ByteShift at all.

---

## Self-encrypting drives and Cryptographic Erase

Most modern SSDs encrypt internally by default, with a Media Encryption Key
generated at manufacture — even if you never set a password. On many such
drives, ATA Secure Erase is *internally implemented* as a crypto erase. Fast,
but you are trusting the vendor's implementation.

### When not to use CE (§2.6.1)

> - Do not use CE to purge media if the encryption was enabled **after**
>   sensitive data was stored on the device without having been sanitized first.
> - Do not use CE if it is **unknown** whether sensitive data was stored on the
>   device without being sanitized prior to encryption.

This is a property of the media's history. No tool can determine it — the
determination is yours, and ByteShift prints the condition on the certificate as
a caveat.

### Additional considerations (§2.6.3)

If the encryption key was ever backed up or escrowed, CE does not sanitize the
data — the key could be used to recover it later. NIST recommends combining CE
with another method unless you have high confidence in key handling.

### Verifying CE

The post-erase contents are not a known value, so verification uses the
before/after sampling comparison described in
[verification.md](verification.md#drive-command-verification).

Appendix D lists attributes a device must satisfy before CE can be relied upon
as a Purge. ByteShift does not attest to these; confirming them with the
manufacturer is part of commissioning a drive model.

---

## Hybrid drives

An SSHD contains both magnetic platters and a flash cache. Sanitizing one does
not sanitize the other. Table A-8:

> Degaussing may be used when non-volatile flash memory media is present if the
> flash memory components are sanitized using media-dependent techniques.

Selecting **Hybrid** in the interface applies the flash caveats, which is the
conservative choice. A drive-level Sanitize that the controller applies to both
components is preferable to an overwrite.

---

## How ByteShift detects media type

| Platform | Source | Mapping |
|---|---|---|
| Windows | `Get-PhysicalDisk` `MediaType` | `SSD`/`SCM` → Flash, `HDD` → Magnetic |
| Windows | `Get-Disk` `BusType` | `NVMe` → Flash |
| Linux | `lsblk ROTA` | `1` → Magnetic, `0` → Flash |
| Linux | `lsblk TRAN` | `nvme` → Flash |

Detection is a hint, not an attestation. It fills the field when you select a
device; **verify it against the drive label or the manufacturer** before relying
on it for casework, particularly for hybrid drives and emerging magnetic
technologies that are not reliably distinguishable from the label.

For file and folder targets the media type is left as *Unknown* deliberately,
because the file may live on media other than the system disk. Set it yourself
so the correct caveats are recorded.
