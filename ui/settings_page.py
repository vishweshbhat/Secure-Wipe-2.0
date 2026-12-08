import os
import platform
import sys

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMessageBox, QPushButton, QVBoxLayout, QWidget

from src import keys as key_store
from src import nist, reports
from src.device import is_elevated
from src.nist import MediaType

import theme
from widgets import (
    Card,
    KeyValueList,
    Notice,
    PageHeader,
    PassphraseDialog,
    chip,
    divider,
    ensure_key_unlocked,
    label,
    scroll_area,
)

CATEGORY_TONES = {"Clear": "info", "Purge": "purge", "Destroy": "danger"}


def _open_folder(path):
    os.makedirs(path, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


class SettingsPage(QWidget):
    keys_changed = Signal()

    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(22)
        root.addWidget(PageHeader(
            "Settings",
            "Signing key, file locations, and what this machine can do.",
        ))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(18)

        row = QHBoxLayout()
        row.setSpacing(18)
        row.addWidget(self._key_card(), 1)
        row.addWidget(self._environment_card(), 1)
        layout.addLayout(row)
        layout.addWidget(self._paths_card())
        layout.addWidget(self._methods_card())
        layout.addStretch()
        root.addWidget(scroll_area(body), 1)

        self.refresh()

    def _key_card(self):
        card = Card(
            "Certificate signing key",
            "Every certificate is signed with RSA-PSS. Distribute the public key "
            "to anyone who needs to check your certificates.",
            icon="key",
        )
        self.key_notice = Notice()
        card.add(self.key_notice)
        self.key_rows = KeyValueList(key_width=90)
        card.add(self.key_rows)
        buttons = QHBoxLayout()
        self.lock_btn = QPushButton()
        self.lock_btn.setObjectName("primary")
        self.lock_btn.setIcon(theme.icon("lock", theme.ON_ACCENT, 16))
        self.lock_btn.clicked.connect(self._toggle_lock)
        self.generate_btn = QPushButton("Generate keypair")
        self.generate_btn.setIcon(theme.icon("key", theme.TEXT, 16))
        self.generate_btn.clicked.connect(self.generate_keys)
        open_keys = QPushButton("Open keys folder")
        open_keys.setIcon(theme.icon("folder", theme.TEXT, 15))
        open_keys.clicked.connect(lambda: _open_folder(key_store.DEFAULT_KEY_DIR))
        buttons.addWidget(self.lock_btn)
        buttons.addWidget(self.generate_btn)
        buttons.addWidget(open_keys)
        buttons.addStretch()
        card.add(buttons)
        card.add(label(
            "The private key cannot be regenerated. Back it up off this machine. "
            "Replacing it makes every certificate already issued unverifiable.",
            "muted", wrap=True,
        ))
        card.body.addStretch()
        return card

    def _environment_card(self):
        card = Card("Environment", "What this process can reach right now.", icon="terminal")
        self.environment = KeyValueList(key_width=100)
        card.add(self.environment)
        self.environment_notice = Notice()
        card.add(self.environment_notice)
        card.body.addStretch()
        return card

    def _paths_card(self):
        card = Card("Locations", "Both folders are git-ignored: they name real media and people.", icon="folder")
        private_path, public_path = key_store.key_paths()
        for name, path, folder in (
            ("Private key", private_path, os.path.dirname(private_path)),
            ("Public key", public_path, os.path.dirname(public_path)),
            ("Certificates", reports.REPORTS_DIR, reports.REPORTS_DIR),
        ):
            row = QHBoxLayout()
            title = label(name, "kvKey")
            title.setFixedWidth(100)
            row.addWidget(title)
            row.addWidget(label(path, "mono", selectable=True), 1)
            button = QPushButton("Open")
            button.setObjectName("ghost")
            button.setIcon(theme.icon("external", theme.MUTED, 14))
            button.clicked.connect(lambda _checked=False, f=folder: _open_folder(f))
            row.addWidget(button)
            card.add(row)
        return card

    def _methods_card(self):
        system = platform.system()
        card = Card(
            f"Methods available on {system}",
            "Filtered by media type. Drive-level Purge commands are Linux-only.",
            icon="shield-check",
        )
        for media in (MediaType.MAGNETIC, MediaType.FLASH, MediaType.UNKNOWN):
            card.add(label(media.value, "groupLabel"))
            for method in nist.methods_for(media, system):
                row = QHBoxLayout()
                row.setSpacing(10)
                tag = chip(method.category.value.upper(), CATEGORY_TONES[method.category.value])
                tag.setFixedWidth(62)
                tag.setAlignment(Qt.AlignCenter)
                row.addWidget(tag)
                row.addWidget(label(method.label, "kvValue"), 1)
                row.addWidget(label(method.reference, "muted"))
                card.add(row)
        if system != "Linux":
            card.add(divider())
            card.add(Notice(
                "ATA Secure Erase, ATA/NVMe Sanitize and Cryptographic Erase need "
                "Linux with hdparm and nvme-cli. Boot the ByteShift live ISO to use them.",
                "info",
            ))
        return card

    def refresh(self):
        self.lock_btn.setVisible(False)
        if key_store.keys_exist():
            private_path = key_store.key_paths()[0]
            try:
                fingerprint = key_store.fingerprint(key_store.load_public_key())
                protected = key_store.is_protected(private_path)
            except Exception as exc:
                self.key_notice.set(f"<b>Key present but unreadable:</b> {exc}", "danger")
                self.key_rows.set_rows([])
                return
            groups = fingerprint.split(":")
            half = len(groups) // 2
            rows = [("Fingerprint", ":".join(groups[:half]) + ":\n" + ":".join(groups[half:]), {"mono": True})]
            if not protected:
                rows.append(("Protection", "NONE", {"tone": "danger"}))
                self.key_notice.set(
                    "<b>The private key is not passphrase-protected.</b> Anyone who copies "
                    f"{os.path.basename(private_path)} can sign certificates in your name. "
                    "Replace it with a protected key before casework.",
                    "danger",
                )
            elif key_store.is_unlocked():
                rows.append(("Protection", "PASSPHRASE  ·  UNLOCKED", {"tone": "success"}))
                self.key_notice.set(
                    "<b>Unlocked for this session.</b> Lock it when you step away; the "
                    "passphrase will be asked again before the next job.",
                    "success",
                )
                self.lock_btn.setText("Lock now")
                self.lock_btn.setVisible(True)
            else:
                rows.append(("Protection", "PASSPHRASE  ·  LOCKED", {"tone": "accent"}))
                self.key_notice.set(
                    "<b>Protected and locked.</b> A copied key file is useless without the "
                    "passphrase. You will be asked for it before the next job.",
                    "info",
                )
                self.lock_btn.setText("Unlock")
                self.lock_btn.setVisible(True)
            rows.append(("Algorithm", f"RSA-PSS / SHA-256, {key_store.KDF_ROUNDS:,} KDF rounds" if protected else "RSA-PSS / SHA-256"))
            self.key_rows.set_rows(rows)
            self.generate_btn.setText("Replace keypair")
        else:
            self.key_notice.set(
                "<b>No signing key.</b> Certificates cannot be issued until you generate one.",
                "danger",
            )
            self.key_rows.set_rows([])
            self.generate_btn.setText("Generate keypair")

        elevated = is_elevated()
        build = nist.read_build_info()
        rows = [
            ("Tool", nist.TOOL_IDENTIFIER),
            ("Platform", platform.platform()),
            ("Python", sys.version.split()[0]),
            ("Privileges", "ADMINISTRATOR" if elevated else "STANDARD USER", {"tone": "success" if elevated else "warning"}),
            ("Live ISO", build.get("iso_version", "yes") if build else "No"),
        ]
        self.environment.set_rows(rows)
        if elevated:
            self.environment_notice.set("Raw drive access is available.", "success")
        else:
            self.environment_notice.set(
                "Files and folders work as-is. For whole drives, start ByteShift from "
                "an <b>Administrator</b> terminal (Windows) or with <b>sudo</b> (Linux).",
                "warning",
            )

    def generate_keys(self):
        if key_store.keys_exist():
            reply = QMessageBox.warning(
                self,
                "Key already exists",
                "A signing key already exists.\n\nReplacing it will make every "
                "certificate previously issued by this installation impossible to "
                "verify.\n\nReplace it?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        dialog = PassphraseDialog(
            self,
            "Protect the new key",
            "Choose a passphrase for the private key. Without it, a copied key file "
            "cannot sign anything. <b>It cannot be recovered if forgotten.</b>",
            confirm=True,
            min_length=key_store.MIN_PASSPHRASE_LENGTH,
        )
        if dialog.exec() != PassphraseDialog.Accepted:
            return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            _private, _public, fingerprint = key_store.generate_keypair(
                force=True, passphrase=dialog.passphrase()
            )
            key_store.unlock(dialog.passphrase())
        except Exception as exc:
            QMessageBox.critical(self, "Key generation failed", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()

        QMessageBox.information(
            self,
            "Keypair generated",
            f"New protected signing key created.\n\nFingerprint:\n{fingerprint}\n\n"
            "Back up the keys folder off this machine now.",
        )
        self._changed()

    def _toggle_lock(self):
        if key_store.is_unlocked():
            key_store.lock()
        else:
            ensure_key_unlocked(self)
        self._changed()

    def _changed(self):
        self.refresh()
        self.keys_changed.emit()
