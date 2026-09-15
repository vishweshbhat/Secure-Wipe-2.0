import os
import platform
import subprocess
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src import keys as key_store
from src import nist, reports
from src.device import is_elevated
from src.nist import MediaType

from theme import STYLESHEET


class SettingsPage(QWidget):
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

        header = QLabel("Settings")
        header.setObjectName("header")
        layout.addWidget(header)

        layout.addWidget(self._key_group())
        layout.addWidget(self._paths_group())
        layout.addWidget(self._environment_group())

        self.refresh()

    def _key_group(self):
        group = QGroupBox("Certificate signing key")
        layout = QVBoxLayout(group)

        self.key_status = QLabel()
        self.key_status.setWordWrap(True)
        self.key_status.setObjectName("status")
        layout.addWidget(self.key_status)

        row = QHBoxLayout()
        generate = QPushButton("Generate keypair")
        generate.clicked.connect(self.generate_keys)
        refresh = QPushButton("Refresh")
        refresh.setObjectName("small")
        refresh.clicked.connect(self.refresh)
        row.addWidget(generate)
        row.addWidget(refresh)
        row.addStretch()
        layout.addLayout(row)

        note = QLabel(
            "The private key signs every certificate and cannot be regenerated. "
            "Back it up and keep it secret. Replacing it makes previously issued "
            "certificates impossible to verify."
        )
        note.setObjectName("note")
        note.setWordWrap(True)
        layout.addWidget(note)
        return group

    def _paths_group(self):
        group = QGroupBox("Locations")
        layout = QVBoxLayout(group)

        self.paths_label = QLabel()
        self.paths_label.setWordWrap(True)
        self.paths_label.setObjectName("status")
        layout.addWidget(self.paths_label)

        button = QPushButton("Open certificates folder")
        button.setObjectName("small")
        button.clicked.connect(self.open_reports)
        layout.addWidget(button, alignment=Qt.AlignLeft)
        return group

    def _environment_group(self):
        group = QGroupBox("Environment and available methods")
        layout = QVBoxLayout(group)
        self.environment = QTextEdit()
        self.environment.setReadOnly(True)
        self.environment.setObjectName("result")
        self.environment.setMinimumHeight(240)
        layout.addWidget(self.environment)
        return group

    def refresh(self):
        private_path, public_path = key_store.key_paths()
        if key_store.keys_exist():
            try:
                fingerprint = key_store.fingerprint(key_store.load_public_key())
                self.key_status.setText(
                    f"Key present.\nFingerprint (SHA-256): {fingerprint}"
                )
            except Exception as exc:
                self.key_status.setText(f"Key present but unreadable: {exc}")
        else:
            self.key_status.setText(
                "No signing key found. Certificates cannot be issued until one "
                "is generated."
            )

        self.paths_label.setText(
            f"Private key  : {private_path}\n"
            f"Public key   : {public_path}\n"
            f"Certificates : {reports.REPORTS_DIR}"
        )

        system = platform.system()
        lines = [
            f"Tool            : {nist.TOOL_IDENTIFIER}",
            f"Platform        : {platform.platform()}",
            f"Python          : {sys.version.split()[0]}",
            f"Privileges      : {'elevated' if is_elevated() else 'NOT elevated'}",
        ]

        build = nist.read_build_info()
        if build:
            lines.append("")
            lines.append("Live ISO build:")
            for key in (
                "iso_version", "build_date", "git_commit",
                "distribution", "kernel", "hdparm", "nvme_cli",
            ):
                if build.get(key):
                    lines.append(f"  {key:14s}: {build[key]}")

        lines += [
            "",
            "Raw device sanitization requires Administrator (Windows) or root (Linux).",
            "",
            f"Methods available on {system}:",
        ]
        for media in (MediaType.MAGNETIC, MediaType.FLASH, MediaType.UNKNOWN):
            available = nist.methods_for(media, system)
            lines.append("")
            lines.append(f"  {media.value}:")
            for method in available:
                lines.append(f"    [{method.category.value}] {method.label}")
                lines.append(f"        {method.reference}")
            if not available:
                lines.append("    (none)")

        lines += [
            "",
            "Reference: NIST SP 800-88 Rev. 1, Guidelines for Media Sanitization.",
            "  Section 2.5  - Clear, Purge and Destroy",
            "  Section 4.7  - Verification methods",
            "  Section 4.8  - Certificate of sanitization contents",
            "  Appendix A   - Minimum sanitization recommendations by media type",
        ]
        self.environment.setPlainText("\n".join(lines))

    def generate_keys(self):
        if key_store.keys_exist():
            reply = QMessageBox.warning(
                self,
                "Key already exists",
                "A signing key already exists.\n\nReplacing it will make every "
                "certificate previously issued by this installation impossible "
                "to verify.\n\nReplace it?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        try:
            _private, _public, fingerprint = key_store.generate_keypair(force=True)
        except Exception as exc:
            QMessageBox.critical(self, "Key generation failed", str(exc))
            return

        QMessageBox.information(
            self,
            "Keypair generated",
            f"New signing key created.\n\nFingerprint:\n{fingerprint}\n\n"
            "Back up the private key now.",
        )
        self.refresh()

    def open_reports(self):
        path = reports.REPORTS_DIR
        os.makedirs(path, exist_ok=True)
        if platform.system() == "Windows":
            os.startfile(path)
        elif platform.system() == "Darwin":
            subprocess.run(["open", path])
        else:
            subprocess.run(["xdg-open", path])
