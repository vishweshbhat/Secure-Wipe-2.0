"""Sanitization verification per NIST SP 800-88 Rev. 1 Section 4.7.3.

Appendix A requires verification for every Clear and Purge technique except
degaussing, so a wipe is not reportable until one of these functions has
confirmed the expected value is present on the media.
"""

import math
import random
from dataclasses import dataclass, field

from src.nist import VerificationType

SECTOR = 512
READ_CHUNK = 4 * 1024 * 1024

# Section 4.7.3: "The suggested minimum number of subsections for a storage
# device leveraging LBA addressing is one thousand."
DEFAULT_SUBSECTIONS = 1000
SAMPLES_PER_SUBSECTION = 2
# Each sample covers at least 5 % of its subsection; two non-overlapping
# samples therefore cover at least 10 % of the media.
SUBSECTION_SAMPLE_FRACTION = 0.05
MAX_RECORDED_MISMATCHES = 32

# Before/after sampling can only testify about a region whose pre-wipe contents
# were distinctive. A region that was already a constant fill (all 0x00 after
# TRIM, all 0xFF on fresh flash) reads identically before and after regardless
# of outcome, so it carries no verification signal. Below this many informative
# regions, a crypto-erase cannot be confirmed by comparison and the result is
# reported INCONCLUSIVE rather than a false pass or a false fail.
MIN_INFORMATIVE_SAMPLES = 8


def is_uniform(data):
    """True when `data` carries no before/after signal: empty, or one byte
    value repeated (all 0x00, all 0xFF, or any constant fill)."""
    return not data or data == data[:1] * len(data)


@dataclass
class VerificationResult:
    verification_type: VerificationType
    passed: bool
    bytes_checked: int = 0
    target_size: int = 0
    locations_checked: int = 0
    mismatches: list = field(default_factory=list)
    mismatch_count: int = 0
    note: str = ""
    # The wipe could neither be confirmed nor shown to have failed. Never a
    # pass: the caller must not certify an inconclusive result as success.
    inconclusive: bool = False

    @property
    def coverage_ratio(self):
        if not self.target_size:
            return 0.0
        return self.bytes_checked / self.target_size

    def summary(self):
        if self.verification_type is VerificationType.NONE:
            return self.note or "Not verified"
        status = "INCONCLUSIVE" if self.inconclusive else ("PASSED" if self.passed else "FAILED")
        return (
            f"{self.verification_type.value} verification {status} - "
            f"{self.locations_checked} location(s), "
            f"{self.bytes_checked:,} bytes checked "
            f"({self.coverage_ratio * 100:.2f}% of target), "
            f"{self.mismatch_count} mismatching byte(s)"
        )

    def as_dict(self):
        return {
            "verification_method": self.verification_type.value,
            "result": (
                "Inconclusive" if self.inconclusive
                else "Passed" if self.passed else "Failed"
            ),
            "inconclusive": self.inconclusive,
            "locations_checked": self.locations_checked,
            "bytes_checked": self.bytes_checked,
            "target_size_bytes": self.target_size,
            "coverage_percent": round(self.coverage_ratio * 100, 4),
            "mismatching_bytes": self.mismatch_count,
            "first_mismatches": self.mismatches,
            "note": self.note,
        }


def expected_bytes(tile, offset, length):
    """The value the tile should present at an absolute offset on the target."""
    size = len(tile)
    start = offset % size
    repeats = math.ceil((length + start) / size)
    return (tile * repeats)[start : start + length]


def _compare(chunk, tile, offset, mismatches):
    expected = expected_bytes(tile, offset, len(chunk))
    if chunk == expected:
        return 0
    count = 0
    for i, (got, want) in enumerate(zip(chunk, expected)):
        if got != want:
            count += 1
            if len(mismatches) < MAX_RECORDED_MISMATCHES:
                mismatches.append(
                    {
                        "offset": offset + i,
                        "expected": f"0x{want:02x}",
                        "found": f"0x{got:02x}",
                    }
                )
    return count


def verify_full(stream, length, tile, progress=None):
    """Read every addressable byte and confirm it holds the expected value.

    Section 4.7.3 calls this the highest level of assurance available outside
    a laboratory.
    """
    mismatches = []
    mismatch_count = 0
    checked = 0
    stream.seek(0)
    while checked < length:
        chunk = stream.read(min(READ_CHUNK, length - checked))
        if not chunk:
            break
        mismatch_count += _compare(chunk, tile, checked, mismatches)
        checked += len(chunk)
        if progress:
            progress(checked, length)

    return VerificationResult(
        verification_type=VerificationType.FULL,
        passed=mismatch_count == 0 and checked == length,
        bytes_checked=checked,
        target_size=length,
        locations_checked=1,
        mismatches=mismatches,
        mismatch_count=mismatch_count,
        note="" if checked == length else "Short read: target smaller than expected",
    )


def sample_locations(length, subsections=DEFAULT_SUBSECTIONS, rng=None):
    """Pseudorandom (offset, size) samples laid out as Section 4.7.3 requires.

    Two non-overlapping samples are drawn per subsection by placing one in each
    half, and the first and last addressable locations are always included.
    """
    rng = rng or random.SystemRandom()
    if length <= 0:
        return []

    # Raw Windows disk handles reject reads whose offset or size is not a
    # whole number of sectors, so every sample is kept sector-aligned.
    subsections = max(1, min(subsections, length // SECTOR or 1))
    subsection_size = max(SECTOR, (length // subsections) // SECTOR * SECTOR)
    subsections = max(1, min(subsections, length // subsection_size))
    sample_size = _align_up(math.ceil(subsection_size * SUBSECTION_SAMPLE_FRACTION))

    locations = []
    for index in range(subsections):
        base = index * subsection_size
        end = base + subsection_size if index < subsections - 1 else length
        span = end - base

        if sample_size * SAMPLES_PER_SUBSECTION >= span:
            locations.append((base, span))
            continue

        half = span // 2 // SECTOR * SECTOR
        for half_index in range(SAMPLES_PER_SUBSECTION):
            half_start = base + half_index * half
            half_end = half_start + half if half_index == 0 else end
            highest = half_end - sample_size
            offset = rng.randint(half_start, highest) if highest > half_start else half_start
            locations.append((offset // SECTOR * SECTOR, sample_size))

    # Section 4.7.3(2)(a): always include the first and last addressable location.
    locations.append((0, min(SECTOR, length)))
    locations.append((max(0, length - SECTOR), min(SECTOR, length)))

    return _merge(sorted(locations))


def _align_up(value):
    return max(SECTOR, -(-value // SECTOR) * SECTOR)


def _merge(locations):
    """Collapse overlapping samples so coverage is not double counted."""
    merged = []
    for offset, size in locations:
        if merged and offset <= merged[-1][0] + merged[-1][1]:
            prev_offset, prev_size = merged[-1]
            merged[-1] = (prev_offset, max(prev_size, offset + size - prev_offset))
        else:
            merged.append((offset, size))
    return merged


def verify_sampling(stream, length, tile, subsections=DEFAULT_SUBSECTIONS, progress=None):
    """Verify pseudorandom samples across the addressable space."""
    locations = sample_locations(length, subsections)
    mismatches = []
    mismatch_count = 0
    checked = 0

    for index, (offset, size) in enumerate(locations):
        stream.seek(offset)
        chunk = stream.read(size)
        if not chunk:
            continue
        mismatch_count += _compare(chunk, tile, offset, mismatches)
        checked += len(chunk)
        if progress:
            progress(index + 1, len(locations))

    result = VerificationResult(
        verification_type=VerificationType.SAMPLING,
        passed=mismatch_count == 0 and bool(locations),
        bytes_checked=checked,
        target_size=length,
        locations_checked=len(locations),
        mismatches=mismatches,
        mismatch_count=mismatch_count,
    )
    if result.coverage_ratio < 0.10:
        result.note = (
            f"Coverage {result.coverage_ratio * 100:.2f}% is below the 10% "
            "floor described in Section 4.7.3"
        )
    return result


def read_samples(stream, length, subsections=DEFAULT_SUBSECTIONS, rng=None):
    """Capture sample contents for a before/after comparison.

    Section 4.7.3 prescribes this for Cryptographic Erase, where the post-
    sanitization contents of the media are not a known value and so cannot be
    compared against one.
    """
    locations = sample_locations(length, subsections, rng=rng)
    samples = []
    for offset, size in locations:
        stream.seek(offset)
        samples.append({"offset": offset, "data": stream.read(size)})
    return samples


def verify_block_erase(before, after, target_size=0):
    """Confirm a block erase left a uniformly erased device (no residual data).

    A block erase (ATA/NVMe Sanitize block erase, Format with user-data erase,
    ATA Secure Erase) leaves every addressable location reading a uniform erased
    value - typically all zeros, sometimes all 0xFF - with no a-priori known
    fixed value. So this does NOT compare against a pattern: it fails if any
    sampled location still holds structured (non-uniform) data. A command that
    did nothing leaves the drive's real (non-uniform) data in place and so is
    caught the same way, while an already-blank device legitimately passes -
    which a before/after change comparison would wrongly flag as a failure. The
    `before` samples are accepted for a symmetric interface with the crypto
    check and are not needed: a correct block erase is defined by its result.
    """
    residual = [a["offset"] for a in after if not is_uniform(a["data"])]
    checked = sum(len(a["data"]) for a in after)
    return VerificationResult(
        verification_type=VerificationType.SAMPLING,
        passed=not residual and bool(after),
        bytes_checked=checked,
        target_size=target_size,
        locations_checked=len(after),
        mismatches=[
            {"offset": o, "expected": "uniform erased pattern", "found": "residual data"}
            for o in residual[:MAX_RECORDED_MISMATCHES]
        ],
        mismatch_count=len(residual),
        note=(
            "Block erase leaves no known fixed value; confirmed every sampled "
            "location holds a uniform erased pattern with no residual data "
            "(Section 4.7.3)"
        ),
    )


def verify_crypto_erase(before, after, target_size=0):
    """Confirm Cryptographic Erase changed the contents at sampled locations.

    Crypto erase replaces the data with unreadable (effectively random) content,
    so verification compares before and after and expects a change. Only samples
    whose BEFORE contents were non-uniform can testify to this: a region that
    was a constant fill beforehand is indistinguishable before and after
    whatever the outcome, so it is excluded. With too few informative samples
    (e.g. an already-blank or TRIMmed drive) the erase cannot be confirmed; the
    result is INCONCLUSIVE - never a pass, and not a false fail.
    """
    informative = [(b, a) for b, a in zip(before, after) if not is_uniform(b["data"])]
    uninformative = min(len(before), len(after)) - len(informative)
    checked = sum(len(a["data"]) for a in after)

    if len(informative) < MIN_INFORMATIVE_SAMPLES:
        return VerificationResult(
            verification_type=VerificationType.SAMPLING,
            passed=False,
            inconclusive=True,
            bytes_checked=checked,
            target_size=target_size,
            locations_checked=len(after),
            mismatch_count=0,
            note=(
                f"INCONCLUSIVE: only {len(informative)} of {len(after)} sampled "
                f"region(s) held distinctive data before the erase "
                f"({uninformative} were already a constant fill, e.g. all-zero "
                "after TRIM) - too few to confirm a Cryptographic Erase changed "
                "the media. Re-verify with an independent tool (Section 4.7.3)."
            ),
        )

    unchanged = [b["offset"] for b, a in informative if b["data"] == a["data"]]
    return VerificationResult(
        verification_type=VerificationType.SAMPLING,
        passed=not unchanged,
        bytes_checked=checked,
        target_size=target_size,
        locations_checked=len(after),
        mismatches=[
            {"offset": o, "expected": "changed", "found": "unchanged"}
            for o in unchanged[:MAX_RECORDED_MISMATCHES]
        ],
        mismatch_count=len(unchanged),
        note=(
            f"Compared {len(informative)} informative of {len(after)} sampled "
            f"region(s) before and after Cryptographic Erase ({uninformative} "
            "uniform region(s) excluded as uninformative) (Section 4.7.3)"
        ),
    )


def not_verified(reason):
    return VerificationResult(
        verification_type=VerificationType.NONE, passed=False, note=reason
    )
