import os
import platform
import time
from collections import deque

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src import keys as key_store
from src import nist, reports, wipe_engine, wipe_history
from src.device import SafetyError, dismount_volumes, is_elevated, list_devices
from src.nist import Category, MediaType, VerificationType

import theme
from widgets import (
    Card,
    ConfirmDialog,
    KeyValueList,
    Notice,
    PageHeader,
    SegmentedControl,
    Tile,
    TileGroup,
    VerdictBanner,
    Worker,
    chip,
    divider,
    ensure_key_unlocked,
    keep_system_awake,
    label,
    repolish,
    scroll_area,
)

CONFIRM_PHRASE = "ERASE"
IS_LINUX = platform.system() == "Linux"

OPERATOR_FIELDS = (
    ("operator_name", "Operator name"),
    ("operator_title", "Position / title"),
    ("operator_org", "Organization"),
    ("operator_location", "Location"),
    ("operator_contact", "Phone / contact"),
)
MEDIA_FIELDS = (
    ("property_number", "Property / asset number"),
    ("media_source", "Media source (user or system)"),
    ("pre_classification", "Pre-sanitization classification"),
    ("post_classification", "Post-sanitization classification"),
    ("post_destination", "Post-sanitization destination"),
    ("backup_location", "Data backup location"),
)
CATEGORY_TONES = {Category.CLEAR: "info", Category.PURGE: "purge", Category.DESTROY: "danger"}
MEDIA_TONES = {
    MediaType.FLASH: "info",
    MediaType.MAGNETIC: "neutral",
    MediaType.HYBRID: "purge",
    MediaType.UNKNOWN: "warning",
}


def _duration(seconds):
    seconds = int(max(0, seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _blocked_reason(device):
    if device.is_system is None or device.is_boot is None:
        return "Cannot confirm whether this disk runs the OS, so it is refused."
    if device.is_system or device.is_boot:
        return "Runs this computer's operating system. Boot the ByteShift live ISO to wipe it."
    if device.hosts_tool or device.is_live_media:
        return "Holds this ByteShift installation, so it cannot be its own target."
    return ""


class HomePage(QWidget):
    def __init__(self, prefetched=None):
        super().__init__()
        # (devices, error) from a scan already run at start-up; used once.
        self._prefetched = prefetched
        self.worker = None
        self.last_outcome = None
        self.last_pdf = None
        self.devices = []
        self.settings = QSettings()

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(22)

        self.mode = SegmentedControl([("Simulation", "accent"), ("Live wipe", "danger")])
        self.mode.changed.connect(self._refresh_mode)
        root.addWidget(PageHeader(
            "Sanitize media",
            f"Wipe, verify and certify files, folders and drives to {nist.STANDARD}.",
            trailing=self.mode,
        ))

        columns = QHBoxLayout()
        columns.setSpacing(22)
        root.addLayout(columns, 1)

        body = QWidget()
        self.form = QVBoxLayout(body)
        self.form.setContentsMargins(0, 0, 10, 0)
        self.form.setSpacing(18)
        self.form.addWidget(self._target_card())
        self.form.addWidget(self._method_card())
        self.form.addWidget(self._certificate_card())
        self.form.addStretch()
        self.form_area = scroll_area(body)
        columns.addWidget(self.form_area, 1)
        columns.addWidget(self._summary_panel())

        self.target_group.select("device" if self._has_wipeable_device() else "file")
        self._refresh_mode(0)

    # --- step 1: target ----------------------------------------------------

    def _target_card(self):
        card = Card(
            "Choose what to sanitize",
            "A single file, everything in a folder, or an entire drive such as a "
            "pen drive, HDD or SSD.",
            step=1,
        )

        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.target_group = TileGroup()
        for key, title, caption, icon_name in (
            ("file", "File", "One file, overwritten then deleted", "file"),
            ("folder", "Folder", "Every file inside, recursively", "folder"),
            ("device", "Whole drive", "Pen drive, HDD or SSD", "drive"),
        ):
            tiles.addWidget(self.target_group.add(Tile(title, caption, icon_name), key))
        self.target_group.changed.connect(self._refresh_target_mode)
        card.add(tiles)

        self.path_box = QWidget()
        path_layout = QVBoxLayout(self.path_box)
        path_layout.setContentsMargins(0, 4, 0, 0)
        path_layout.setSpacing(6)
        self.path_title = label("FILE", "fieldLabel")
        path_layout.addWidget(self.path_title)
        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Select a file to sanitize")
        self.path_edit.textChanged.connect(self._update_summary)
        browse = QPushButton("Browse")
        browse.setIcon(theme.icon("folder", theme.TEXT, 16))
        browse.clicked.connect(self._browse)
        row.addWidget(self.path_edit, 1)
        row.addWidget(browse)
        path_layout.addLayout(row)
        card.add(self.path_box)

        self.device_box = QWidget()
        device_layout = QVBoxLayout(self.device_box)
        device_layout.setContentsMargins(0, 4, 0, 0)
        device_layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("ATTACHED DRIVES", "fieldLabel"))
        head.addStretch()
        refresh = QPushButton("Rescan")
        refresh.setObjectName("ghost")
        refresh.setIcon(theme.icon("refresh", theme.MUTED, 15))
        refresh.setCursor(Qt.PointingHandCursor)
        refresh.clicked.connect(lambda: self._refresh_devices(keep=self._current_device()))
        head.addWidget(refresh)
        device_layout.addLayout(head)
        self.device_list = QVBoxLayout()
        self.device_list.setSpacing(8)
        device_layout.addLayout(self.device_list)
        self.device_group = TileGroup()
        self.device_group.changed.connect(self._device_changed)

        self.device_notice = Notice()
        device_layout.addWidget(self.device_notice)
        actions = QHBoxLayout()
        self.dismount_btn = QPushButton("Dismount volumes")
        self.dismount_btn.setIcon(theme.icon("eject", theme.TEXT, 15))
        self.dismount_btn.clicked.connect(self._dismount)
        actions.addWidget(self.dismount_btn)
        actions.addStretch()
        device_layout.addLayout(actions)
        card.add(self.device_box)

        media = QHBoxLayout()
        media.setSpacing(14)
        media_column = QVBoxLayout()
        media_column.setSpacing(6)
        media_column.addWidget(label("MEDIA TYPE", "fieldLabel"))
        self.media_combo = QComboBox()
        self.media_combo.setMinimumWidth(190)
        for item in MediaType:
            self.media_combo.addItem(item.value, item)
        self.media_combo.setCurrentIndex(self.media_combo.findData(MediaType.UNKNOWN))
        self.media_combo.currentIndexChanged.connect(self._refresh_methods)
        media_column.addWidget(self.media_combo)
        media.addLayout(media_column)
        self.media_hint = label("", "muted", wrap=True)
        media.addWidget(self.media_hint, 1, Qt.AlignBottom)
        card.add(media)

        self._refresh_devices()
        return card

    def _has_wipeable_device(self):
        return any(not _blocked_reason(d) for d in self.devices)

    def _current_target(self):
        return self.target_group.current() or "file"

    def _current_device(self):
        return self.device_group.current() if self._current_target() == "device" else None

    def _refresh_target_mode(self, _value=None):
        target = self._current_target()
        is_device = target == "device"
        self.path_box.setVisible(not is_device)
        self.device_box.setVisible(is_device)
        self.path_title.setText("FOLDER" if target == "folder" else "FILE")
        self.path_edit.setPlaceholderText(
            "Select a folder to sanitize" if target == "folder" else "Select a file to sanitize"
        )
        self.verify_box.setVisible(is_device)
        self.file_verify_note.setVisible(not is_device)
        self.drive_options.setVisible(is_device)
        if is_device:
            self._device_changed()
        else:
            self.media_combo.setEnabled(True)
            self.media_hint.setText(
                "Set the media the file lives on. It decides which NIST caveats "
                "are printed on the certificate."
            )
            self._refresh_methods()

    def _refresh_devices(self, keep=None):
        self._caps_cache = {}  # re-probe capabilities after a rescan
        self.device_group.clear()
        while self.device_list.count():
            item = self.device_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        try:
            if self._prefetched is not None:
                devices, error = self._prefetched
                self._prefetched = None
                if error is not None:
                    raise error
                self.devices = devices
            else:
                self.devices = list_devices()
        except Exception as exc:
            self.devices = []
            self.device_list.addWidget(Notice(f"Could not list drives: {exc}", "danger"))
        if not self.devices and self.device_list.count() == 0:
            self.device_list.addWidget(Notice("No drives found. Connect one and press Rescan.", "info"))

        for device in sorted(self.devices, key=lambda d: (bool(_blocked_reason(d)), not d.removable)):
            reason = _blocked_reason(device)
            chips = [chip(device.media_type.value.upper(), MEDIA_TONES[device.media_type])]
            if device.bus:
                chips.append(chip(device.bus.upper(), "neutral"))
            if device.is_system or device.is_boot:
                chips.append(chip("SYSTEM", "danger"))
            if device.hosts_tool or device.is_live_media:
                chips.append(chip("BOOT MEDIA", "danger"))
            elif device.mountpoints:
                chips.append(chip("MOUNTED " + " ".join(device.mountpoints), "warning"))
            caption = f"{device.path}   ·   {device.size_human}"
            if device.serial:
                caption += f"   ·   S/N {device.serial}"
            if reason:
                caption += f"\n{reason}"
            tile = Tile(
                device.model or device.name,
                caption,
                "usb" if device.removable else "drive",
                chips,
            )
            tile.setToolTip(reason or device.label())
            if reason:
                tile.setEnabled(False)
            self.device_list.addWidget(self.device_group.add(tile, device))

        wanted = None
        if keep is not None:
            wanted = next((d for d in self.devices if d.path == keep.path), None)
        if wanted is None or _blocked_reason(wanted):
            wanted = next((d for d in self.devices if not _blocked_reason(d)), None)
        if wanted is not None:
            self.device_group.select(wanted, notify=False)
        if hasattr(self, "verify_box") and self._current_target() == "device":
            self._device_changed()

    def _device_changed(self, _value=None):
        device = self.device_group.current()
        if device is None:
            self.device_notice.set(
                "No drive can be selected. The system disk is protected; connect "
                "the drive you want to wipe and press Rescan.",
                "info",
            )
            self.dismount_btn.setVisible(False)
            self.media_combo.setEnabled(False)
            self.media_hint.setText("")
            self._refresh_methods()
            return

        detected = device.media_type is not MediaType.UNKNOWN
        self.media_combo.blockSignals(True)
        self.media_combo.setCurrentIndex(self.media_combo.findData(device.media_type))
        self.media_combo.blockSignals(False)
        # Detection is authoritative when the drive reports it; USB bridges
        # hide it, so the operator must state what is in the enclosure.
        self.media_combo.setEnabled(not detected)
        if detected:
            self.media_hint.setText(f"Detected from the drive: {device.media_type.value}.")
        else:
            self.media_hint.setText(
                "Not reported by the drive. Pen drives and memory cards are "
                "Flash Memory; a USB hard-disk enclosure is Magnetic."
            )

        messages, tone = [], "success"
        if device.mountpoints:
            messages.append(
                f"<b>{', '.join(device.mountpoints)} is mounted.</b> A drive must be "
                "dismounted before a live wipe. Dismounting erases nothing; unplug "
                "and reconnect the drive to get it back."
            )
            tone = "warning"
        elif device.mountpoints is None:
            messages.append("Could not determine what is mounted on this drive, so it will be refused.")
            tone = "danger"
        if not is_elevated():
            messages.append(
                "Whole-drive work needs <b>Administrator</b> rights. Close ByteShift "
                "and start it from an Administrator terminal."
            )
            tone = "warning" if tone == "success" else tone
        if not messages:
            messages.append("Ready. No mounted volumes, and the process has the rights it needs.")
        self.device_notice.set("<br><br>".join(messages), tone)
        self.dismount_btn.setVisible(bool(device.mountpoints))
        self._refresh_methods()

    def _dismount(self):
        device = self.device_group.current()
        if device is None or not device.mountpoints:
            return
        points = ", ".join(device.mountpoints)
        reply = QMessageBox.question(
            self,
            "Dismount volumes",
            f"Dismount {points} on {device.model or device.path}?\n\n"
            "No data is erased. Close any open files on the drive first. "
            "Unplug and reconnect the drive to mount it again.",
        )
        if reply != QMessageBox.Yes:
            return
        try:
            done = dismount_volumes(device)
        except (SafetyError, RuntimeError, OSError) as exc:
            QMessageBox.critical(self, "Could not dismount", str(exc))
            return
        self._refresh_devices(keep=device)
        self.status_label.setText(f"Dismounted {', '.join(done) or 'nothing'}.")

    def _current_media(self):
        return self.media_combo.currentData() or MediaType.UNKNOWN

    def _browse(self):
        if self._current_target() == "folder":
            path = QFileDialog.getExistingDirectory(self, "Select folder to sanitize")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Select file to sanitize")
        if path:
            self.path_edit.setText(os.path.normpath(path))

    # --- step 2: method ----------------------------------------------------

    def _method_card(self):
        card = Card(
            "Method and verification",
            "Only methods valid for this media type on this platform are offered.",
            step=2,
        )
        self.method_list = QVBoxLayout()
        self.method_list.setSpacing(8)
        card.add(self.method_list)
        self.method_group = TileGroup()
        self.method_group.changed.connect(self._method_changed)
        self.method_notice = Notice()
        card.add(self.method_notice)

        self.verify_box = QWidget()
        verify_layout = QVBoxLayout(self.verify_box)
        verify_layout.setContentsMargins(0, 4, 0, 0)
        verify_layout.setSpacing(6)
        verify_layout.addWidget(label("VERIFICATION", "fieldLabel"))
        row = QHBoxLayout()
        self.verify_mode = SegmentedControl([
            ("Full: read every byte", "accent"),
            ("Sampling: NIST 4.7.3, 10%+", "accent"),
        ])
        self.verify_mode.changed.connect(self._update_summary)
        row.addWidget(self.verify_mode)
        row.addStretch()
        verify_layout.addLayout(row)
        card.add(self.verify_box)

        self.file_verify_note = label(
            "Files are always verified in full: every byte is read back before the "
            "file is deleted.",
            "muted", wrap=True,
        )
        card.add(self.file_verify_note)

        self.drive_options = QWidget()
        options = QVBoxLayout(self.drive_options)
        options.setContentsMargins(0, 4, 0, 0)
        options.setSpacing(8)
        self.reset_hidden_box = QCheckBox("Reset hidden areas (HPA/DCO) to native capacity first")
        self.reset_hidden_box.setToolTip(
            "Table A-5 Notes: a Host Protected Area or Device Configuration Overlay "
            "hides part of the media from both the wipe and the verification."
        )
        self.unfreeze_box = QCheckBox("Attempt to unfreeze a frozen drive (suspend to RAM)")
        self.unfreeze_box.setToolTip(
            "Most firmware issues SECURITY FREEZE LOCK at power-on. Suspending to "
            "RAM usually clears it."
        )
        if IS_LINUX:
            options.addWidget(self.reset_hidden_box)
            options.addWidget(self.unfreeze_box)
        else:
            options.addWidget(label(
                "Hidden-area (HPA/DCO) reset, freeze-lock checks and drive-level "
                "Purge commands need Linux. Boot the ByteShift live ISO for those.",
                "muted", wrap=True,
            ))
        card.add(self.drive_options)
        return card

    def _capabilities_for(self, device):
        cache = self.__dict__.setdefault("_caps_cache", {})
        if device.path not in cache:
            cache[device.path] = wipe_engine.probe_drive_capabilities(device)
        return cache[device.path]

    def _refresh_methods(self, _value=None):
        if not hasattr(self, "method_group"):
            return
        previous = self.method_group.current()
        self.method_group.clear()
        self._auto_recommendation = None

        if self._current_target() == "device":
            device = self.device_group.current()
            bus = device.bus if device else None
            available = nist.methods_for(self._current_media(), platform.system(), bus=bus)
            # Auto only where a drive-level Purge is reachable: Linux, on a bus
            # that passes ATA/NVMe commands through (not a USB bridge).
            if IS_LINUX and device is not None and nist.bus_transport(device.bus) is not None:
                rec = wipe_engine.recommend_purge_method(
                    device, self._capabilities_for(device), self._current_media()
                )
                self._auto_recommendation = rec
                if rec.ok:
                    caption = f"Resolves to {nist.METHODS[rec.method_key].label}"
                else:
                    caption = "No drive-level Purge available for this drive"
                tile = Tile("Auto - strongest Purge", caption, chips=[chip("AUTO", "purge")], compact=True)
                tile.setEnabled(rec.ok)
                self.method_list.addWidget(self.method_group.add(tile, nist.AUTO_PURGE))
        else:
            available = list(nist.OVERWRITE_METHODS)

        for method in available:
            chips = [chip(method.category.value.upper(), CATEGORY_TONES[method.category])]
            if method.passes:
                chips.append(chip(f"{method.passes} PASS{'ES' if method.passes > 1 else ''}", "neutral"))
            tile = Tile(method.label, method.reference, chips=chips, compact=True)
            self.method_list.addWidget(self.method_group.add(tile, method))

        auto_ok = self._auto_recommendation is not None and self._auto_recommendation.ok
        selectable = ([nist.AUTO_PURGE] if auto_ok else []) + available
        if selectable:
            self.method_group.select(previous if previous in selectable else selectable[0])
        else:
            self.method_notice.set("No method is available for this target on this platform.", "danger")
            self._update_summary()

    def _method_changed(self, _value=None):
        method = self.method_group.current()
        if method is None:
            return
        if method is nist.AUTO_PURGE:
            rec = getattr(self, "_auto_recommendation", None)
            if rec and rec.ok:
                resolved = nist.METHODS[rec.method_key]
                lines = [f"<b>Auto &rarr; {resolved.label}</b> ({resolved.reference})", rec.rationale]
                caveats = rec.caveats
            else:
                lines = ["<b>Auto - strongest Purge</b>", rec.reason_unavailable if rec else "Not resolved."]
                caveats = []
            if caveats:
                lines.append("<br>".join(f"&bull; {c}" for c in caveats))
            self.method_notice.set(
                "<br><br>".join(lines),
                "info" if (rec and rec.ok and not caveats) else "warning",
            )
            self._update_summary()
            return
        lines = [f"<b>{method.reference}</b><br>{method.description}"]
        caveats = nist.caveats_for(method.key, self._current_media())
        if caveats:
            lines.append("<br>".join(f"&bull; {c}" for c in caveats))
        self.method_notice.set("<br><br>".join(lines), "warning" if caveats else "info")
        self._update_summary()

    # --- step 3: certificate ------------------------------------------------

    def _certificate_card(self):
        self.cert_toggle = QPushButton()
        self.cert_toggle.setObjectName("ghost")
        self.cert_toggle.setCursor(Qt.PointingHandCursor)
        self.cert_toggle.clicked.connect(lambda: self._show_certificate_fields(not self.cert_box.isVisible()))
        card = Card(
            "Certificate details",
            "Recorded on the signed certificate (NIST SP 800-88 Section 4.8). Blank "
            "fields print as a dash.",
            step=3,
            trailing=self.cert_toggle,
        )
        self.cert_summary = label("", "muted", wrap=True)
        card.add(self.cert_summary)
        self.cert_box = QWidget()
        box = QVBoxLayout(self.cert_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        card.add(self.cert_box)

        self.fields = {}
        for title, fields in (("Operator", OPERATOR_FIELDS), ("Media", MEDIA_FIELDS)):
            box.addWidget(label(title, "groupLabel"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(12)
            for index, (key, caption) in enumerate(fields):
                cell = QVBoxLayout()
                cell.setSpacing(6)
                cell.addWidget(label(caption.upper(), "fieldLabel"))
                edit = QLineEdit()
                self.fields[key] = edit
                cell.addWidget(edit)
                grid.addLayout(cell, index // 2, index % 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            box.addLayout(grid)

        notes = QVBoxLayout()
        notes.setSpacing(6)
        notes.addWidget(label("NOTES", "fieldLabel"))
        self.fields["notes"] = QLineEdit()
        notes.addWidget(self.fields["notes"])
        box.addLayout(notes)

        self.remember_box = QCheckBox("Remember operator details on this computer")
        self.remember_box.setChecked(self.settings.value("remember_operator", True, type=bool))
        box.addWidget(self.remember_box)
        if self.remember_box.isChecked():
            for key, _caption in OPERATOR_FIELDS:
                self.fields[key].setText(self.settings.value(f"operator/{key}", "", type=str))
        for edit in self.fields.values():
            edit.textChanged.connect(self._update_certificate_summary)
        self._show_certificate_fields(not self.fields["operator_name"].text().strip())
        return card

    def _show_certificate_fields(self, visible):
        self.cert_box.setVisible(visible)
        self.cert_summary.setVisible(not visible)
        self.cert_toggle.setText("Hide" if visible else "Edit")
        self._update_certificate_summary()

    def _update_certificate_summary(self):
        get = lambda key: self.fields[key].text().strip()
        parts = [p for p in (get("operator_name"), get("operator_title"), get("operator_org")) if p]
        text = "Operator: " + (", ".join(parts) if parts else "not set")
        if get("property_number"):
            text += f"   ·   Asset {get('property_number')}"
        if get("media_source"):
            text += f"   ·   Source {get('media_source')}"
        self.cert_summary.setText(text)

    def _save_operator(self):
        remember = self.remember_box.isChecked()
        self.settings.setValue("remember_operator", remember)
        for key, _caption in OPERATOR_FIELDS:
            self.settings.setValue(f"operator/{key}", self.fields[key].text().strip() if remember else "")

    # --- summary panel ------------------------------------------------------

    def _summary_panel(self):
        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(380)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(16)

        layout.addWidget(label("Job summary", "cardTitle"))
        self.summary = KeyValueList(key_width=92)
        layout.addWidget(self.summary)
        layout.addWidget(divider())

        self.mode_notice = Notice()
        layout.addWidget(self.mode_notice)

        self.run_btn = QPushButton()
        self.run_btn.setObjectName("run")
        self.run_btn.setCursor(Qt.PointingHandCursor)
        self.run_btn.clicked.connect(self.run_sanitization)
        layout.addWidget(self.run_btn)

        self.progress_box = QWidget()
        progress_layout = QVBoxLayout(self.progress_box)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        progress_layout.setSpacing(8)
        row = QHBoxLayout()
        self.status_label = label("Ready.", "muted", wrap=True)
        self.percent_label = label("", "kvValue")
        row.addWidget(self.status_label, 1)
        row.addWidget(self.percent_label, 0, Qt.AlignTop)
        progress_layout.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        progress_layout.addWidget(self.progress)
        self.timing_label = label("", "faint")
        self.timing_label.setVisible(False)
        progress_layout.addWidget(self.timing_label)
        layout.addWidget(self.progress_box)

        self.result_box = QWidget()
        result_layout = QVBoxLayout(self.result_box)
        result_layout.setContentsMargins(0, 4, 0, 0)
        result_layout.setSpacing(12)
        self.verdict = VerdictBanner()
        result_layout.addWidget(self.verdict)
        self.result_rows = KeyValueList(key_width=92)
        result_layout.addWidget(self.result_rows)
        buttons = QHBoxLayout()
        self.open_pdf_btn = QPushButton("Open certificate")
        self.open_pdf_btn.setIcon(theme.icon("file-text", theme.TEXT, 15))
        self.open_pdf_btn.clicked.connect(self._open_pdf)
        open_folder = QPushButton("Folder")
        open_folder.setIcon(theme.icon("folder", theme.TEXT, 15))
        open_folder.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(reports.REPORTS_DIR))
        )
        buttons.addWidget(self.open_pdf_btn, 1)
        buttons.addWidget(open_folder)
        result_layout.addLayout(buttons)
        self.details_toggle = QPushButton("Show technical details")
        self.details_toggle.setObjectName("ghost")
        self.details_toggle.setIcon(theme.icon("terminal", theme.MUTED, 15))
        self.details_toggle.clicked.connect(self._toggle_details)
        result_layout.addWidget(self.details_toggle, 0, Qt.AlignLeft)
        self.details = QPlainTextEdit()
        self.details.setObjectName("details")
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(240)
        self.details.setVisible(False)
        result_layout.addWidget(self.details)
        self.result_box.setVisible(False)
        layout.addWidget(self.result_box)
        layout.addStretch()

        outer.addWidget(scroll_area(body, transparent=True))
        return panel

    def _toggle_details(self):
        visible = not self.details.isVisible()
        self.details.setVisible(visible)
        self.details_toggle.setText("Hide technical details" if visible else "Show technical details")

    def _open_pdf(self):
        if self.last_pdf and os.path.exists(self.last_pdf):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_pdf))

    def _is_dry_run(self):
        return self.mode.index() == 0

    def _refresh_mode(self, _index=None):
        if self._is_dry_run():
            self.run_btn.setText("  Run simulation")
            self.run_btn.setIcon(theme.icon("play", theme.ON_ACCENT, 16))
            self.run_btn.setProperty("tone", "accent")
            self.progress.setProperty("tone", "accent")
            self.mode_notice.set(
                "<b>Simulation.</b> Every safety check runs, nothing is written, "
                "and the certificate is marked as a simulation.",
                "info",
            )
        else:
            self.run_btn.setText("  Erase permanently")
            self.run_btn.setIcon(theme.icon("flame", "white", 16))
            self.run_btn.setProperty("tone", "danger")
            self.progress.setProperty("tone", "danger")
            self.mode_notice.set(
                f"<b>Live mode.</b> The target will be destroyed permanently. You "
                f"will be asked to type {CONFIRM_PHRASE} first.",
                "danger",
            )
        repolish(self.run_btn)
        repolish(self.progress)
        self._update_summary()

    def _update_summary(self, _value=None):
        if not hasattr(self, "summary"):
            return
        target = self._current_target()
        method = self.method_group.current() if hasattr(self, "method_group") else None
        if target == "device":
            device = self.device_group.current()
            target_text = f"{device.model or device.name}\n{device.path}" if device else "No drive selected"
            verification = (
                VerificationType.FULL if self.verify_mode.index() == 0 else VerificationType.SAMPLING
            ).value
        else:
            target_text = self.path_edit.text().strip() or f"No {target} selected"
            verification = VerificationType.FULL.value

        method_label = method.label if method else "-"
        method_category = method.category if method else None
        auto_ok = False
        if method is nist.AUTO_PURGE:
            rec = getattr(self, "_auto_recommendation", None)
            auto_ok = bool(rec and rec.ok)
            if auto_ok:
                resolved = nist.METHODS[rec.method_key]
                method_label = f"Auto → {resolved.label}"
                method_category = resolved.category
            else:
                method_label = "Auto (no Purge available)"
                method_category = None

        rows = [
            ("Target", target_text),
            ("Media", self._current_media().value),
            ("Method", method_label),
        ]
        if method_category is not None:
            rows.append(("Category", method_category.value.upper(), {"tone": CATEGORY_TONES[method_category]}))
        rows.append(("Verification", verification))
        rows.append((
            "Mode",
            "SIMULATION" if self._is_dry_run() else "LIVE WIPE",
            {"tone": "accent" if self._is_dry_run() else "danger"},
        ))
        self.summary.set_rows(rows)
        if self.worker is None:
            usable = method is not None and (method is not nist.AUTO_PURGE or auto_ok)
            self.run_btn.setEnabled(usable)

    # --- execution ----------------------------------------------------------

    def _build_job(self):
        method = self.method_group.current()
        if method is None:
            raise ValueError("No sanitization method is available for this target.")

        dry_run = self._is_dry_run()
        media = self._current_media()

        if self._current_target() == "device":
            device = self.device_group.current()
            if device is None:
                raise ValueError("Select a drive.")
            verification = (
                VerificationType.FULL if self.verify_mode.index() == 0 else VerificationType.SAMPLING
            )
            description = f"{device.model or device.name}\n{device.path}  ({device.size_human})"
            if device.serial:
                description += f"\nSerial {device.serial}"

            reset_hidden = self.reset_hidden_box.isChecked()
            unfreeze = self.unfreeze_box.isChecked()
            return description, method, lambda progress: wipe_engine.sanitize_device(
                device.path,
                method_key=method.key,
                dry_run=dry_run,
                verification_type=verification,
                reset_hidden_areas=reset_hidden,
                unfreeze=unfreeze,
                progress=progress,
                media_type=media,
            )

        path = self.path_edit.text().strip()
        if not path:
            raise ValueError(f"Select a {self._current_target()} to sanitize.")

        if self._current_target() == "folder":
            if not os.path.isdir(path):
                raise ValueError(f"Not a folder: {path}")

            def folder_job(progress):
                outcomes = wipe_engine.sanitize_folder(
                    path, method_key=method.key, dry_run=dry_run,
                    media_type=media, progress=progress,
                )
                if not outcomes:
                    raise ValueError("The folder contains no files.")
                return wipe_engine.aggregate_outcomes(path, outcomes, method.key, media, dry_run)

            return path, method, folder_job

        if not os.path.isfile(path):
            raise ValueError(f"Not a file: {path}")
        return path, method, lambda progress: wipe_engine.sanitize_file(
            path, method_key=method.key, dry_run=dry_run, media_type=media, progress=progress,
        )

    def run_sanitization(self):
        if not key_store.keys_exist():
            QMessageBox.critical(
                self,
                "Signing key missing",
                "No signing key was found, so no certificate can be issued.\n\n"
                "Open Settings and press Generate keypair.",
            )
            return
        if not ensure_key_unlocked(self):
            self.status_label.setText("Cancelled. The signing key is still locked.")
            return

        try:
            description, method, job = self._build_job()
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot start", str(exc))
            return

        if not self._is_dry_run() and not ConfirmDialog.ask(self, description, method.label, CONFIRM_PHRASE):
            self.status_label.setText("Cancelled. Nothing was modified.")
            return

        self._set_running(True)
        self.result_box.setVisible(False)
        self.progress.setValue(0)
        self.percent_label.setText("0%")
        self.status_label.setText("Starting...")

        self.worker = Worker(job)
        self.worker.progressed.connect(self._on_progress)
        self.worker.completed.connect(self._on_completed)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _set_running(self, running):
        self.form_area.setEnabled(not running)
        self.mode.setEnabled(not running)
        self.run_btn.setEnabled(not running)
        self.progress.setVisible(running)
        keep_system_awake(running)
        if running:
            self.run_btn.setText("  Working...")
            self._started = time.monotonic()
            self._samples = deque([(self._started, 0.0)])
            self.timing_label.setText("Elapsed 0:00")
            self.timing_label.setVisible(True)

    def _on_finished(self):
        self.worker = None
        self._set_running(False)
        self.percent_label.setText("")
        self.timing_label.setText(f"Took {_duration(time.monotonic() - self._started)}")
        self._refresh_mode()

    def _on_progress(self, fraction, message):
        fraction = max(0.0, min(1.0, fraction))
        self.progress.setValue(int(fraction * 1000))
        self.percent_label.setText(f"{fraction * 100:.0f}%")
        self.status_label.setText(message)

        now = time.monotonic()
        self._samples.append((now, fraction))
        # Estimate from the last minute only: writing and verifying run at
        # different speeds, so the whole-job average would mislead.
        while len(self._samples) > 2 and now - self._samples[0][0] > 60:
            self._samples.popleft()
        elapsed = now - self._started
        text = f"Elapsed {_duration(elapsed)}"
        then, earlier = self._samples[0]
        if elapsed >= 10 and fraction - earlier > 0.001:
            remaining = (1.0 - fraction) * (now - then) / (fraction - earlier)
            text += f"   ·   about {_duration(remaining)} left"
        self.timing_label.setText(text)

    def _on_failed(self, message):
        self.status_label.setText("Failed.")
        self._show_result("danger", "Could not run", message, [], message)

    def _on_completed(self, outcome):
        self.last_outcome = outcome
        get = lambda key: self.fields[key].text().strip()
        media = reports.MediaIdentity(**{key: get(key) for key, _caption in MEDIA_FIELDS})
        operator = reports.Operator(
            name=get("operator_name"),
            title=get("operator_title"),
            organization=get("operator_org"),
            location=get("operator_location"),
            contact=get("operator_contact"),
        )
        self._save_operator()

        try:
            json_path, pdf_path, document = reports.generate_certificate(
                outcome, media=media, sanitized_by=operator, verified_by=operator,
                notes=get("notes"),
            )
            wipe_history.save_wipe_record(
                wipe_history.record_from_certificate(document, json_path, pdf_path)
            )
        except Exception as exc:
            self.status_label.setText("Finished, but the certificate could not be issued.")
            self._show_result("danger", "Certificate error", str(exc), [], str(exc))
            return

        self.last_pdf = pdf_path
        certificate_id = document["certificate"]["certificate_id"]
        if outcome.dry_run and outcome.success:
            tone, title = "accent", "Simulation passed"
            subtitle = "A live run would be permitted. Nothing was modified."
        elif outcome.dry_run:
            tone, title, subtitle = "danger", "Simulation blocked", outcome.error
        elif outcome.success and outcome.verified:
            tone, title = "success", "Sanitization verified"
            subtitle = "The overwrite was read back and confirmed. Certificate issued."
        elif outcome.success:
            tone, title = "warning", "Finished without verification"
            subtitle = outcome.verification.summary() if outcome.verification else ""
        else:
            tone, title, subtitle = "danger", "Sanitization failed", outcome.error

        rows = [("Certificate", certificate_id, {"mono": True})]
        if outcome.verification and outcome.verification.verification_type is not VerificationType.NONE:
            verification = outcome.verification
            rows.append((
                "Verified",
                f"{verification.bytes_checked:,} bytes ({verification.coverage_ratio * 100:.1f}%), "
                f"{verification.mismatch_count} mismatch(es)",
            ))
        if outcome.bytes_written:
            rows.append(("Written", f"{outcome.bytes_written:,} bytes"))
        if outcome.preflight:
            rows.append(("Pre-flight", outcome.preflight.summary()))

        self.status_label.setText(title + ".")
        self._show_result(tone, title, subtitle, rows, self._details(outcome, json_path, pdf_path, document))
        if self._current_target() == "device":
            self._refresh_devices(keep=self.device_group.current())

    def _show_result(self, tone, title, subtitle, rows, details):
        self.verdict.set(tone, title, subtitle)
        self.result_rows.set_rows(rows)
        self.result_rows.setVisible(bool(rows))
        self.open_pdf_btn.setEnabled(bool(rows) and bool(self.last_pdf))
        self.details.setPlainText(details)
        self.result_box.setVisible(True)

    def _details(self, outcome, json_path, pdf_path, document):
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
        lines += ["", f"JSON certificate: {json_path}", f"PDF certificate : {pdf_path}"]
        if outcome.caveats:
            lines += ["", "Scope and limitations:"] + [f"  - {c}" for c in outcome.caveats]
        return "\n".join(lines)
