"""Local register of sanitization actions.

Section 4.8 notes that the value of certificates depends on the organization
keeping records across the media lifecycle, so every certificate issued is also
appended here.
"""

import json
import os
import tempfile

from src.reports import REPORTS_DIR

HISTORY_FILE = os.path.join(REPORTS_DIR, "wipe_history.json")


def load_wipe_history(path=None):
    path = path or HISTORY_FILE
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (json.JSONDecodeError, OSError):
        return []


def _write_atomic(records, path):
    """Replace the register in one step so a crash cannot truncate it."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=directory, delete=False, suffix=".tmp"
    )
    try:
        json.dump(records, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)


def save_wipe_record(record, path=None):
    path = path or HISTORY_FILE
    records = load_wipe_history(path)
    records.append(record)
    _write_atomic(records, path)
    return record


def record_from_certificate(document, json_path, pdf_path):
    """Condense a signed certificate into a register entry."""
    certificate = document["certificate"]
    sanitization = certificate["sanitization"]
    verification = certificate.get("verification") or {}
    return {
        "certificate_id": certificate["certificate_id"],
        "target": sanitization["target"],
        "target_type": sanitization["target_type"],
        "media_type": certificate["media"]["media_type"],
        "serial_number": certificate["media"]["serial_number"],
        "sanitization_description": sanitization["description"],
        "method_used": sanitization["method_used"],
        "result": sanitization["result"],
        "verification_method": verification.get("verification_method", "None"),
        "verification_result": verification.get("result", "Not verified"),
        "pre_sanitization_sha256": sanitization["pre_sanitization_sha256"],
        "completed_at": sanitization["completed_at"],
        "dry_run": certificate["dry_run"],
        "public_key_fingerprint": document["signature"]["public_key_fingerprint"],
        "json_certificate": json_path,
        "pdf_certificate": pdf_path,
    }


def find_records(query):
    """Look up register entries by hash, certificate id, serial or target."""
    needle = (query or "").strip().lower()
    if not needle:
        return []
    matches = []
    for record in load_wipe_history():
        haystack = [
            record.get("pre_sanitization_sha256", ""),
            record.get("certificate_id", ""),
            record.get("serial_number", ""),
            record.get("target", ""),
        ]
        if any(needle == str(value).strip().lower() for value in haystack):
            matches.append(record)
        elif needle in str(record.get("target", "")).lower():
            matches.append(record)
    return matches
