import os
import platform

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src import keys as key_store
from src import nist, reports, wipe_engine, wipe_history
from src.device import SafetyError, list_devices
from src.nist import MediaType, VerificationType

from theme import STYLESHEET

CONFIRM_PHRASE = "ERASE"


class SanitizeWorker(QThread):
    """Runs a sanitization off the UI thread; device wipes can run for hours."""

    progressed = Signal(float, str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        try:
            self.completed.emit(self.job(self.progressed.emit))
        except SafetyError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class HomePage(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.last_outcome = None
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

        header = QLabel("ByteShift")
        header.setObjectName("header")
        layout.addWidget(header)

        subtitle = QLabel(f"Media sanitization to {nist.STANDARD}")
        subtitle.setObjectName("subtitle")
        layout.addWidget(subtitle)

        self.mode_banner = QLabel()
        self.mode_banner.setObjectName("banner")
        self.mode_banner.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.mode_banner)

        layout.addWidget(self._target_group())
        layout.addWidget(self._method_group())
        layout.addWidget(self._certificate_group())

        self.dry_run_box = QCheckBox("Dry run (simulate only - nothing is written)")
        self.dry_run_box.setChecked(True)
        self.dry_run_box.setObjectName("dryrun")
        self.dry_run_box.toggled.connect(self._refresh_mode)
        layout.addWidget(self.dry_run_box)

        self.run_btn = QPushButton("Run Sanitization")
        self.run_btn.setObjectName("run")
        self.run_btn.clicked.connect(self.run_sanitization)
        layout.addWidget(self.run_btn)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.status = QLabel("Ready.")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setObjectName("result")
        self.result.setMinimumHeight(160)
        layout.addWidget(self.result)

        self._refresh_devices()
        self._refresh_methods()
        self._refresh_mode()

    # --- form construction ---------------------------------------------

    def _target_group(self):
        group = QGroupBox("1. Target")
        layout = QVBoxLayout(group)

        row = QHBoxLayout()
        self.target_file = QRadioButton("File")
        self.target_folder = QRadioButton("Folder")
        self.target_device = QRadioButton("Whole device")
        self.target_file.setChecked(True)
        for button in (self.target_file, self.target_folder, self.target_device):
            button.toggled.connect(self._refresh_target_mode)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Select a file or folder")
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.setObjectName("small")
        self.browse_btn.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit)
        path_row.addWidget(self.browse_btn)
        layout.addLayout(path_row)

        device_row = QHBoxLayout()
        self.device_combo = QComboBox()
        self.device_combo.currentIndexChanged.connect(self._device_changed)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("small")
        self.refresh_btn.clicked.connect(self._refresh_devices)
        device_row.addWidget(self.device_combo)
        device_row.addWidget(self.refresh_btn)
        layout.addLayout(device_row)

        media_row = QHBoxLayout()
        media_row.addWidget(QLabel("Media type:"))
        self.media_combo = QComboBox()
        for media in MediaType:
            self.media_combo.addItem(media.value, media)
        self.media_combo.setCurrentIndex(self.media_combo.findData(MediaType.UNKNOWN))
        self.media_combo.currentIndexChanged.connect(self._refresh_methods)
        media_row.addWidget(self.media_combo)
        media_row.addStretch()
        layout.addLayout(media_row)

        self._refresh_target_mode()
        return group

    def _method_group(self):
        group = QGroupBox("2. Method and verification")
        layout = QVBoxLayout(group)

        self.method_combo = QComboBox()
        self.method_combo.currentIndexChanged.connect(self._method_changed)
        layout.addWidget(self.method_combo)

        self.method_note = QLabel()
        self.method_note.setObjectName("note")
        self.method_note.setWordWrap(True)
        # Long NIST caveats must wrap rather than widen the whole page.
        self.method_note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.MinimumExpanding)
        layout.addWidget(self.method_note)

        verify_row = QHBoxLayout()
        verify_row.addWidget(QLabel("Verification:"))
        self.verify_full = QRadioButton("Full (read every byte)")
        self.verify_sampling = QRadioButton("Sampling (NIST 4.7.3, >=10%)")
        self.verify_full.setChecked(True)
        verify_row.addWidget(self.verify_full)
        verify_row.addWidget(self.verify_sampling)
        verify_row.addStretch()
        layout.addLayout(verify_row)

        self.reset_hidden_box = QCheckBox(
            "Reset hidden areas (HPA/DCO) to native capacity before sanitizing"
        )
        self.reset_hidden_box.setToolTip(
            "Table A-5 Notes: a Host Protected Area or Device Configuration "
            "Overlay hides part of the media from both the wipe and the "
            "verification. Without this, their presence blocks the run."
        )
        layout.addWidget(self.reset_hidden_box)

        self.unfreeze_box = QCheckBox(
            "Attempt to unfreeze a frozen drive (suspend to RAM and resume)"
        )
        self.unfreeze_box.setToolTip(
            "Most firmware issues SECURITY FREEZE LOCK at power-on. Suspending "
            "to RAM usually clears it. If it fails, hot-plug the drive instead."
        )
        layout.addWidget(self.unfreeze_box)

        self.drive_options_note = QLabel(
            "Hidden-area and freeze checks require hdparm and run on Linux only."
        )
        self.drive_options_note.setObjectName("note")
        self.drive_options_note.setWordWrap(True)
        layout.addWidget(self.drive_options_note)
        return group

    def _certificate_group(self):
        group = QGroupBox("3. Certificate details (NIST SP 800-88 Section 4.8)")
        form = QFormLayout(group)
        form.setLabelAlignment(Qt.AlignRight)

        self.fields = {}
        for key, label in (
            ("operator_name", "Operator name"),
            ("operator_title", "Position / title"),
            ("operator_org", "Organization"),
            ("operator_location", "Location"),
            ("operator_contact", "Phone / contact"),
            ("property_number", "Property / asset number"),
            ("media_source", "Media source (user or system)"),
            ("pre_classification", "Pre-sanitization classification"),
            ("post_classification", "Post-sanitization classification"),
            ("post_destination", "Post-sanitization destination"),
            ("backup_location", "Data backup location"),
            ("notes", "Notes"),
        ):
            edit = QLineEdit()
            self.fields[key] = edit
            form.addRow(label, edit)
        return group

    # --- state --------------------------------------------------------

    def _refresh_target_mode(self):
        is_device = self.target_device.isChecked()
        self.path_edit.setVisible(not is_device)
        self.browse_btn.setVisible(not is_device)
        self.device_combo.setVisible(is_device)
        self.refresh_btn.setVisible(is_device)
        self.media_combo.setEnabled(not is_device)
        if is_device:
            self._device_changed()
        self._refresh_methods()

    def _refresh_devices(self):
        self.device_combo.clear()
        try:
            self.devices = list_devices()
        except Exception as exc:
            self.devices = []
            self.device_combo.addItem(f"Enumeration failed: {exc}", None)
            return
        if not self.devices:
            self.device_combo.addItem("No devices found", None)
            return
        for device in self.devices:
            self.device_combo.addItem(device.label(), device)

    def _device_changed(self):
        device = self.device_combo.currentData()
        # Only a device target dictates media type; for files the examiner sets
        # it, since the file may live on media other than the system disk.
        if device is None or not self.target_device.isChecked():
            return
        index = self.media_combo.findData(device.media_type)
        if index >= 0:
            self.media_combo.setCurrentIndex(index)
        self._refresh_methods()

    def _current_media(self):
        return self.media_combo.currentData() or MediaType.UNKNOWN

    def _refresh_methods(self):
        if not hasattr(self, "method_combo"):
            return
        current = self.method_combo.currentData()
        self.method_combo.clear()

        if self.target_device.isChecked():
            available = nist.methods_for(self._current_media(), platform.system())
        else:
            available = list(nist.OVERWRITE_METHODS)

        for method in available:
            self.method_combo.addItem(f"{method.category.value} - {method.label}", method)
        index = self.method_combo.findData(current)
        self.method_combo.setCurrentIndex(max(0, index))
        self._method_changed()

    def _method_changed(self):
        method = self.method_combo.currentData()
        if method is None:
            self.method_note.setText("")
            return
        lines = [f"<b>{method.reference}</b> - {method.description}"]
        for caveat in nist.caveats_for(method.key, self._current_media()):
            lines.append(f"&bull; {caveat}")
        self.method_note.setText("<br/>".join(lines))

    def _refresh_mode(self):
        if self.dry_run_box.isChecked():
            self.mode_banner.setText("DRY RUN - no data will be modified")
            self.mode_banner.setProperty("live", "false")
            self.run_btn.setText("Run Simulation")
        else:
            self.mode_banner.setText("LIVE MODE - data will be destroyed permanently")
            self.mode_banner.setProperty("live", "true")
            self.run_btn.setText("Run Sanitization")
        self.mode_banner.style().unpolish(self.mode_banner)
        self.mode_banner.style().polish(self.mode_banner)

    def _browse(self):
        if self.target_folder.isChecked():
            path = QFileDialog.getExistingDirectory(self, "Select folder to sanitize")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Select file to sanitize")
        if path:
            self.path_edit.setText(path)

    # --- execution ----------------------------------------------------

    def _build_job(self):
        method = self.method_combo.currentData()
        if method is None:
            raise ValueError("No sanitization method is available for this target.")

        dry_run = self.dry_run_box.isChecked()
        media = self._current_media()
        verification = (
            VerificationType.FULL if self.verify_full.isChecked() else VerificationType.SAMPLING
        )

        if self.target_device.isChecked():
            device = self.device_combo.currentData()
            if device is None:
                raise ValueError("Select a device.")
            return device.label(), lambda cb: wipe_engine.sanitize_device(
                device.path,
                method_key=method.key,
                dry_run=dry_run,
                verification_type=verification,
                reset_hidden_areas=self.reset_hidden_box.isChecked(),
                unfreeze=self.unfreeze_box.isChecked(),
                progress=lambda f, m: cb(f, m),
            )

        path = self.path_edit.text().strip()
        if not path:
            raise ValueError("Select a target file or folder.")

        if self.target_folder.isChecked():
            if not os.path.isdir(path):
                raise ValueError(f"Not a folder: {path}")

            def folder_job(cb):
                outcomes = wipe_engine.sanitize_folder(
                    path, method_key=method.key, dry_run=dry_run,
                    media_type=media, progress=lambda f, m: cb(f, m),
                )
                if not outcomes:
                    raise ValueError("Folder contains no files.")
                return wipe_engine.aggregate_outcomes(
                    path, outcomes, method.key, media, dry_run
                )

            return path, folder_job

        if not os.path.isfile(path):
            raise ValueError(f"Not a file: {path}")
        return path, lambda cb: wipe_engine.sanitize_file(
            path, method_key=method.key, dry_run=dry_run,
            media_type=media, progress=lambda f, m: cb(f, m),
        )

    def _confirm(self, description):
        """Type-to-confirm gate before anything is destroyed."""
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(
            self,
            "Confirm irreversible sanitization",
            f"You are about to permanently destroy data on:\n\n{description}\n\n"
            f"This cannot be undone. Type {CONFIRM_PHRASE} to proceed:",
        )
        return ok and text.strip() == CONFIRM_PHRASE

    def run_sanitization(self):
        if not key_store.keys_exist():
            QMessageBox.critical(
                self,
                "Signing key missing",
                "No signing key was found.\n\nGenerate one first:\n"
                "    python tools/generate_keys.py",
            )
            return

        try:
            description, job = self._build_job()
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot start", str(exc))
            return

        if not self.dry_run_box.isChecked() and not self._confirm(description):
            self.status.setText("Cancelled - nothing was modified.")
            return

        self.run_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.result.clear()
        self.status.setText("Working...")

        self.worker = SanitizeWorker(job)
        self.worker.progressed.connect(self._on_progress)
        self.worker.completed.connect(self._on_completed)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_progress(self, fraction, message):
        self.progress.setValue(int(max(0.0, min(1.0, fraction)) * 100))
        self.status.setText(message)

    def _on_failed(self, message):
        self.progress.setVisible(False)
        self.run_btn.setEnabled(True)
        self.status.setText("Failed.")
        self.result.setPlainText(message)
        QMessageBox.critical(self, "Sanitization failed", message)

    def _on_completed(self, outcome):
        self.progress.setVisible(False)
        self.run_btn.setEnabled(True)
        self.last_outcome = outcome

        get = lambda key: self.fields[key].text().strip()
        media = reports.MediaIdentity(
            property_number=get("property_number"),
            media_source=get("media_source"),
            pre_classification=get("pre_classification"),
            post_classification=get("post_classification"),
            post_destination=get("post_destination"),
            backup_location=get("backup_location"),
        )
        operator = reports.Operator(
            name=get("operator_name"),
            title=get("operator_title"),
            organization=get("operator_org"),
            location=get("operator_location"),
            contact=get("operator_contact"),
        )

        try:
            json_path, pdf_path, document = reports.generate_certificate(
                outcome, media=media, sanitized_by=operator, verified_by=operator,
                notes=get("notes"),
            )
            wipe_history.save_wipe_record(
                wipe_history.record_from_certificate(document, json_path, pdf_path)
            )
        except Exception as exc:
            self.status.setText("Sanitization finished but the certificate failed.")
            self.result.setPlainText(f"Certificate error: {exc}")
            return

        self.result.setPlainText(self._summary(outcome, json_path, pdf_path, document))
        if outcome.success and outcome.verified:
            self.status.setText("Sanitization verified. Certificate issued.")
        elif outcome.dry_run:
            self.status.setText("Dry run complete. No data was modified.")
        else:
            self.status.setText("Finished WITHOUT verification - review the certificate.")

    def _summary(self, outcome, json_path, pdf_path, document):
        lines = [
            f"Certificate ID : {document['certificate']['certificate_id']}",
            f"Target         : {outcome.target}",
            f"Media type     : {outcome.media_type.value}",
            f"Description    : {outcome.category.value}",
            f"Method         : {outcome.method.label}",
            f"NIST reference : {outcome.method.reference}",
            f"Result         : {'Success' if outcome.success else 'FAILED'}",
        ]
        if outcome.error:
            lines.append(f"Error          : {outcome.error}")
        if outcome.preflight:
            lines.append(f"Pre-flight     : {outcome.preflight.summary()}")
            if outcome.preflight.hidden_areas:
                lines.append(f"Hidden areas   : {outcome.preflight.hidden_areas.summary()}")
            if outcome.preflight.security:
                lines.append(f"ATA security   : {outcome.preflight.security.explain()}")
        if outcome.passes_applied:
            lines.append("Passes         : " + "; ".join(outcome.passes_applied))
        if outcome.verification:
            lines.append(f"Verification   : {outcome.verification.summary()}")
        if outcome.pre_wipe_hash:
            lines.append(f"Pre-wipe SHA256: {outcome.pre_wipe_hash}")
        lines += [
            "",
            f"JSON certificate: {json_path}",
            f"PDF certificate : {pdf_path}",
        ]
        if outcome.caveats:
            lines.append("")
            lines.append("Scope and limitations:")
            lines += [f"  - {c}" for c in outcome.caveats]
        return "\n".join(lines)
