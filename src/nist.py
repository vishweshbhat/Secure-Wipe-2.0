"""Vocabulary, method registry and rules from NIST SP 800-88 Rev. 1.

All section and table references point at NIST SP 800-88 Rev. 1,
"Guidelines for Media Sanitization" (December 2014).
"""

import os
from dataclasses import dataclass, field
from enum import Enum

TOOL_NAME = "ByteShift"
TOOL_VERSION = "2.1"
STANDARD = "NIST SP 800-88 Rev. 1"

BUILD_INFO_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "BUILD_INFO")


def read_build_info():
    """Build metadata baked into the live ISO, empty on a source checkout."""
    info = {}
    try:
        with open(BUILD_INFO_PATH, "r", encoding="utf-8") as handle:
            for line in handle:
                key, separator, value = line.partition("=")
                if separator:
                    info[key.strip()] = value.strip()
    except OSError:
        pass
    return info


def _tool_identifier():
    """Section 4.8 requires the tool and its version on every certificate.

    On the live ISO that includes the image build, so a certificate can be
    traced back to the exact environment that produced it.
    """
    identifier = f"{TOOL_NAME} {TOOL_VERSION}"
    info = read_build_info()
    parts = []
    if info.get("iso_version"):
        parts.append(f"live ISO {info['iso_version']}")
    if info.get("git_commit"):
        parts.append(f"commit {info['git_commit']}")
    return f"{identifier} ({', '.join(parts)})" if parts else identifier


BUILD_INFO = read_build_info()
TOOL_IDENTIFIER = _tool_identifier()

# Tile repeated across the target. Verification recomputes the expected byte at
# an arbitrary offset O as tile[O % len(tile)], so the tile must be written
# aligned from offset 0 of the target.
TILE_SIZE = 512


# These are deliberately plain Enums rather than str-Enums: Qt flattens a
# str-Enum to a bare str when it is round-tripped through widget item data,
# which silently breaks identity comparisons and `.value` lookups.
class Category(Enum):
    """Sanitization categories defined in NIST SP 800-88 Rev. 1 Section 2.5."""

    CLEAR = "Clear"
    PURGE = "Purge"
    DESTROY = "Destroy"


class MediaType(Enum):
    """Media classes distinguished by Appendix A."""

    MAGNETIC = "Magnetic"
    FLASH = "Flash Memory"
    HYBRID = "Hybrid"
    UNKNOWN = "Unknown"


class VerificationType(Enum):
    """Verification strategies described in Section 4.7.3."""

    FULL = "Full"
    SAMPLING = "Representative Sampling"
    NONE = "None"


@dataclass(frozen=True)
class Method:
    """A sanitization method together with the clause that authorises it."""

    key: str
    label: str
    category: Category
    media: tuple
    reference: str
    description: str
    passes: int = 0
    requires_root: bool = False
    platforms: tuple = ("Windows", "Linux", "Darwin")
    caveats: tuple = ()

    def applies_to(self, media_type):
        return media_type in self.media or MediaType.UNKNOWN in self.media


_ALL_MEDIA = (MediaType.MAGNETIC, MediaType.FLASH, MediaType.HYBRID, MediaType.UNKNOWN)

FLASH_OVERWRITE_CAVEAT = (
    "Overwrite on flash-based media may not sanitize data held in unmapped "
    "physical media (wear-levelled spare cells), and significantly reduces the "
    "effective lifetime of the media. (Table A-8)"
)

FILE_SCOPE_CAVEAT = (
    "This operation sanitized the blocks currently allocated to the named "
    "file(s) only. NIST defines Clear over all user-addressable locations "
    "(Table 5-1); earlier copies left by filesystem journalling, snapshots, "
    "defragmentation or copy-on-write are outside the scope of a file-level "
    "overwrite and are not covered by this certificate."
)

HPA_DCO_CAVEAT = (
    "Configuration options that restrict access to part of the media (Host "
    "Protected Area, Device Configuration Overlay, Accessible Max Address) "
    "should be reset before sanitization; if present they limit the ability to "
    "verify the result reliably. (Table A-5 Notes)"
)

OVERWRITE_SINGLE = Method(
    key="overwrite_single_zero",
    label="Overwrite - single pass, zeros",
    category=Category.CLEAR,
    media=_ALL_MEDIA,
    reference="Table A-5 / Table A-8, Clear",
    description=(
        "One write pass of a fixed data value (all zeros) across the "
        "user-addressable area, followed by verification."
    ),
    passes=1,
)

OVERWRITE_THREE_PASS = Method(
    key="overwrite_three_pass_invert",
    label="Overwrite - three pass, pseudorandom with invert",
    category=Category.CLEAR,
    media=_ALL_MEDIA,
    reference="Table A-5, Purge option 1a (optional three-pass form)",
    description=(
        "Three write passes of a pseudorandom pattern P: P, then the inverted "
        "pattern, then P again. Verification searches for P, which the third "
        "pass restored."
    ),
    passes=3,
)

ATA_SECURE_ERASE = Method(
    key="ata_secure_erase",
    label="ATA SECURITY ERASE UNIT (enhanced)",
    category=Category.PURGE,
    media=(MediaType.MAGNETIC,),
    reference="Table A-5, Purge option 2",
    description=(
        "Issues the ATA Security feature set SECURITY ERASE UNIT command in "
        "enhanced mode via hdparm."
    ),
    requires_root=True,
    platforms=("Linux",),
    caveats=(
        "Given the variability in implementation of the ATA Security feature "
        "set, NIST does not recommend this command without first confirming "
        "with the manufacturer that the model-specific implementation meets "
        "the needs of the organization. (Table A-5 Notes)",
        "On flash memory this command is only a Clear, not a Purge, because "
        "data may remain in spare cells rotated out of use. (Table A-8 Notes)",
    ),
)

ATA_SANITIZE_BLOCK_ERASE = Method(
    key="ata_sanitize_block_erase",
    label="ATA SANITIZE - block erase",
    category=Category.PURGE,
    media=(MediaType.FLASH,),
    reference="Table A-8, Purge option 1a",
    description="Issues the ATA Sanitize Device block erase command via hdparm.",
    requires_root=True,
    platforms=("Linux",),
)

NVME_SANITIZE_BLOCK_ERASE = Method(
    key="nvme_sanitize_block_erase",
    label="NVMe Sanitize - block erase",
    category=Category.PURGE,
    media=(MediaType.FLASH,),
    reference="Table A-8, Purge option 1a; Appendix C.6",
    description=(
        "Issues an NVMe Sanitize block erase, which erases every NAND block "
        "including unmapped and over-provisioned areas that an overwrite "
        "cannot address. Progress is polled from the sanitize log page."
    ),
    requires_root=True,
    platforms=("Linux",),
)

NVME_SANITIZE_CRYPTO_ERASE = Method(
    key="nvme_sanitize_crypto_erase",
    label="NVMe Sanitize - cryptographic erase",
    category=Category.PURGE,
    media=(MediaType.FLASH,),
    reference="Section 2.6; Table A-8, Purge option 1b; Appendix D",
    description=(
        "Issues an NVMe Sanitize cryptographic erase, destroying the media "
        "encryption key so the remaining ciphertext cannot be read."
    ),
    requires_root=True,
    platforms=("Linux",),
    caveats=(
        "Do not use Cryptographic Erase if encryption was enabled after "
        "sensitive data was already stored unencrypted, or if that is unknown. "
        "(Section 2.6.1)",
        "Cryptographic Erase cannot be verified by comparing media contents to "
        "a known value; verification samples the same locations before and "
        "after. (Section 4.7.3)",
    ),
)

NVME_FORMAT = Method(
    key="nvme_format",
    label="NVMe Format NVM - user data erase",
    category=Category.PURGE,
    media=(MediaType.FLASH,),
    reference="Table A-8, Purge; Appendix C.6",
    description=(
        "Issues an NVMe Format NVM command with user data erase. Prefer NVMe "
        "Sanitize where the controller supports it: Format does not guarantee "
        "coverage of unmapped areas and reports no progress."
    ),
    requires_root=True,
    platforms=("Linux",),
    caveats=(
        "NVMe Sanitize is the stronger option and should be used when SANICAP "
        "advertises it; Format NVM is a fallback for controllers that do not.",
    ),
)

CRYPTO_ERASE = Method(
    key="crypto_erase",
    label="Cryptographic Erase (sanitize crypto scramble)",
    category=Category.PURGE,
    media=(MediaType.FLASH, MediaType.MAGNETIC, MediaType.HYBRID),
    reference="Section 2.6, Table A-5/A-8 Purge, Appendix D",
    description=(
        "Sanitizes the media encryption key on a self-encrypting drive, "
        "leaving only ciphertext."
    ),
    requires_root=True,
    platforms=("Linux",),
    caveats=(
        "Do not use Cryptographic Erase if encryption was enabled after "
        "sensitive data was already stored unencrypted, or if that is unknown. "
        "(Section 2.6.1)",
        "Cryptographic Erase cannot be verified by comparing media contents to "
        "a known value; verification requires sampling the same locations "
        "before and after. (Section 4.7.3)",
    ),
)

METHODS = {
    m.key: m
    for m in (
        OVERWRITE_SINGLE,
        OVERWRITE_THREE_PASS,
        ATA_SECURE_ERASE,
        ATA_SANITIZE_BLOCK_ERASE,
        NVME_SANITIZE_BLOCK_ERASE,
        NVME_SANITIZE_CRYPTO_ERASE,
        NVME_FORMAT,
        CRYPTO_ERASE,
    )
}

# Methods issued as vendor drive commands rather than read/write overwrite.
DRIVE_COMMAND_METHODS = (
    ATA_SECURE_ERASE,
    ATA_SANITIZE_BLOCK_ERASE,
    NVME_SANITIZE_BLOCK_ERASE,
    NVME_SANITIZE_CRYPTO_ERASE,
    NVME_FORMAT,
    CRYPTO_ERASE,
)

# Methods implemented as portable read/write overwrite, usable on any platform.
OVERWRITE_METHODS = (OVERWRITE_SINGLE, OVERWRITE_THREE_PASS)

DEFAULT_METHOD = OVERWRITE_SINGLE.key


@dataclass
class OverwritePlan:
    """The concrete pass sequence and the tile verification should expect."""

    method: Method
    passes: list = field(default_factory=list)
    verify_tile: bytes = b"\x00"


def build_overwrite_plan(method_key):
    """Expand an overwrite method into its ordered pass list.

    The final pass always writes a tile that is known to the caller, so the
    result can be verified against an expected value as Section 4.7.3 requires.
    """
    method = METHODS.get(method_key)
    if method is None:
        raise ValueError(f"Unknown sanitization method: {method_key}")

    if method is OVERWRITE_SINGLE:
        tile = b"\x00" * TILE_SIZE
        return OverwritePlan(method, [("Pass 1 of 1: zeros", tile)], tile)

    if method is OVERWRITE_THREE_PASS:
        pattern = os.urandom(TILE_SIZE)
        inverted = bytes(b ^ 0xFF for b in pattern)
        return OverwritePlan(
            method,
            [
                ("Pass 1 of 3: pseudorandom", pattern),
                ("Pass 2 of 3: inverted pattern", inverted),
                ("Pass 3 of 3: pseudorandom (repeat)", pattern),
            ],
            pattern,
        )

    raise ValueError(f"{method.label} is not a read/write overwrite method")


def methods_for(media_type, platform_name):
    """Methods that are meaningful for this media type on this platform."""
    return [
        m
        for m in METHODS.values()
        if m.applies_to(media_type) and platform_name in m.platforms
    ]


def caveats_for(method_key, media_type):
    """Caveats NIST attaches to applying this method to this media type."""
    method = METHODS[method_key]
    notes = list(method.caveats)
    if media_type in (MediaType.FLASH, MediaType.HYBRID) and method in OVERWRITE_METHODS:
        notes.append(FLASH_OVERWRITE_CAVEAT)
    return notes
