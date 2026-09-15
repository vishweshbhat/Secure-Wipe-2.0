# Verification

Implemented in [`src/verify.py`](../src/verify.py). All clause references are to
NIST SP 800-88 Rev. 1.

---

## Why it is mandatory

Appendix A attaches the same note to every media type:

> Verification must be performed for each technique within Clear and Purge,
> except degaussing.

A wipe that was not verified is not a sanitization record — it is an assertion
that a command was issued. ByteShift therefore:

- **never reports success without a verification result**, and
- **never unlinks a file before the read-back confirms it**, so a failed
  verification leaves the evidence of failure in place rather than destroying
  the only copy of the problem.

---

## The verifiable-pattern requirement

Verification compares the media against an **expected value**. That only works
if the last thing written is known, which constrains method design:

| Method | Final pass | Verified against |
|---|---|---|
| Single pass, zeros | `0x00` | all zeros |
| Three pass, invert | `P` (repeat of pass 1) | `P` |
| Drive commands | unknown | before/after sample comparison |

The three-pass method writes `P`, `~P`, `P` rather than three random passes
precisely so the media ends on a known value. Table A-5 Notes describes exactly
this:

> When using the three pass ATA sanitize overwrite procedure with the invert
> option, the verification process would simply search for the original pattern
> (which would have been written again during the third pass).

Patterns are written as a repeating 512-byte tile aligned from offset 0, so the
expected byte at any absolute offset `O` is `tile[O mod 512]`. That is what lets
sampling check an arbitrary location without re-reading everything before it.

---

## Full verification

> the highest level of assurance of effective sanitization (outside of a
> laboratory) is typically achieved by a full reading of all accessible areas
> — §4.7.3

Reads every addressable byte in 4 MiB chunks and compares against the expected
tile. Any mismatch fails the run. The first 32 mismatching offsets are recorded
on the certificate with expected and found values, which is usually enough to
diagnose whether the failure is a bad sector, a short write, or a drive that
silently ignored the operation.

**Use this whenever time permits.** It is the default, and for file-level work
it is effectively free.

---

## Sampling verification

For a multi-terabyte device a full read may be impractical. §4.7.3 defines a
sampling scheme, implemented here exactly as specified.

### The algorithm

1. Divide the media into **1000 subsections** — "the suggested minimum number of
   subsections for a storage device leveraging LBA addressing is one thousand."
2. Draw **two non-overlapping pseudorandom samples** from each subsection. Non-
   overlap is guaranteed structurally: the subsection is halved and one sample is
   placed at a random offset within each half.
3. Each sample covers **at least 5 %** of its subsection, so two samples give
   **at least 10 %** of the media once every subsection is covered.
4. Always include the **first and last addressable location** (§4.7.3 2(a)).
5. Merge any samples that happen to abut, so coverage is not double-counted.

Offsets come from `random.SystemRandom` — a cryptographic source — so the
locations differ on every run. That matters: §4.7.3's stated purpose for
pseudorandom selection is to stop a tool that sanitizes only part of the media
from passing verification repeatedly.

### Measured behaviour

On a 4 GiB target:

```
subsections      1000
sample size      max(512 B, 5% of subsection) = 214,748 B
locations        2002   (1000 x 2, plus first and last LBA)
bytes checked    429,499,904
coverage         10.00%
overlapping      none
first LBA        included
last LBA         included
```

### When a subsection is too small

If two samples will not fit without overlapping — on very small targets, where
a subsection is under ~1 KiB — that subsection is read in full instead. Coverage
then exceeds 10 % rather than falling short.

If the final coverage is still below 10 % for any reason, the result carries an
explicit note saying so, and the percentage is printed on the certificate. The
tool does not silently under-verify.

---

## Drive-command verification

After a block erase, an ATA secure erase or a Cryptographic Erase, the contents
of the media are **not a known value** — the drive decides what a read returns,
and it varies by vendor between `0x00`, `0xFF` and residual ciphertext. There is
nothing to compare against.

§4.7.3 prescribes the alternative:

> read the pseudorandom locations prior to Cryptographic Erase, and then again
> following Cryptographic Erase to compare the results. This is likely the most
> effective verification technique.

ByteShift applies this to **every** drive-level command, not only CE:

1. Sample pseudorandom locations using the same §4.7.3 layout, before issuing
   the command.
2. Issue the command and wait for completion.
3. Re-read the identical offsets.
4. Fail if any sampled location is unchanged.

Locations that were already empty before the erase are ignored, since an
unchanged run of zeros proves nothing either way.

### Its limits

This proves the media *changed*. It does not prove the change was a complete
sanitization. A drive that zeroes the first megabyte and reports success would
pass a sparse sample. This is why:

- the sample layout spans the full addressable range rather than clustering, and
- commissioning a drive model (see [validation.md](validation.md)) should
  include a recovery attempt with an independent tool, not just this check.

---

## Secondary verification

> a subset of media items should be selected at random for secondary
> verification using a different verification tool. The secondary verification
> tool should be from a separate developer … At least 20 % of sanitized media
> (by number of media items sanitized) should be verified. — §4.7.3

The **Verify** tab offers independent re-verification: point it at a file or
device and it reads back and confirms the target holds only zeros, using either
the full or sampling method.

Two honest caveats:

- **This is not a different developer's tool.** ByteShift re-verifying its own
  output does not satisfy §4.7.3's independence requirement. Use a second tool
  from another vendor for the 20 % sample.
- **It checks for zeros.** Media sanitized with the three-pass method ends on a
  pseudorandom pattern, not zeros, so this check does not apply to it. For
  re-verifiable media, prefer the single-pass zero method.

---

## What verification cannot prove

**On flash, read-back sees through the Flash Translation Layer.** Verification
confirms that the LBA-visible view holds the expected value. It cannot see
unmapped pages, over-provisioned blocks, or retired bad blocks — which is
exactly where an overwrite leaves data behind. This is a property of the
hardware, not a defect in the implementation, and **no software tool clears this
bar**, commercial ones included. Physical certainty requires chip-off analysis.

This is why Table A-8 classifies overwrite as Clear and block erase as Purge,
and why the flash caveat is printed on every certificate where an overwrite is
applied to flash media.

**On any media, verification confirms the addressable area.** If an HPA or DCO
is in place, part of the drive is not addressable and is therefore neither
sanitized nor verified. ByteShift blocks on that condition rather than
certifying a partial result — see [safety.md](safety.md).

---

## Reading the result

Every verification produces:

| Field | Meaning |
|---|---|
| Verification method | `Full` or `Representative Sampling` |
| Result | `Passed` or `Failed` |
| Locations checked | 1 for full; sample count for sampling |
| Bytes checked | Total bytes read and compared |
| Coverage | Bytes checked as a percentage of target size |
| Mismatching bytes | Count of bytes not holding the expected value |
| First mismatches | Up to 32 offsets with expected vs found |
| Note | Any qualification, e.g. coverage below the 10 % floor |

All of it goes onto the certificate. A verification that passed with 10.00 %
coverage says so; it is never presented as a full verification.
