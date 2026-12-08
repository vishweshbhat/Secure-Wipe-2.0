import platform

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from src import keys as key_store
from src import nist
from src.device import is_elevated

import theme
from widgets import chip, label

PAGES = (
    ("Sanitize", "shield-check"),
    ("Verify", "file-check"),
    ("Settings", "sliders"),
)


class Sidebar(QFrame):
    page_selected = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(240)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 22, 16, 18)
        layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(12)
        mark = label("", "brandMark")
        mark.setFixedSize(40, 40)
        mark.setAlignment(Qt.AlignCenter)
        mark.setPixmap(theme.pixmap("shield", theme.ON_ACCENT, 22))
        brand.addWidget(mark)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label(nist.TOOL_NAME, "brandName"))
        names.addWidget(label("Secure media sanitization", "brandTag"))
        brand.addLayout(names, 1)
        layout.addLayout(brand)
        layout.addSpacing(26)

        layout.addWidget(label("WORKSPACE", "sectionLabel"))
        layout.addSpacing(4)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        for index, (text, icon_name) in enumerate(PAGES):
            button = QPushButton(f"  {text}")
            button.setObjectName("navItem")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setIconSize(QSize(18, 18))
            button.toggled.connect(lambda checked, b=button, n=icon_name: self._paint_icon(b, n, checked))
            self._paint_icon(button, icon_name, False)
            self.group.addButton(button, index)
            self.buttons.append(button)
            layout.addWidget(button)
        self.group.idClicked.connect(self.page_selected.emit)
        self.buttons[0].setChecked(True)

        layout.addStretch()

        status = QFrame()
        status.setObjectName("sidebarStatus")
        status_layout = QVBoxLayout(status)
        status_layout.setContentsMargins(14, 14, 14, 14)
        status_layout.setSpacing(10)
        status_layout.addWidget(label("SYSTEM STATUS", "statusTitle"))

        self.privilege_row = QHBoxLayout()
        self.key_row = QHBoxLayout()
        for row in (self.privilege_row, self.key_row):
            row.setSpacing(8)
            status_layout.addLayout(row)

        self.platform_label = label("", "statusText", wrap=True)
        status_layout.addWidget(self.platform_label)
        layout.addWidget(status)

        footer = label(f"v{nist.TOOL_VERSION}  ·  {nist.STANDARD}", "faint")
        footer.setAlignment(Qt.AlignCenter)
        layout.addSpacing(8)
        layout.addWidget(footer)

        self.refresh_status()

    def _paint_icon(self, button, name, checked):
        button.setIcon(theme.icon(name, theme.ACCENT if checked else theme.MUTED, 18))

    def select(self, index):
        self.buttons[index].setChecked(True)

    def refresh_status(self):
        for row in (self.privilege_row, self.key_row):
            while row.count():
                item = row.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        elevated = is_elevated()
        self.privilege_row.addWidget(label("Privileges", "statusText"))
        self.privilege_row.addStretch()
        self.privilege_row.addWidget(
            chip("ADMIN" if elevated else "STANDARD", "success" if elevated else "warning")
        )

        if not key_store.keys_exist():
            state, tone = "MISSING", "danger"
        elif not key_store.is_protected():
            state, tone = "UNPROTECTED", "danger"
        elif key_store.is_unlocked():
            state, tone = "UNLOCKED", "success"
        else:
            state, tone = "LOCKED", "accent"
        self.key_row.addWidget(label("Signing key", "statusText"))
        self.key_row.addStretch()
        self.key_row.addWidget(chip(state, tone))

        live = " (live ISO)" if nist.BUILD_INFO else ""
        self.platform_label.setText(f"{platform.system()} {platform.release()}{live}")
