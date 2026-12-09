"""Sanitization orchestration.

Each entry point runs the same sequence NIST SP 800-88 Rev. 1 expects: select a
method appropriate to the media (Appendix A), apply it, verify the result
(Section 4.7.3), and return everything the certificate needs (Section 4.8).
Nothing is unlinked or released before verification has run.
"""

import datetime
import os
import platform
import time
from dataclasses import dataclass, field

from src import drive_commands, nist, verify as verify_mod, wipe_utils
from src.device import Device, SafetyError, assert_safe_target, device_size, find_device
from src.drive_commands import DriveCommandError
from src.nist import Category, MediaType, VerificationType


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


@dataclass
class SanitizationOutcome:
    target: str
    target_type: str
    method_key: str
    media_type: MediaType = MediaType.UNKNOWN
    category: Category = Category.CLEAR
    passes_applied: list = field(default_factory=list)
    bytes_written: int = 0
    target_size: int = 0
    pre_wipe_hash: str = ""
    verification: object = None
    caveats: list = field(default_factory=list)
    started_at: object = None
    completed_at: object = None
    dry_run: bool = False
    success: bool = False
    error: str = ""
    device: object = None
    preflight: object = None

    @property
    def method(self):
        # AUTO_PURGE is resolved to a concrete method during a run, but a run
        # that fails or is blocked before resolution keeps the auto key; it is
        # not in METHODS, so return the pseudo-method rather than raising, so a
        # certificate can still be built for the failed outcome.
        if self.method_key == nist.AUTO_PURGE.key:
            return nist.AUTO_PURGE
        return nist.METHODS[self.method_key]

    @property
    def verified(self):
        return bool(self.verification and self.verification.passed)

    def as_dict(self):
        return {
            "target": self.target,
            "target_type": self.target_type,
            "media_type": self.media_type.value,
            "sanitization_description": self.category.value,
            "method_used": self.method.label,
            "method_reference": self.method.reference,
            "passes_applied": self.passes_applied,
            "bytes_written": self.bytes_written,
            "target_size_bytes": self.target_size,
            "pre_wipe_sha256": self.pre_wipe_hash,
            "verification": self.verification.as_dict() if self.verification else None,
            "preflight": self.preflight.as_dict() if self.preflight else None,
            "caveats": self.caveats,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "dry_run": self.dry_run,
            "result": "Success" if self.success else "Failed",
            "error": self.error,
        }


def _finish(outcome, success, error=""):
    outcome.completed_at = _now()
    outcome.success = success
    outcome.error = error
    return outcome


def _dry_run_outcome(outcome, plan, detail):
    outcome.passes_applied.extend(f"(dry run) {label}" for label, _ in plan.passes)
    outcome.verification = verify_mod.not_verified(
        "Dry run - no data was modified and nothing was verified"
    )
    outcome.caveats.insert(0, f"DRY RUN: {detail} No data was modified.")
    return _finish(outcome, True)


def sanitize_file(
    path,
    method_key=nist.DEFAULT_METHOD,
    dry_run=True,
    media_type=MediaType.UNKNOWN,
    progress=None,
    delete_after=True,
):
    """Overwrite, verify, then unlink a single file."""
    outcome = SanitizationOutcome(
        target=os.path.abspath(path),
        target_type="File",
        method_key=method_key,
        media_type=media_type,
        started_at=_now(),
        dry_run=dry_run,
    )
    outcome.caveats = nist.caveats_for(method_key, media_type) + [nist.FILE_SCOPE_CAVEAT]

    if not os.path.isfile(path):
        return _finish(outcome, False, f"File not found: {path}")

    try:
        plan = nist.build_overwrite_plan(method_key)
    except ValueError as exc:
        return _finish(outcome, False, str(exc))

    outcome.category = plan.method.category
    outcome.target_size = os.path.getsize(path)

    try:
        if progress:
            progress(0.0, "Computing pre-sanitization hash")
        outcome.pre_wipe_hash = wipe_utils.hash_file(path)
    except OSError as exc:
        return _finish(outcome, False, f"Could not read file: {exc}")

    if dry_run:
        return _dry_run_outcome(
            outcome,
            plan,
            f"Would apply {len(plan.passes)} pass(es) to {outcome.target_size:,} bytes.",
        )

    if outcome.target_size == 0:
        if delete_after:
            os.remove(path)
        outcome.verification = verify_mod.not_verified("Empty file: nothing to verify")
        return _finish(outcome, True)

    try:
        def write_progress(fraction, label):
            if progress:
                progress(fraction * 0.8, label)

        applied, written, length = wipe_utils.overwrite_file(path, plan, write_progress)
        outcome.passes_applied = applied
        outcome.bytes_written = written
    except OSError as exc:
        return _finish(outcome, False, f"Overwrite failed: {exc}")

    try:
        if progress:
            progress(0.85, "Verifying overwritten data")
        with open(path, "rb") as handle:
            outcome.verification = verify_mod.verify_full(handle, length, plan.verify_tile)
    except OSError as exc:
        return _finish(outcome, False, f"Verification could not read the target: {exc}")

    if not outcome.verification.passed:
        return _finish(
            outcome, False, "Verification failed: target does not hold the expected pattern"
        )

    if delete_after:
        try:
            if progress:
                progress(0.97, "Removing file entry")
            os.remove(path)
        except OSError as exc:
            return _finish(outcome, False, f"Verified but could not remove entry: {exc}")

    if progress:
        progress(1.0, "Complete")
    return _finish(outcome, True)


def sanitize_folder(
    path,
    method_key=nist.DEFAULT_METHOD,
    dry_run=True,
    media_type=MediaType.UNKNOWN,
    progress=None,
):
    """Sanitize every file beneath a folder, then remove the empty tree."""
    files = []
    for root, _dirs, names in os.walk(path):
        files.extend(os.path.join(root, name) for name in names)

    outcomes = []
    for index, file_path in enumerate(files):
        def file_progress(fraction, label, index=index):
            if progress:
                progress(
                    (index + fraction) / len(files),
                    f"[{index + 1}/{len(files)}] {label}",
                )

        outcomes.append(
            sanitize_file(
                file_path,
                method_key=method_key,
                dry_run=dry_run,
                media_type=media_type,
                progress=file_progress,
            )
        )

    if not dry_run and all(o.success for o in outcomes):
        for root, dirs, _names in os.walk(path, topdown=False):
            for name in dirs:
                try:
                    os.rmdir(os.path.join(root, name))
                except OSError:
                    pass

    return outcomes


@dataclass
class PreflightResult:
    """Drive state that must be settled before a device sanitization starts."""

    device_path: str
    security: object = None
    hidden_areas: object = None
    nvme_capabilities: object = None
    actions: list = field(default_factory=list)
    blockers: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.blockers

    def summary(self):
        if self.blockers:
            return "Blocked: " + "; ".join(self.blockers)
        if self.warnings:
            return "Proceeding with warnings: " + "; ".join(self.warnings)
        return "No blocking conditions detected."

    def as_dict(self):
        return {
            "device": self.device_path,
            "ata_security": self.security.as_dict() if self.security else None,
            "hidden_areas": self.hidden_areas.as_dict() if self.hidden_areas else None,
            "nvme_sanitize_capabilities": self.nvme_capabilities,
            "actions_taken": self.actions,
            "blockers": self.blockers,
            "warnings": self.warnings,
            "summary": self.summary(),
        }


def run_preflight(
    device, reset_hidden_areas=False, unfreeze=False, dry_run=False, progress=None
):
    """Check freeze lock and hidden areas, optionally clearing them.

    An HPA or DCO hides part of the media from both the sanitize operation and
    the verification that follows, so by default their presence blocks the run
    rather than producing a certificate that attests to a partial wipe.

    A dry run performs the read-only checks and describes what it would do, but
    never changes drive configuration or suspends the machine.
    """
    result = PreflightResult(device_path=device.path)
    is_nvme = "nvme" in (device.bus or "").lower() or "nvme" in device.path.lower()

    if platform.system() != "Linux":
        result.warnings.append(
            "HPA/DCO and ATA security state cannot be checked on "
            f"{platform.system()} - hdparm is Linux-only. Hidden areas, if "
            "present, are neither reset nor reported. Use the Linux boot media "
            "for evidentiary work."
        )
        return result

    if is_nvme:
        try:
            if progress:
                progress(0.02, "Reading NVMe sanitize capabilities")
            result.nvme_capabilities = drive_commands.nvme_sanitize_capabilities(device.path)
        except DriveCommandError as exc:
            result.warnings.append(str(exc))
        # HPA and DCO are ATA constructs; NVMe namespaces have no equivalent.
        return result

    try:
        if progress:
            progress(0.02, "Reading ATA security state")
        result.security = drive_commands.read_security_state(device.path)
    except DriveCommandError as exc:
        result.warnings.append(f"ATA security state unavailable: {exc}")

    if result.security and result.security.frozen:
        if dry_run and unfreeze:
            result.actions.append(
                "Would attempt to unfreeze the drive by suspending to RAM."
            )
        elif unfreeze:
            if progress:
                progress(0.05, "Attempting to unfreeze via suspend to RAM")
            cleared, message = drive_commands.attempt_unfreeze(device.path)
            result.actions.append(f"Unfreeze attempt: {message}")
            if cleared:
                result.security = drive_commands.read_security_state(device.path)
            else:
                result.blockers.append(
                    "Drive is frozen and could not be unfrozen automatically. "
                    + drive_commands.UNFREEZE_INSTRUCTIONS
                )
        else:
            result.blockers.append(
                "Drive is frozen; ATA security commands will be rejected. "
                + drive_commands.UNFREEZE_INSTRUCTIONS
            )

    if result.security and result.security.locked:
        result.blockers.append(result.security.explain())

    try:
        if progress:
            progress(0.08, "Checking for hidden areas (HPA/DCO)")
        result.hidden_areas = drive_commands.detect_hidden_areas(device.path)
    except DriveCommandError as exc:
        result.warnings.append(f"Hidden area detection unavailable: {exc}")
        return result

    for note in result.hidden_areas.notes:
        result.warnings.append(note)

    if result.hidden_areas.present:
        if dry_run and reset_hidden_areas:
            result.actions.append(
                "Would reset hidden areas to native capacity before sanitizing: "
                + result.hidden_areas.summary()
            )
        elif reset_hidden_areas:
            if progress:
                progress(0.12, "Resetting hidden areas to native capacity")
            cleared, actions = drive_commands.reset_hidden_areas(
                device.path, result.hidden_areas
            )
            result.actions.extend(actions)
            result.hidden_areas = drive_commands.detect_hidden_areas(device.path)
            if not cleared:
                result.blockers.append(
                    "Hidden areas could not be reset; part of the media would "
                    "remain hidden from both sanitization and verification."
                )
        else:
            result.blockers.append(
                result.hidden_areas.summary()
                + " Reset hidden areas before sanitizing, or the certificate "
                "would attest to a partial wipe. (Table A-5 Notes)"
            )

    return result


def aggregate_outcomes(folder_path, outcomes, method_key, media_type, dry_run):
    """Fold per-file outcomes into one job-level outcome.

    A lab job produces one certificate, so the per-file results are summed and
    the verification only passes if every file verified.
    """
    combined = SanitizationOutcome(
        target=os.path.abspath(folder_path),
        target_type="Folder",
        method_key=method_key,
        media_type=media_type,
        category=nist.METHODS[method_key].category,
        dry_run=dry_run,
        started_at=outcomes[0].started_at if outcomes else _now(),
    )
    combined.caveats = nist.caveats_for(method_key, media_type) + [nist.FILE_SCOPE_CAVEAT]
    combined.bytes_written = sum(o.bytes_written for o in outcomes)
    combined.target_size = sum(o.target_size for o in outcomes)
    combined.passes_applied = outcomes[0].passes_applied if outcomes else []

    failures = [o for o in outcomes if not o.success]
    verified = [o for o in outcomes if o.verified]
    checked = sum(o.verification.bytes_checked for o in outcomes if o.verification)
    mismatches = sum(o.verification.mismatch_count for o in outcomes if o.verification)

    combined.verification = verify_mod.VerificationResult(
        verification_type=VerificationType.NONE if dry_run else VerificationType.FULL,
        passed=not dry_run and not failures and len(verified) == len(outcomes),
        bytes_checked=checked,
        target_size=combined.target_size,
        locations_checked=len(outcomes),
        mismatch_count=mismatches,
        note=(
            "Dry run - nothing verified"
            if dry_run
            else f"{len(verified)} of {len(outcomes)} file(s) verified individually"
        ),
    )
    return _finish(
        combined,
        not failures,
        "" if not failures else f"{len(failures)} of {len(outcomes)} file(s) failed",
    )


@dataclass
class DriveCapabilities:
    """What a read-only probe learned about a drive's Purge support."""

    device_path: str
    bus: str = ""
    transport: object = None
    nvme: object = None       # dict from drive_commands.nvme_sanitize_capabilities
    security: object = None   # drive_commands.SecurityState
    errors: list = field(default_factory=list)
    probed: bool = False


@dataclass
class PurgeRecommendation:
    """The method Auto would issue for a drive, and why - or why it cannot."""

    method_key: object = None
    rationale: str = ""
    caveats: list = field(default_factory=list)
    reason_unavailable: str = ""

    @property
    def ok(self):
        return self.method_key is not None


def probe_drive_capabilities(device):
    """Read-only query of a drive's Purge capabilities. Linux only; never wipes."""
    caps = DriveCapabilities(device.path, device.bus, nist.bus_transport(device.bus))
    if platform.system() != "Linux":
        return caps
    caps.probed = True
    try:
        if caps.transport == "nvme":
            caps.nvme = drive_commands.nvme_sanitize_capabilities(device.path)
        elif caps.transport == "ata":
            caps.security = drive_commands.read_security_state(device.path)
    except DriveCommandError as exc:
        caps.errors.append(str(exc))
    return caps


def _recommend_nvme(caps, media):
    cap = caps.nvme
    if not cap:
        return PurgeRecommendation(
            reason_unavailable="Could not read the NVMe SANICAP capabilities; "
            + ("; ".join(caps.errors) or "the controller did not respond.")
        )
    if cap.get("block-erase"):
        key = nist.NVME_SANITIZE_BLOCK_ERASE.key
        return PurgeRecommendation(
            method_key=key,
            rationale=(
                f"NVMe Sanitize block erase is advertised in SANICAP "
                f"(0x{cap['sanicap']:x}); it erases every NAND block including "
                "over-provisioned and unmapped areas. (Table A-8)"
            ),
            caveats=list(nist.caveats_for(key, media)),
        )
    if cap.get("crypto-erase"):
        key = nist.NVME_SANITIZE_CRYPTO_ERASE.key
        return PurgeRecommendation(
            method_key=key,
            rationale="Block erase is not advertised; using NVMe Sanitize cryptographic erase.",
            caveats=list(nist.caveats_for(key, media)),
        )
    key = nist.NVME_FORMAT.key
    return PurgeRecommendation(
        method_key=key,
        rationale=f"No Sanitize action in SANICAP (0x{cap['sanicap']:x}); falling back to Format NVM.",
        caveats=list(nist.caveats_for(key, media))
        + [
            "Downgrade: Format NVM is weaker than NVMe Sanitize - no guaranteed "
            "coverage of unmapped areas and no progress reporting."
        ],
    )


def _recommend_ata(caps, media):
    state = caps.security
    if state is None:
        return PurgeRecommendation(
            reason_unavailable="Could not read the ATA security/identify data; "
            + ("; ".join(caps.errors) or "the drive did not report it (USB bridge?).")
        )
    note = ""
    if state.erase_blocked:
        note = " The drive is " + ("locked" if state.locked else "frozen") + (
            "; clear that in pre-flight before running."
        )
    if media in (MediaType.FLASH, MediaType.HYBRID):
        if getattr(state, "sanitize_block_erase_supported", False):
            key = nist.ATA_SANITIZE_BLOCK_ERASE.key
            return PurgeRecommendation(
                method_key=key,
                rationale="ATA Sanitize block erase is supported; it is the Purge "
                "for SATA flash. (Table A-8)" + note,
                caveats=list(nist.caveats_for(key, media)),
            )
        if getattr(state, "sanitize_crypto_supported", False):
            key = nist.CRYPTO_ERASE.key
            return PurgeRecommendation(
                method_key=key,
                rationale="ATA Sanitize crypto scramble is supported." + note,
                caveats=list(nist.caveats_for(key, media)),
            )
        return PurgeRecommendation(
            reason_unavailable="This SATA SSD advertises no ATA Sanitize feature "
            "set. ATA Secure Erase is only a Clear on flash (Table A-8 Notes), not "
            "a Purge, so Auto will not recommend it - use the three-pass overwrite, "
            "or choose ATA Secure Erase manually as a documented Clear."
        )
    if media is not MediaType.MAGNETIC:
        # Reachable for MediaType.UNKNOWN on an ATA bus (e.g. a SATA SSD whose
        # rotational flag is unreported). ATA Secure Erase is a Purge only on
        # confirmed magnetic media - it is Clear on flash - so refuse rather than
        # risk certifying a Clear as a Purge.
        return PurgeRecommendation(
            reason_unavailable="The media type of this ATA drive is unknown. ATA "
            "Secure Erase is a Purge only on magnetic disks (it is just a Clear on "
            "flash), so set the media type to Magnetic or Flash Memory first, then "
            "re-run Auto."
        )
    if state.supported:
        key = nist.ATA_SECURE_ERASE.key
        enhanced = " (enhanced)" if state.enhanced_erase_supported else ""
        return PurgeRecommendation(
            method_key=key,
            rationale=f"ATA Secure Erase{enhanced} is the Purge for magnetic media. "
            "(Table A-5, option 2)" + note,
            caveats=list(nist.caveats_for(key, media)),
        )
    return PurgeRecommendation(
        reason_unavailable="The drive does not support ATA Security commands; use "
        "the three-pass overwrite as the Purge-equivalent for magnetic media."
    )


def recommend_purge_method(device, caps=None, media_type=None):
    """Pick the strongest NIST Purge the drive actually supports, or say why not.

    Never recommends a method that is only a Clear on the target media (e.g. ATA
    Secure Erase on flash), and never a command the bus cannot carry.
    """
    media = media_type or device.media_type
    caps = caps or probe_drive_capabilities(device)
    if platform.system() != "Linux":
        return PurgeRecommendation(
            reason_unavailable="Drive-level Purge needs the Linux boot media to read "
            "the drive's capabilities; use an overwrite (Clear) on Windows."
        )
    if caps.transport == "nvme":
        return _recommend_nvme(caps, media)
    if caps.transport == "ata":
        return _recommend_ata(caps, media)
    return PurgeRecommendation(
        reason_unavailable=f"The {device.bus or 'unknown'} bus does not reliably "
        "pass Purge commands through (USB-SATA/NVMe bridges block them). Connect the "
        "drive to an internal SATA or NVMe port, or use an overwrite."
    )


def sanitize_device(
    device_path,
    method_key=nist.DEFAULT_METHOD,
    dry_run=True,
    verification_type=VerificationType.FULL,
    allow_system=False,
    reset_hidden_areas=False,
    unfreeze=False,
    progress=None,
    media_type=None,
):
    """Sanitize a whole storage device and verify the result.

    `media_type` is the operator's statement of the media, used only when the
    drive does not report it itself (typically behind a USB bridge).
    """
    device = find_device(device_path) or Device(path=device_path)
    if device.media_type is MediaType.UNKNOWN and media_type is not None:
        effective_media = media_type
    else:
        effective_media = device.media_type
    outcome = SanitizationOutcome(
        target=device_path,
        target_type="Device",
        method_key=method_key,
        media_type=effective_media,
        started_at=_now(),
        dry_run=dry_run,
        device=device,
    )
    is_auto = method_key == nist.AUTO_PURGE.key
    outcome.caveats = (
        [nist.HPA_DCO_CAVEAT] if is_auto
        else nist.caveats_for(method_key, effective_media) + [nist.HPA_DCO_CAVEAT]
    )

    method = nist.AUTO_PURGE if is_auto else nist.METHODS.get(method_key)
    if method is None:
        return _finish(outcome, False, f"Unknown sanitization method: {method_key}")
    outcome.category = method.category

    if platform.system() not in method.platforms:
        return _finish(
            outcome,
            False,
            f"{method.label} is not available on {platform.system()}",
        )

    # Fail closed: a drive command must never be dispatched to a drive whose bus
    # does not match its transport (an NVMe command to a SATA SSD, or any
    # pass-through command to a USB bridge), even if the UI is bypassed.
    # Overwrites and AUTO carry transport=None and pass.
    if method.transport is not None and method.transport != nist.bus_transport(device.bus):
        return _finish(
            outcome,
            False,
            f"{method.label} cannot run on a {device.bus or 'unknown'}-bus device: "
            "its transport does not match this drive. Pick a method offered for "
            "this drive, or connect it to an internal SATA/NVMe port.",
        )

    # The safety guard and pre-flight checks run for a dry run too. A
    # simulation that reports success on a target the live run would refuse is
    # worse than no simulation at all.
    try:
        assert_safe_target(device, allow_system=allow_system)
    except SafetyError as exc:
        return _finish(outcome, False, str(exc))

    try:
        outcome.preflight = run_preflight(
            device,
            reset_hidden_areas=reset_hidden_areas,
            unfreeze=unfreeze,
            dry_run=dry_run,
            progress=progress,
        )
    except DriveCommandError as exc:
        return _finish(outcome, False, f"Pre-flight check failed: {exc}")

    outcome.caveats.extend(outcome.preflight.warnings)
    outcome.passes_applied.extend(outcome.preflight.actions)

    if not outcome.preflight.ok:
        return _finish(outcome, False, outcome.preflight.summary())

    if method is nist.AUTO_PURGE:
        # Resolve to a concrete command from the capabilities pre-flight already
        # read, so there is no second probe and the dry run reports the real
        # method. Fail closed when nothing qualifies - never a Success record.
        caps = DriveCapabilities(
            device.path,
            device.bus,
            nist.bus_transport(device.bus),
            nvme=outcome.preflight.nvme_capabilities,
            security=outcome.preflight.security,
            probed=True,
        )
        recommendation = recommend_purge_method(device, caps, effective_media)
        if not recommendation.ok:
            return _finish(outcome, False, "Auto Purge: " + recommendation.reason_unavailable)
        method = nist.METHODS[recommendation.method_key]
        method_key = method.key
        outcome.method_key = method.key
        outcome.category = method.category
        outcome.caveats = (
            list(recommendation.caveats)
            + [nist.HPA_DCO_CAVEAT]
            + list(outcome.preflight.warnings)
        )
        outcome.passes_applied.append(
            f"Auto-selected {method.label}: {recommendation.rationale}"
        )

    if dry_run:
        plan_passes = (
            nist.build_overwrite_plan(method_key).passes
            if method in nist.OVERWRITE_METHODS
            else [(method.label, b"")]
        )
        outcome.target_size = device.size
        return _dry_run_outcome(
            outcome,
            type("Plan", (), {"passes": plan_passes})(),
            f"Would apply {method.label} to {device.label()}.",
        )

    if method in nist.OVERWRITE_METHODS:
        return _overwrite_device(outcome, device, method_key, verification_type, progress)
    return _hardware_sanitize(outcome, device, method, verification_type, progress)


def _overwrite_device(outcome, device, method_key, verification_type, progress):
    plan = nist.build_overwrite_plan(method_key)

    try:
        length = device_size(device.path)
    except OSError as exc:
        return _finish(outcome, False, f"Could not open device: {exc}")
    if length <= 0:
        return _finish(outcome, False, f"Could not determine the size of {device.path}")
    outcome.target_size = length

    try:
        def write_progress(fraction, label):
            if progress:
                progress(fraction * 0.7, label)

        applied, written, _ = wipe_utils.overwrite_device(
            device.path, plan, length, write_progress
        )
        outcome.passes_applied = applied
        outcome.bytes_written = written
    except OSError as exc:
        return _finish(
            outcome,
            False,
            f"Overwrite failed: {exc}. Volumes on the device may need to be "
            "dismounted before raw writes are permitted.",
        )

    try:
        if progress:
            progress(0.72, f"{verification_type.value} verification")
        verify_started = time.monotonic()

        def verify_progress(done, total):
            if not progress:
                return
            if verification_type is VerificationType.FULL:
                label = wipe_utils.rate_label("Verifying: reading every byte back", done, verify_started)
            else:
                label = f"Verifying: sample {done:,} of {total:,}"
            progress(0.72 + 0.28 * (done / total if total else 1), label)

        with open(device.path, "rb", buffering=0) as handle:
            if verification_type is VerificationType.FULL:
                outcome.verification = verify_mod.verify_full(
                    handle, length, plan.verify_tile, verify_progress
                )
            else:
                outcome.verification = verify_mod.verify_sampling(
                    handle, length, plan.verify_tile, progress=verify_progress
                )
    except OSError as exc:
        return _finish(outcome, False, f"Verification could not read the device: {exc}")

    if not outcome.verification.passed:
        return _finish(
            outcome, False, "Verification failed: device does not hold the expected pattern"
        )
    return _finish(outcome, True)


def _drive_command(method_key, poll):
    """Bind a NIST method to the drive command that implements it."""
    commands = {
        nist.ATA_SECURE_ERASE.key: lambda path: drive_commands.ata_secure_erase(path),
        nist.ATA_SANITIZE_BLOCK_ERASE.key: lambda path: drive_commands.ata_sanitize(
            path, "block-erase", poll=poll
        ),
        nist.CRYPTO_ERASE.key: lambda path: drive_commands.ata_sanitize(
            path, "crypto-scramble", poll=poll
        ),
        nist.NVME_SANITIZE_BLOCK_ERASE.key: lambda path: drive_commands.nvme_sanitize(
            path, "block-erase", poll=poll
        ),
        nist.NVME_SANITIZE_CRYPTO_ERASE.key: lambda path: drive_commands.nvme_sanitize(
            path, "crypto-erase", poll=poll
        ),
        nist.NVME_FORMAT.key: lambda path: drive_commands.nvme_format(path),
    }
    return commands.get(method_key)


def _hardware_sanitize(outcome, device, method, verification_type, progress):
    """Issue a vendor sanitize command and verify by before/after sampling.

    The post-sanitization contents of a block erase or Cryptographic Erase are
    not a known value, so Section 4.7.3's before/after sampling comparison is
    the applicable verification technique.
    """
    def poll(fraction, message):
        if progress:
            progress(0.2 + 0.6 * fraction, message)

    command = _drive_command(method.key, poll)
    if command is None:
        return _finish(outcome, False, f"No implementation for {method.label}")

    try:
        length = device_size(device.path)
    except OSError as exc:
        return _finish(outcome, False, f"Could not open device: {exc}")
    outcome.target_size = length

    try:
        if progress:
            progress(0.15, "Sampling media before sanitization")
        # Sample densely: more before-samples raise the chance of catching
        # regions that held distinctive data, which is what a crypto-erase
        # verification needs. (It cannot help on a genuinely blank drive; the
        # INCONCLUSIVE outcome covers that.)
        with open(device.path, "rb", buffering=0) as handle:
            before = verify_mod.read_samples(
                handle, length, subsections=verify_mod.DEFAULT_SUBSECTIONS * 2
            )
    except OSError as exc:
        return _finish(outcome, False, f"Could not sample device: {exc}")

    if progress:
        progress(0.2, f"Issuing {method.label}")
    try:
        ok, output = command(device.path)
    except DriveCommandError as exc:
        return _finish(outcome, False, str(exc))

    outcome.passes_applied.append(f"{method.label}: {output or 'completed'}")
    if not ok:
        return _finish(outcome, False, f"{method.label} failed: {output}")

    try:
        if progress:
            progress(0.8, "Sampling media after sanitization")
        with open(device.path, "rb", buffering=0) as handle:
            after = [
                {"offset": s["offset"], "data": _read_at(handle, s["offset"], len(s["data"]))}
                for s in before
            ]
    except OSError as exc:
        return _finish(outcome, False, f"Could not sample device after erase: {exc}")

    # Block erase leaves a uniform erased pattern; crypto erase and ATA Secure
    # Erase leave no guaranteed readback value, so they are verified by change.
    if method in nist.CHANGE_VERIFIED_METHODS:
        outcome.verification = verify_mod.verify_crypto_erase(before, after, length)
    else:
        outcome.verification = verify_mod.verify_block_erase(before, after, length)

    if outcome.verification.inconclusive:
        return _finish(
            outcome,
            False,
            "Verification inconclusive: too few sampled regions held distinctive "
            "data before the erase to confirm it changed the media (common on an "
            "empty or TRIMmed SSD). The drive reported success, but this tool "
            "could not verify it - re-verify with an independent tool before "
            "certifying.",
        )
    if not outcome.verification.passed:
        return _finish(
            outcome,
            False,
            "Verification failed: " + (
                outcome.verification.note
                or "sampled locations did not confirm sanitization"
            ),
        )
    return _finish(outcome, True)


def _read_at(handle, offset, size):
    handle.seek(offset)
    return handle.read(size)


def verify_only(target_path, expected_tile=b"\x00", verification_type=VerificationType.SAMPLING):
    """Re-verify a target independently of any wipe performed by this tool.

    Section 4.7.3 asks for secondary verification of at least 20 % of sanitized
    media, ideally by a different operator or tool.
    """
    if os.path.isfile(target_path):
        length = os.path.getsize(target_path)
    else:
        length = device_size(target_path)
    if length <= 0:
        raise OSError(f"{target_path} is empty or its size could not be determined")

    with open(target_path, "rb", buffering=0) as handle:
        if verification_type is VerificationType.FULL:
            return verify_mod.verify_full(handle, length, expected_tile)
        return verify_mod.verify_sampling(handle, length, expected_tile)
