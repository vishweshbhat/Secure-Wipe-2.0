import datetime
import json
import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src import keys as key_store
from src import reports, wipe_engine, wipe_history
from src.device import list_devices
from src.nist import VerificationType

import theme
from widgets import Card, KeyValueList, PageHeader, VerdictBanner, Worker, label, scroll_area

REGISTER_COLUMNS = ("Completed", "Certificate", "Target", "Method", "Verification", "Result")


def _to_local(iso_timestamp):
    if not iso_timestamp:
        return "-"
    try:
        parsed = datetime.datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso_timestamp


def _path_row(placeholder, on_browse, extra=None):
    row = QHBoxLayout()
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    row.addWidget(edit, 1)
    if extra is not None:
        row.addWidget(extra)
    browse = QPushButton("Browse")
    browse.setIcon(theme.icon("folder", theme.TEXT, 15))
    browse.clicked.connect(on_browse)
    row.addWidget(browse)
    return row, edit


class VerifyPage(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.records = []

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(22)
        root.addWidget(PageHeader(
            "Verify",
            "Check a certificate's signature, independently re-read media, or "
            "search the sanitization register.",
        ))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(18)

        row = QHBoxLayout()
        row.setSpacing(18)
        row.addWidget(self._certificate_card(), 1)
        row.addWidget(self._media_card(), 1)
        layout.addLayout(row)

        self.result_card = Card("Result", icon="info")
        self.verdict = VerdictBanner()
        self.result_card.add(self.verdict)
        self.result_rows = KeyValueList(key_width=120)
        self.result_card.add(self.result_rows)
        self.result_text = QPlainTextEdit()
        self.result_text.setObjectName("details")
        self.result_text.setReadOnly(True)
        self.result_text.setMinimumHeight(120)
        self.result_card.add(self.result_text)
        self.result_card.setVisible(False)
        layout.addWidget(self.result_card)

        layout.addWidget(self._register_card())
        layout.addStretch()
        root.addWidget(scroll_area(body), 1)

    # --- cards --------------------------------------------------------------

    def _certificate_card(self):
        card = Card(
            "Certificate signature",
            "Confirms a JSON certificate is unaltered and names the key that signed it.",
            icon="file-check",
        )
        card.add(label("CERTIFICATE (.JSON)", "fieldLabel"))
        row, self.cert_path = _path_row("Path to a signed certificate", self._browse_certificate)
        card.add(row)
        card.add(label("PUBLIC KEY", "fieldLabel"))
        row, self.key_path = _path_row("Leave blank to use this installation's key", self._browse_key)
        card.add(row)
        button = QPushButton("Verify certificate")
        button.setObjectName("primary")
        button.setIcon(theme.icon("shield-check", theme.ON_ACCENT, 16))
        button.clicked.connect(self.verify_certificate)
        card.add(button)
        card.body.addStretch()
        return card

    def _media_card(self):
        card = Card(
            "Re-verify media",
            "Reads a target back and confirms it holds only zeros. NIST 4.7.3 asks "
            "for a secondary check on 20% of media, ideally with a different tool.",
            icon="search",
        )
        card.add(label("FILE OR DRIVE", "fieldLabel"))
        pick = QPushButton("Drive")
        pick.setIcon(theme.icon("drive", theme.TEXT, 15))
        pick.clicked.connect(lambda: self._pick_device(pick))
        row, self.media_path = _path_row(r"File, or a drive such as \\.\PhysicalDrive1", self._browse_media, pick)
        card.add(row)
        card.add(label("COVERAGE", "fieldLabel"))
        self.mode = QComboBox()
        self.mode.addItem("Sampling (NIST 4.7.3, 10%+)", VerificationType.SAMPLING)
        self.mode.addItem("Full (every byte)", VerificationType.FULL)
        card.add(self.mode)
        self.reverify_btn = QPushButton("Re-verify media")
        self.reverify_btn.setObjectName("primary")
        self.reverify_btn.setIcon(theme.icon("search", theme.ON_ACCENT, 16))
        self.reverify_btn.clicked.connect(self.reverify_media)
        card.add(self.reverify_btn)
        card.body.addStretch()
        return card

    def _register_card(self):
        count = QPushButton("Show all")
        count.setObjectName("ghost")
        count.setIcon(theme.icon("list", theme.MUTED, 15))
        count.clicked.connect(self.show_all_records)
        card = Card(
            "Sanitization register",
            "Every certificate this installation has issued. Double-click a row to open its PDF.",
            icon="list",
            trailing=count,
        )
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search by SHA-256, certificate ID, serial number or path")
        self.query.addAction(theme.icon("search", theme.FAINT, 16), QLineEdit.LeadingPosition)
        self.query.returnPressed.connect(self.search_register)
        search = QPushButton("Search")
        search.setObjectName("primary")
        search.clicked.connect(self.search_register)
        row.addWidget(self.query, 1)
        row.addWidget(search)
        card.add(row)

        self.table = QTableWidget(0, len(REGISTER_COLUMNS))
        self.table.setHorizontalHeaderLabels([c.upper() for c in REGISTER_COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setMinimumHeight(300)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.cellDoubleClicked.connect(self._open_record)
        card.add(self.table)
        self.register_hint = label("", "muted")
        card.add(self.register_hint)
        return card

    def showEvent(self, event):
        super().showEvent(event)
        if not self.query.text().strip():
            self.show_all_records()

    # --- browsing -----------------------------------------------------------

    def _browse_certificate(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select certificate", reports.REPORTS_DIR, "JSON certificates (*.json)"
        )
        if path:
            self.cert_path.setText(os.path.normpath(path))

    def _browse_key(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select public key", "", "PEM keys (*.pem)")
        if path:
            self.key_path.setText(os.path.normpath(path))

    def _browse_media(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select file to re-verify")
        if path:
            self.media_path.setText(os.path.normpath(path))

    def _pick_device(self, anchor):
        menu = QMenu(self)
        try:
            devices = list_devices()
        except Exception as exc:
            menu.addAction(f"Could not list drives: {exc}").setEnabled(False)
            devices = []
        for device in devices:
            action = menu.addAction(theme.icon("usb" if device.removable else "drive", theme.MUTED, 16), device.label())
            action.triggered.connect(lambda _checked=False, p=device.path: self.media_path.setText(p))
        if not devices:
            menu.addAction("No drives found").setEnabled(False)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def set_verification_hash(self, value):
        if value:
            self.query.setText(value)
            self.search_register()

    # --- results ------------------------------------------------------------

    def _show(self, tone, title, subtitle="", rows=(), text=""):
        self.verdict.set(tone, title, subtitle)
        self.result_rows.set_rows(list(rows))
        self.result_rows.setVisible(bool(rows))
        self.result_text.setPlainText(text)
        self.result_text.setVisible(bool(text))
        self.result_card.setVisible(True)

    def verify_certificate(self):
        path = self.cert_path.text().strip()
        if not path:
            self._show("warning", "Select a certificate first")
            return
        key_path = self.key_path.text().strip() or None
        if key_path is None and not key_store.keys_exist():
            self._show(
                "warning", "No public key available",
                "Provide the signer's public key, or generate a keypair in Settings.",
            )
            return

        try:
            valid, message = reports.verify_certificate(path, public_key_path=key_path)
            with open(path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except Exception as exc:
            self._show("danger", "Could not verify", str(exc))
            return

        certificate = document.get("certificate", {})
        sanitization = certificate.get("sanitization", {})
        verification = certificate.get("verification") or {}
        rows = [
            ("Certificate ID", certificate.get("certificate_id", "-"), {"mono": True}),
            ("Target", sanitization.get("target", "-")),
            ("Method", f"{sanitization.get('description', '-')}  ·  {sanitization.get('method_used', '-')}"),
            ("Result", sanitization.get("result", "-")),
            ("Completed", _to_local(sanitization.get("completed_at"))),
            (
                "Verification",
                f"{verification.get('verification_method', 'None')}: "
                f"{verification.get('result', 'Not verified')} "
                f"({verification.get('coverage_percent', 0)}% coverage)",
            ),
            ("Standard", certificate.get("standard", "-")),
            ("Tool", certificate.get("tool_used", "-")),
        ]
        if certificate.get("dry_run"):
            rows.append(("Mode", "SIMULATION: no data was destroyed", {"tone": "accent"}))
        if valid:
            self._show("success", "Signature valid", message, rows)
        else:
            self._show("danger", "Signature invalid", message, rows)

    def reverify_media(self):
        path = self.media_path.text().strip()
        if not path:
            self._show("warning", "Enter a file or drive to re-verify")
            return
        mode = self.mode.currentData()
        self.reverify_btn.setEnabled(False)
        self.reverify_btn.setText("Reading...")
        self.worker = Worker(lambda _progress: wipe_engine.verify_only(
            path, expected_tile=b"\x00" * 512, verification_type=mode,
        ))
        self.worker.completed.connect(lambda result: self._on_reverified(path, result))
        self.worker.failed.connect(lambda message: self._show(
            "danger", f"Could not read {path}", message + "\n\nRaw drive access needs Administrator/root.",
        ))
        self.worker.finished.connect(self._reverify_done)
        self.worker.start()

    def _reverify_done(self):
        self.worker = None
        self.reverify_btn.setEnabled(True)
        self.reverify_btn.setText("Re-verify media")

    def _on_reverified(self, path, result):
        rows = [
            ("Target", path),
            ("Coverage", f"{result.bytes_checked:,} of {result.target_size:,} bytes ({result.coverage_ratio * 100:.2f}%)"),
            ("Locations", f"{result.locations_checked:,}"),
            ("Mismatches", f"{result.mismatch_count:,} byte(s)"),
        ]
        text = ""
        if result.mismatches:
            text = "Residual non-zero data found at:\n" + "\n".join(
                f"  offset {m['offset']:,}: found {m['found']}, expected {m['expected']}"
                for m in result.mismatches
            )
        if result.passed:
            self._show("success", "No residual data found", result.summary(), rows, text)
        else:
            self._show("danger", "Media does NOT appear sanitized", result.summary(), rows, text)

    # --- register -----------------------------------------------------------

    def search_register(self):
        query = self.query.text().strip()
        if not query:
            self.show_all_records()
            return
        self._fill_table(wipe_history.find_records(query), f"matching '{query}'")

    def show_all_records(self):
        self.query.clear()
        self._fill_table(wipe_history.load_wipe_history(), "in the register")

    def _fill_table(self, records, scope):
        self.records = list(reversed(records))
        self.table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            if record.get("dry_run"):
                result, color = "Simulation", theme.ACCENT
            elif record.get("result") == "Success":
                result, color = "Success", theme.SUCCESS
            else:
                result, color = record.get("result") or "Failed", theme.DANGER
            if record.get("dry_run"):
                verification = "Not run (simulation)"
            else:
                verification = f"{record.get('verification_method', '-')}: {record.get('verification_result', '-')}"
            values = (
                _to_local(record.get("completed_at")),
                record.get("certificate_id", "-"),
                record.get("target", "-"),
                f"{record.get('sanitization_description', '-')} · {record.get('method_used', '-')}",
                verification,
                result,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                if column == len(values) - 1:
                    item.setForeground(QColor(color))
                self.table.setItem(row, column, item)
        count = len(self.records)
        if count:
            self.register_hint.setText(f"{count} certificate{'s' if count != 1 else ''} {scope}.")
        else:
            self.register_hint.setText(f"No certificates {scope}.")

    def _open_record(self, row, _column):
        pdf = self.records[row].get("pdf_certificate")
        if pdf and os.path.exists(pdf):
            QDesktopServices.openUrl(QUrl.fromLocalFile(pdf))
