"""Reusable building blocks for the ByteShift interface."""

import ctypes
import sys

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import theme


class Worker(QThread):
    """Runs a long job off the UI thread; device wipes can take hours."""

    progressed = Signal(float, str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        try:
            self.completed.emit(self.job(self.progressed.emit))
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)


def keep_system_awake(enabled):
    """Stop Windows from sleeping while a job runs; the screen may still turn off.

    The live image disables suspend itself, so this is Windows-only. Closing a
    laptop lid can still force sleep regardless.
    """
    if sys.platform != "win32":
        return
    es_continuous, es_system_required = 0x80000000, 0x00000001
    flags = es_continuous | (es_system_required if enabled else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(flags)


def repolish(widget):
    """Re-apply the stylesheet after a dynamic property changes."""
    for target in (widget, *widget.findChildren(QWidget)):
        target.style().unpolish(target)
        target.style().polish(target)
    widget.update()


def label(text="", name=None, wrap=False, selectable=False):
    item = QLabel(text)
    if name:
        item.setObjectName(name)
    if wrap:
        item.setWordWrap(True)
    if selectable:
        item.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return item


def chip(text, tone="neutral"):
    item = QLabel(text)
    item.setObjectName("chip")
    item.setProperty("tone", tone)
    item.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return item


def icon_label(name, color=theme.MUTED, size=18, box=None, object_name=None):
    item = QLabel()
    item.setPixmap(theme.pixmap(name, color, size))
    item.setAlignment(Qt.AlignCenter)
    if box:
        item.setFixedSize(box, box)
    if object_name:
        item.setObjectName(object_name)
    return item


def divider():
    line = QFrame()
    line.setObjectName("divider")
    return line


def scroll_area(body, transparent=False):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.viewport().setAutoFillBackground(False)
    body.setObjectName("transparentBody" if transparent else "scrollBody")
    area.setWidget(body)
    return area


class PageHeader(QWidget):
    def __init__(self, title, subtitle, trailing=None):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(label(title, "pageTitle"))
        text.addWidget(label(subtitle, "pageSubtitle", wrap=True))
        row.addLayout(text, 1)
        if trailing is not None:
            row.addWidget(trailing, 0, Qt.AlignVCenter)


class Card(QFrame):
    def __init__(self, title="", subtitle="", step=None, icon=None, trailing=None):
        super().__init__()
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 22)
        outer.setSpacing(16)

        if title:
            head = QHBoxLayout()
            head.setSpacing(12)
            if step is not None:
                badge = label(str(step), "stepBadge")
                badge.setAlignment(Qt.AlignCenter)
                badge.setFixedSize(28, 28)
                head.addWidget(badge, 0, Qt.AlignTop)
            elif icon:
                head.addWidget(
                    icon_label(icon, theme.ACCENT, 18, box=28, object_name="tileIcon"),
                    0, Qt.AlignTop,
                )
            titles = QVBoxLayout()
            titles.setSpacing(2)
            titles.addWidget(label(title, "cardTitle"))
            if subtitle:
                titles.addWidget(label(subtitle, "cardSubtitle", wrap=True))
            head.addLayout(titles, 1)
            if trailing is not None:
                head.addWidget(trailing, 0, Qt.AlignTop)
            outer.addLayout(head)

        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        outer.addLayout(self.body)

    def add(self, item, stretch=0):
        if isinstance(item, QWidget):
            self.body.addWidget(item, stretch)
        else:
            self.body.addLayout(item, stretch)
        return item


class Notice(QFrame):
    """A tinted callout carrying guidance, a warning or an error."""

    _ICONS = {
        "info": "info", "accent": "info", "neutral": "info",
        "success": "check-circle", "warning": "alert", "danger": "alert", "purge": "info",
    }

    def __init__(self, text="", tone="info"):
        super().__init__()
        self.setObjectName("notice")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        row.addWidget(self.icon, 0, Qt.AlignTop)
        self.text = label("", "noticeText", wrap=True)
        self.text.setTextFormat(Qt.RichText)
        self.text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.text, 1)
        self.set(text, tone)

    def set(self, text, tone="info"):
        self.setProperty("tone", tone)
        self.icon.setPixmap(theme.pixmap(self._ICONS.get(tone, "info"), theme.TONES[tone], 18))
        self.text.setText(text)
        self.setVisible(bool(text))
        repolish(self)


class Tile(QFrame):
    """A selectable card: an icon, a title, chips and a caption."""

    clicked = Signal()

    def __init__(self, title, caption="", icon=None, chips=(), compact=False):
        super().__init__()
        self.setObjectName("tile")
        self.setProperty("selected", False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.icon_name = icon

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12 if not compact else 10, 14, 12 if not compact else 10)
        row.setSpacing(12)
        if icon:
            self.icon = QLabel()
            self.icon.setObjectName("tileIcon")
            self.icon.setAlignment(Qt.AlignCenter)
            self.icon.setFixedSize(38, 38)
            row.addWidget(self.icon, 0, Qt.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(5)
        self.title = label(title, "tileTitle", wrap=True)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        text.addWidget(self.title)
        if chips:
            chip_row = QHBoxLayout()
            chip_row.setSpacing(6)
            for item in chips:
                chip_row.addWidget(item)
            chip_row.addStretch()
            text.addLayout(chip_row)
        if caption:
            self.caption = label(caption, "tileCaption", wrap=True)
            self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            text.addWidget(self.caption)
        row.addLayout(text, 1)
        self._refresh_icon()

    def set_selected(self, selected):
        self.setProperty("selected", bool(selected))
        self._refresh_icon()
        repolish(self)

    def is_selected(self):
        return bool(self.property("selected"))

    def _refresh_icon(self):
        if not self.icon_name:
            return
        if not self.isEnabled():
            color = theme.FAINT
        elif self.is_selected():
            color = theme.ACCENT
        else:
            color = theme.MUTED
        self.icon.setPixmap(theme.pixmap(self.icon_name, color, 20))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.EnabledChange:
            self._refresh_icon()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit()
            return
        super().keyPressEvent(event)


class TileGroup(QObject):
    """Exclusive selection across a set of tiles, each carrying a data value."""

    changed = Signal(object)

    def __init__(self):
        super().__init__()
        self._tiles = []

    def add(self, tile, data):
        self._tiles.append((tile, data))
        tile.clicked.connect(lambda: self.select(data))
        return tile

    def clear(self):
        for tile, _data in self._tiles:
            tile.setParent(None)
            tile.deleteLater()
        self._tiles = []

    def select(self, data, notify=True):
        for tile, value in self._tiles:
            tile.set_selected(value is data or value == data)
        if notify:
            self.changed.emit(data)

    def current(self):
        for tile, value in self._tiles:
            if tile.is_selected():
                return value
        return None

    def tiles(self):
        return list(self._tiles)


class SegmentedControl(QFrame):
    """Pill-shaped exclusive buttons. Each option is (text, tone)."""

    changed = Signal(int)

    def __init__(self, options):
        super().__init__()
        self.setObjectName("segment")
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for index, (text, tone) in enumerate(options):
            button = QPushButton(text)
            button.setObjectName("segmentButton")
            button.setProperty("tone", tone)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.group.addButton(button, index)
            row.addWidget(button)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.changed.emit)

    def index(self):
        return self.group.checkedId()

    def set_index(self, index):
        self.group.button(index).setChecked(True)
        self.changed.emit(index)


class VerdictBanner(QFrame):
    _ICONS = {
        "success": "check-circle", "danger": "x-circle", "warning": "alert",
        "accent": "info", "info": "info", "neutral": "info", "purge": "info",
    }

    def __init__(self):
        super().__init__()
        self.setObjectName("verdict")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(28, 28)
        row.addWidget(self.icon, 0, Qt.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.title = label("", "verdictTitle", wrap=True)
        self.subtitle = label("", "verdictSubtitle", wrap=True, selectable=True)
        self.subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        text.addWidget(self.title)
        text.addWidget(self.subtitle)
        row.addLayout(text, 1)
        self.set("neutral", "", "")

    def set(self, tone, title, subtitle=""):
        self.setProperty("tone", tone)
        self.icon.setPixmap(theme.pixmap(self._ICONS.get(tone, "info"), theme.TONES[tone], 28))
        self.title.setText(title)
        self.subtitle.setText(subtitle)
        self.subtitle.setVisible(bool(subtitle))
        repolish(self)


class KeyValueList(QWidget):
    """Two-column key/value rows that rebuild on demand."""

    def __init__(self, key_width=110):
        super().__init__()
        self.key_width = key_width
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(9)
        self.grid.setColumnStretch(1, 1)

    def set_rows(self, rows):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for index, row in enumerate(rows):
            key, value = row[0], row[1]
            options = row[2] if len(row) > 2 else {}
            key_label = label(key, "kvKey")
            key_label.setFixedWidth(self.key_width)
            key_label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            self.grid.addWidget(key_label, index, 0)
            if "tone" in options:
                value_widget = chip(value, options["tone"])
                holder = QHBoxLayout()
                holder.setContentsMargins(0, 0, 0, 0)
                holder.addWidget(value_widget)
                holder.addStretch()
                wrapper = QWidget()
                wrapper.setLayout(holder)
                self.grid.addWidget(wrapper, index, 1)
            else:
                value_label = label(value or "-", "kvValue", wrap=True, selectable=True)
                value_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                if options.get("mono"):
                    value_label.setProperty("mono", True)
                self.grid.addWidget(value_label, index, 1)


class ConfirmDialog(QDialog):
    """Type-to-confirm gate in front of every destructive operation."""

    def __init__(self, parent, target, method, phrase):
        super().__init__(parent)
        self.phrase = phrase
        self.setWindowTitle("Confirm irreversible sanitization")
        self.setModal(True)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(16)

        banner = VerdictBanner()
        banner.set(
            "danger",
            "This permanently destroys data",
            "There is no undo and no recovery. Check the target against the "
            "physical label or serial number before you continue.",
        )
        layout.addWidget(banner)

        layout.addWidget(label("TARGET", "fieldLabel"))
        box = QFrame()
        box.setObjectName("monoBox")
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(14, 12, 14, 12)
        target_label = label(target, "mono", wrap=True, selectable=True)
        box_layout.addWidget(target_label)
        layout.addWidget(box)

        layout.addWidget(label("METHOD", "fieldLabel"))
        layout.addWidget(label(method, "kvValue", wrap=True))

        prompt = label(f"Type <b>{phrase}</b> to confirm", "muted")
        prompt.setTextFormat(Qt.RichText)
        layout.addWidget(prompt)
        self.input = QLineEdit()
        self.input.setObjectName("confirmInput")
        self.input.setPlaceholderText(phrase)
        self.input.textChanged.connect(self._check)
        layout.addWidget(self.input)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.reject)
        self.confirm = QPushButton("Erase permanently")
        self.confirm.setObjectName("danger")
        self.confirm.setIcon(theme.icon("flame", "white", 16))
        self.confirm.setEnabled(False)
        self.confirm.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.confirm)
        layout.addLayout(buttons)
        cancel.setDefault(True)

    def _check(self, text):
        self.confirm.setEnabled(text.strip() == self.phrase)

    @classmethod
    def ask(cls, parent, target, method, phrase):
        dialog = cls(parent, target, method, phrase)
        return dialog.exec() == QDialog.Accepted and dialog.input.text().strip() == phrase


class PassphraseDialog(QDialog):
    """Asks for the signing-key passphrase, or a new one twice when creating."""

    def __init__(self, parent, title, message, confirm=False, min_length=0):
        super().__init__(parent)
        self.confirm_mode = confirm
        self.min_length = min_length
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(icon_label("lock", theme.ACCENT, 20, box=36, object_name="tileIcon"), 0, Qt.AlignTop)
        text = QVBoxLayout()
        text.addWidget(label(title, "cardTitle"))
        message_label = label(message, "muted", wrap=True)
        message_label.setTextFormat(Qt.RichText)
        text.addWidget(message_label)
        head.addLayout(text, 1)
        layout.addLayout(head)

        layout.addWidget(label("PASSPHRASE", "fieldLabel"))
        self.first = QLineEdit()
        self.first.setEchoMode(QLineEdit.Password)
        self.first.textChanged.connect(self._check)
        layout.addWidget(self.first)
        self.second = QLineEdit()
        self.second.setEchoMode(QLineEdit.Password)
        self.second.textChanged.connect(self._check)
        if confirm:
            layout.addWidget(label("CONFIRM PASSPHRASE", "fieldLabel"))
            layout.addWidget(self.second)

        self.error = label("", "muted", wrap=True)
        layout.addWidget(self.error)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Create key" if confirm else "Unlock")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        layout.addLayout(buttons)
        self._check()

    def _check(self):
        text = self.first.text()
        problem = ""
        if self.confirm_mode:
            if len(text) < self.min_length:
                problem = f"Use at least {self.min_length} characters. Several unrelated words work well."
            elif self.second.text() != text:
                problem = "The two passphrases do not match yet."
        self.error.setText(problem)
        self.ok.setEnabled(bool(text) and not problem)

    def show_error(self, message):
        self.error.setText(message)
        self.first.selectAll()
        self.first.setFocus()

    def passphrase(self):
        return self.first.text()


def ensure_key_unlocked(parent):
    """Prompt until the signing key is unlocked for this session, or cancelled."""
    from src import keys as key_store

    if key_store.is_unlocked():
        return True
    dialog = PassphraseDialog(
        parent,
        "Unlock signing key",
        "The certificate signing key is protected. Enter its passphrase to sign "
        "certificates for the rest of this session. It is kept in memory only.",
    )
    while dialog.exec() == QDialog.Accepted:
        try:
            key_store.unlock(dialog.passphrase())
            return True
        except ValueError:
            dialog.show_error("Wrong passphrase. Try again.")
    return False
