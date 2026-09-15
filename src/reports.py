"""Certificate of Sanitization generation.

Field set and layout follow NIST SP 800-88 Rev. 1 Section 4.8 and the sample
form in Appendix G. Certificates are emitted as JSON (signed, machine
verifiable) and PDF (signed, printable).
"""

import datetime
import json
import os
from dataclasses import dataclass, asdict

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src import keys as key_store
from src.nist import STANDARD, TOOL_IDENTIFIER

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPORTS_DIR = os.path.join(BASE_DIR, "reports")

SIGNATURE_ALGORITHM = "RSASSA-PSS with SHA-256"
CANONICALIZATION = "UTF-8 JSON, sorted keys, separators (',', ':')"


@dataclass
class Operator:
    """A person named on the certificate (Section 4.8)."""

    name: str = ""
    title: str = ""
    organization: str = ""
    location: str = ""
    contact: str = ""

    def is_empty(self):
        return not any(asdict(self).values())


@dataclass
class MediaIdentity:
    """Identification of the sanitized media (Section 4.8)."""

    manufacturer: str = ""
    model: str = ""
    serial: str = ""
    property_number: str = ""
    media_source: str = ""
    pre_classification: str = ""
    post_classification: str = ""
    post_destination: str = ""
    backup_location: str = ""


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _certificate_id(outcome):
    stamp = (outcome.completed_at or datetime.datetime.now(datetime.timezone.utc)).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    base = os.path.basename(outcome.target.rstrip("\\/")) or "device"
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in base)
    return f"BS-{stamp}-{safe}"[:96]


def build_certificate(
    outcome,
    media=None,
    sanitized_by=None,
    verified_by=None,
    notes="",
):
    """Assemble the certificate payload for a completed sanitization."""
    media = media or MediaIdentity()
    sanitized_by = sanitized_by or Operator()
    verified_by = verified_by or Operator()

    device = outcome.device
    if device is not None:
        media.manufacturer = media.manufacturer or (device.bus or "")
        media.model = media.model or device.model
        media.serial = media.serial or device.serial

    verification = outcome.verification
    return {
        "certificate_id": _certificate_id(outcome),
        "standard": STANDARD,
        "tool_used": TOOL_IDENTIFIER,
        "dry_run": outcome.dry_run,
        "media": {
            "manufacturer": media.manufacturer,
            "model": media.model,
            "serial_number": media.serial,
            "property_number": media.property_number,
            "media_type": outcome.media_type.value,
            "media_source": media.media_source,
            "pre_sanitization_classification": media.pre_classification,
            "post_sanitization_classification": media.post_classification,
            "post_sanitization_destination": media.post_destination,
            "data_backup": media.backup_location,
        },
        "sanitization": {
            "target": outcome.target,
            "target_type": outcome.target_type,
            "description": outcome.category.value,
            "method_used": outcome.method.label,
            "method_reference": outcome.method.reference,
            "passes_applied": outcome.passes_applied,
            "bytes_written": outcome.bytes_written,
            "target_size_bytes": outcome.target_size,
            "pre_sanitization_sha256": outcome.pre_wipe_hash,
            "started_at": outcome.started_at.isoformat() if outcome.started_at else None,
            "completed_at": outcome.completed_at.isoformat() if outcome.completed_at else None,
            "result": "Success" if outcome.success else "Failed",
            "error": outcome.error,
        },
        "verification": verification.as_dict() if verification else None,
        "preflight": outcome.preflight.as_dict() if outcome.preflight else None,
        "personnel": {
            "sanitized_by": asdict(sanitized_by),
            "verified_by": asdict(verified_by),
        },
        "caveats": outcome.caveats,
        "notes": notes,
    }


def sign_certificate(certificate, private_key_path=None, passphrase=None):
    """Wrap a certificate in a signature envelope."""
    private_key = key_store.load_private_key(private_key_path, passphrase=passphrase)
    signature = key_store.sign_data(private_key, _canonical(certificate))
    return {
        "certificate": certificate,
        "signature": {
            "algorithm": SIGNATURE_ALGORITHM,
            "canonicalization": CANONICALIZATION,
            "public_key_fingerprint": key_store.fingerprint(private_key.public_key()),
            "value": signature.hex(),
        },
    }


def verify_certificate(document, public_key_path=None):
    """Check a signed certificate against a public key.

    Accepts a path to a JSON certificate or an already-loaded document.
    """
    if isinstance(document, (str, os.PathLike)):
        with open(document, "r", encoding="utf-8") as handle:
            document = json.load(handle)

    envelope = document.get("signature")
    certificate = document.get("certificate")
    if not envelope or certificate is None:
        return False, "Document is not a signed ByteShift certificate"

    public_key = key_store.load_public_key(public_key_path)
    expected = key_store.fingerprint(public_key)
    presented = envelope.get("public_key_fingerprint", "")
    if presented and presented != expected:
        return False, (
            f"Certificate was signed by a different key "
            f"(certificate: {presented}, supplied key: {expected})"
        )

    try:
        signature = bytes.fromhex(envelope["value"])
    except (KeyError, ValueError):
        return False, "Signature value is missing or malformed"

    if key_store.verify_signature(public_key, signature, _canonical(certificate)):
        return True, f"Signature valid (key {expected})"
    return False, "Signature does not match the certificate contents"


# --- PDF rendering -------------------------------------------------------


def _styles():
    sheet = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "CertTitle", parent=sheet["Title"], fontSize=18, spaceAfter=2, alignment=TA_CENTER
        ),
        "subtitle": ParagraphStyle(
            "CertSubtitle",
            parent=sheet["Normal"],
            fontSize=9.5,
            textColor=colors.HexColor("#555555"),
            alignment=TA_CENTER,
            spaceAfter=10,
        ),
        "section": ParagraphStyle(
            "CertSection",
            parent=sheet["Heading2"],
            fontSize=11,
            spaceBefore=12,
            spaceAfter=4,
            textColor=colors.HexColor("#1a1a1a"),
        ),
        "cell": ParagraphStyle("CertCell", parent=sheet["Normal"], fontSize=8.5, leading=11),
        "mono": ParagraphStyle(
            "CertMono", parent=sheet["Normal"], fontName="Courier", fontSize=7, leading=9
        ),
        "banner": ParagraphStyle(
            "CertBanner",
            parent=sheet["Normal"],
            fontSize=12,
            alignment=TA_CENTER,
            textColor=colors.white,
        ),
        "note": ParagraphStyle(
            "CertNote", parent=sheet["Normal"], fontSize=7.5, leading=10,
            textColor=colors.HexColor("#444444"),
        ),
    }


def _field_table(rows, styles, width=170 * mm):
    data = [
        [Paragraph(f"<b>{label}</b>", styles["cell"]), Paragraph(str(value or "-"), styles["cell"])]
        for label, value in rows
    ]
    table = Table(data, colWidths=[55 * mm, width - 55 * mm])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f4f4f4")),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _banner(text, color, styles):
    table = Table([[Paragraph(f"<b>{text}</b>", styles["banner"])]], colWidths=[170 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), color),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def _signature_block(label, person, styles):
    rows = [
        [
            Paragraph(f"<b>{label}</b>", styles["cell"]),
            Paragraph("Signature", styles["cell"]),
            Paragraph("Date", styles["cell"]),
        ],
        [
            Paragraph(
                f"{person.get('name') or '&nbsp;'}<br/>{person.get('title') or ''}<br/>"
                f"{person.get('organization') or ''}<br/>{person.get('location') or ''}<br/>"
                f"{person.get('contact') or ''}",
                styles["cell"],
            ),
            Paragraph("<br/><br/>________________________", styles["cell"]),
            Paragraph("<br/><br/>________________", styles["cell"]),
        ],
    ]
    table = Table(rows, colWidths=[80 * mm, 55 * mm, 35 * mm])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4f4f4")),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def render_pdf(document, pdf_path):
    """Render a signed certificate to a printable PDF."""
    certificate = document["certificate"]
    envelope = document["signature"]
    media = certificate["media"]
    sanitization = certificate["sanitization"]
    verification = certificate.get("verification") or {}
    personnel = certificate["personnel"]
    styles = _styles()

    story = [
        Paragraph("Certificate of Sanitization", styles["title"]),
        Paragraph(
            f"{certificate['standard']} &bull; issued by {certificate['tool_used']} &bull; "
            f"Certificate ID {certificate['certificate_id']}",
            styles["subtitle"],
        ),
    ]

    if certificate.get("dry_run"):
        story += [
            _banner(
                "DRY RUN - SIMULATION ONLY - NO DATA WAS DESTROYED",
                colors.HexColor("#b26a00"),
                styles,
            ),
            Spacer(1, 8),
        ]
    elif sanitization["result"] == "Success" and verification.get("result") == "Passed":
        story += [
            _banner("SANITIZATION VERIFIED", colors.HexColor("#1b7f3b"), styles),
            Spacer(1, 8),
        ]
    else:
        story += [
            _banner("SANITIZATION NOT VERIFIED", colors.HexColor("#b3261e"), styles),
            Spacer(1, 8),
        ]

    story += [
        Paragraph("Media Information", styles["section"]),
        _field_table(
            [
                ("Manufacturer", media["manufacturer"]),
                ("Model", media["model"]),
                ("Serial Number", media["serial_number"]),
                ("Property Number", media["property_number"]),
                ("Media Type", media["media_type"]),
                ("Media Source", media["media_source"]),
                ("Pre-Sanitization Classification", media["pre_sanitization_classification"]),
                ("Post-Sanitization Classification", media["post_sanitization_classification"]),
                ("Post-Sanitization Destination", media["post_sanitization_destination"]),
                ("Data Backup", media["data_backup"]),
            ],
            styles,
        ),
        Paragraph("Sanitization Details", styles["section"]),
        _field_table(
            [
                ("Target", sanitization["target"]),
                ("Target Type", sanitization["target_type"]),
                ("Sanitization Description", sanitization["description"]),
                ("Method Used", sanitization["method_used"]),
                ("NIST Reference", sanitization["method_reference"]),
                ("Passes Applied", "<br/>".join(sanitization["passes_applied"]) or "-"),
                ("Target Size", f"{sanitization['target_size_bytes']:,} bytes"),
                ("Bytes Written", f"{sanitization['bytes_written']:,} bytes"),
                ("Started (UTC)", sanitization["started_at"]),
                ("Completed (UTC)", sanitization["completed_at"]),
                ("Result", sanitization["result"]),
            ]
            + ([("Error", sanitization["error"])] if sanitization["error"] else []),
            styles,
        ),
        Paragraph("Verification", styles["section"]),
        _field_table(
            [
                ("Verification Method", verification.get("verification_method", "None")),
                ("Result", verification.get("result", "Not verified")),
                ("Locations Checked", f"{verification.get('locations_checked', 0):,}"),
                ("Bytes Checked", f"{verification.get('bytes_checked', 0):,}"),
                ("Coverage", f"{verification.get('coverage_percent', 0)}%"),
                ("Mismatching Bytes", f"{verification.get('mismatching_bytes', 0):,}"),
                ("Note", verification.get("note", "")),
            ],
            styles,
        ),
    ]

    preflight = certificate.get("preflight")
    if preflight:
        hidden = preflight.get("hidden_areas") or {}
        security = preflight.get("ata_security") or {}
        rows = [("Pre-flight result", preflight.get("summary", "-"))]
        if hidden:
            rows.append(("Hidden areas (HPA/DCO)", hidden.get("summary", "-")))
            rows.append(("Hidden sectors", f"{hidden.get('hidden_sectors', 0):,}"))
        if security:
            rows.append(
                (
                    "ATA security",
                    f"supported={security.get('supported')}, "
                    f"frozen={security.get('frozen')}, "
                    f"locked={security.get('locked')}",
                )
            )
        if preflight.get("nvme_sanitize_capabilities"):
            capabilities = preflight["nvme_sanitize_capabilities"]
            supported = [
                name
                for name in ("block-erase", "crypto-erase", "overwrite")
                if capabilities.get(name)
            ]
            rows.append(("NVMe sanitize support", ", ".join(supported) or "none"))
        if preflight.get("actions_taken"):
            rows.append(("Actions taken", "<br/>".join(preflight["actions_taken"])))
        story += [Paragraph("Pre-flight Checks", styles["section"]), _field_table(rows, styles)]

    if sanitization.get("pre_sanitization_sha256"):
        story += [
            Paragraph("Pre-Sanitization Digest", styles["section"]),
            Paragraph(f"SHA-256: {sanitization['pre_sanitization_sha256']}", styles["mono"]),
        ]

    story += [Paragraph("Personnel", styles["section"])]
    story.append(_signature_block("Sanitized by", personnel["sanitized_by"], styles))
    story.append(Spacer(1, 6))
    story.append(_signature_block("Verified by", personnel["verified_by"], styles))

    story += [
        Paragraph("Digital Signature", styles["section"]),
        _field_table(
            [
                ("Algorithm", envelope["algorithm"]),
                ("Canonicalization", envelope["canonicalization"]),
                ("Public Key Fingerprint", envelope["public_key_fingerprint"]),
            ],
            styles,
        ),
        Spacer(1, 4),
        Paragraph(envelope["value"], styles["mono"]),
    ]

    if certificate.get("caveats"):
        items = "".join(f"<br/>&bull; {c}" for c in certificate["caveats"])
        story += [
            Paragraph("Scope and Limitations", styles["section"]),
            Paragraph(items.lstrip("<br/>"), styles["note"]),
        ]

    if certificate.get("notes"):
        story += [
            Paragraph("Notes", styles["section"]),
            Paragraph(certificate["notes"], styles["note"]),
        ]

    os.makedirs(os.path.dirname(pdf_path) or ".", exist_ok=True)
    SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Certificate of Sanitization {certificate['certificate_id']}",
        author=certificate["tool_used"],
    ).build(story)
    return pdf_path


def generate_certificate(
    outcome,
    media=None,
    sanitized_by=None,
    verified_by=None,
    notes="",
    reports_dir=None,
    private_key_path=None,
    passphrase=None,
):
    """Build, sign and write the JSON and PDF certificates for a sanitization."""
    reports_dir = reports_dir or REPORTS_DIR
    os.makedirs(reports_dir, exist_ok=True)

    certificate = build_certificate(outcome, media, sanitized_by, verified_by, notes)
    document = sign_certificate(certificate, private_key_path, passphrase=passphrase)

    stem = certificate["certificate_id"]
    json_path = os.path.join(reports_dir, f"{stem}.json")
    pdf_path = os.path.join(reports_dir, f"{stem}.pdf")

    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2)
    render_pdf(document, pdf_path)

    return json_path, pdf_path, document
