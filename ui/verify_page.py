import datetime
import os

import pytz
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src import keys as key_store
from src import reports, wipe_engine, wipe_history
from src.nist import VerificationType

from theme import STYLESHEET

LOCAL_TZ = pytz.timezone("Asia/Kolkata")


def _to_local(iso_timestamp):
    if not iso_timestamp:
        return "-"
    try:
        parsed = datetime.datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
        return parsed.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
    except ValueError:
        return iso_timestamp


class VerifyPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(STYLESHEET)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignTop)

        header = QLabel("Verify")
        header.setObjectName("header")
        layout.addWidget(header)

        subtitle = QLabel(
            "Check a certificate signature, search the sanitization register, "
            "or independently re-verify media."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        layout.addWidget(self._certificate_group())
        layout.addWidget(self._register_group())
        layout.addWidget(self._media_group())

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        self.output.setObjectName("result")
        self.output.setMinimumHeight(200)
        layout.addWidget(self.output)

    def _certificate_group(self):
        group = QGroupBox("Certificate signature")
        layout = QVBoxLayout(group)

        row = QHBoxLayout()
        self.cert_path = QLineEdit()
        self.cert_path.setPlaceholderText("Path to a signed certificate (.json)")
        browse = QPushButton("Browse...")
        browse.setObjectName("small")
        browse.clicked.connect(self._browse_certificate)
        row.addWidget(self.cert_path)
        row.addWidget(browse)
        layout.addLayout(row)

        key_row = QHBoxLayout()
        self.key_path = QLineEdit()
        self.key_path.setPlaceholderText("Public key (leave blank to use this installation's key)")
        key_browse = QPushButton("Browse...")
        key_browse.setObjectName("small")
        key_browse.clicked.connect(self._browse_key)
        key_row.addWidget(self.key_path)
        key_row.addWidget(key_browse)
        layout.addLayout(key_row)

        button = QPushButton("Verify certificate")
        button.clicked.connect(self.verify_certificate)
        layout.addWidget(button)
        return group

    def _register_group(self):
        group = QGroupBox("Sanitization register")
        layout = QVBoxLayout(group)

        self.query = QLineEdit()
        self.query.setPlaceholderText(
            "SHA-256 hash, certificate ID, device serial number, or target path"
        )
        self.query.returnPressed.connect(self.search_register)
        layout.addWidget(self.query)

        row = QHBoxLayout()
        search = QPushButton("Search register")
        search.clicked.connect(self.search_register)
        show_all = QPushButton("Show all")
        show_all.setObjectName("small")
        show_all.clicked.connect(self.show_all_records)
        row.addWidget(search)
        row.addWidget(show_all)
        layout.addLayout(row)
        return group

    def _media_group(self):
        group = QGroupBox("Independent media re-verification (NIST 4.7.3 secondary check)")
        layout = QVBoxLayout(group)

        note = QLabel(
            "Reads the target back and confirms it holds only zeros. Use on media "
            "sanitized with a zero-fill method; a different tool should ideally "
            "perform this check."
        )
        note.setObjectName("note")
        note.setWordWrap(True)
        layout.addWidget(note)

        row = QHBoxLayout()
        self.media_path = QLineEdit()
        self.media_path.setPlaceholderText(r"File path, or device such as \\.\PhysicalDrive1")
        browse = QPushButton("Browse...")
        browse.setObjectName("small")
        browse.clicked.connect(self._browse_media)
        row.addWidget(self.media_path)
        row.addWidget(browse)
        layout.addLayout(row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Method:"))
        self.mode = QComboBox()
        self.mode.addItem("Sampling (NIST 4.7.3)", VerificationType.SAMPLING)
        self.mode.addItem("Full (every byte)", VerificationType.FULL)
        mode_row.addWidget(self.mode)
        mode_row.addStretch()
        layout.addLayout(mode_row)

        button = QPushButton("Re-verify media")
        button.clicked.connect(self.reverify_media)
        layout.addWidget(button)
        return group

    # --- actions -------------------------------------------------------

    def _browse_certificate(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select certificate", reports.REPORTS_DIR, "JSON certificates (*.json)"
        )
        if path:
            self.cert_path.setText(path)

    def _browse_key(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select public key", "", "PEM keys (*.pem)")
        if path:
            self.key_path.setText(path)

    def _browse_media(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select file to re-verify")
        if path:
            self.media_path.setText(path)

    def set_verification_hash(self, value):
        if value:
            self.query.setText(value)

    def verify_certificate(self):
        path = self.cert_path.text().strip()
        if not path:
            self.output.setPlainText("Select a certificate file first.")
            return

        key_path = self.key_path.text().strip() or None
        if key_path is None and not key_store.keys_exist():
            self.output.setPlainText(
                "No public key available. Provide one, or generate a keypair with "
                "python tools/generate_keys.py"
            )
            return

        try:
            valid, message = reports.verify_certificate(path, public_key_path=key_path)
        except Exception as exc:
            self.output.setPlainText(f"Could not verify: {exc}")
            return

        import json

        with open(path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        certificate = document.get("certificate", {})
        sanitization = certificate.get("sanitization", {})
        verification = certificate.get("verification") or {}

        lines = [
            "SIGNATURE VALID" if valid else "SIGNATURE INVALID",
            message,
            "",
            f"Certificate ID  : {certificate.get('certificate_id', '-')}",
            f"Standard        : {certificate.get('standard', '-')}",
            f"Tool            : {certificate.get('tool_used', '-')}",
            f"Dry run         : {certificate.get('dry_run')}",
            f"Target          : {sanitization.get('target', '-')}",
            f"Description     : {sanitization.get('description', '-')}",
            f"Method          : {sanitization.get('method_used', '-')}",
            f"Result          : {sanitization.get('result', '-')}",
            f"Completed       : {_to_local(sanitization.get('completed_at'))}",
            f"Verification    : {verification.get('verification_method', 'None')} "
            f"- {verification.get('result', 'Not verified')} "
            f"({verification.get('coverage_percent', 0)}% coverage)",
        ]
        if certificate.get("dry_run"):
            lines += ["", "NOTE: this certificate records a SIMULATION. No data was destroyed."]
        self.output.setPlainText("\n".join(lines))

    def search_register(self):
        query = self.query.text().strip()
        if not query:
            self.output.setPlainText("Enter a hash, certificate ID, serial number or path.")
            return
        matches = wipe_history.find_records(query)
        if not matches:
            self.output.setPlainText(
                f"No register entry matches '{query}'.\n\n"
                "The target may have been sanitized by another installation, or "
                "the register file may be missing."
            )
            return
        self.output.setPlainText(self._format_records(matches))

    def show_all_records(self):
        records = wipe_history.load_wipe_history()
        if not records:
            self.output.setPlainText("The sanitization register is empty.")
            return
        self.output.setPlainText(self._format_records(records))

    def _format_records(self, records):
        blocks = [f"{len(records)} register entr{'y' if len(records) == 1 else 'ies'}:", ""]
        for record in records:
            blocks.append(f"Certificate  : {record.get('certificate_id', '-')}")
            blocks.append(f"Target       : {record.get('target', '-')}")
            blocks.append(f"Media type   : {record.get('media_type', '-')}")
            blocks.append(f"Serial       : {record.get('serial_number') or '-'}")
            blocks.append(
                f"Method       : {record.get('sanitization_description', '-')} "
                f"/ {record.get('method_used', '-')}"
            )
            blocks.append(
                f"Verification : {record.get('verification_method', '-')} "
                f"- {record.get('verification_result', '-')}"
            )
            blocks.append(f"Result       : {record.get('result', '-')}")
            blocks.append(f"Completed    : {_to_local(record.get('completed_at'))}")
            if record.get("dry_run"):
                blocks.append("Mode         : DRY RUN (simulation only)")
            if record.get("pre_sanitization_sha256"):
                blocks.append(f"Pre-wipe hash: {record['pre_sanitization_sha256']}")
            blocks.append(f"PDF          : {record.get('pdf_certificate', '-')}")
            blocks.append("-" * 70)
        return "\n".join(blocks)

    def reverify_media(self):
        path = self.media_path.text().strip()
        if not path:
            self.output.setPlainText("Enter a file or device path to re-verify.")
            return
        try:
            result = wipe_engine.verify_only(
                path, expected_tile=b"\x00" * 512,
                verification_type=self.mode.currentData(),
            )
        except OSError as exc:
            self.output.setPlainText(
                f"Could not read {path}: {exc}\n\n"
                "Raw device access requires Administrator/root privileges."
            )
            return

        lines = [result.summary(), ""]
        if result.mismatches:
            lines.append("Residual non-zero data found at:")
            lines += [
                f"  offset {m['offset']:,} - found {m['found']}, expected {m['expected']}"
                for m in result.mismatches
            ]
            lines.append("")
            lines.append("The media does NOT appear to be sanitized.")
        elif result.passed:
            lines.append("No residual data found at the locations checked.")
        self.output.setPlainText("\n".join(lines))
