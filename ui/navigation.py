from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget


class NavigationBar(QWidget):
    home_clicked = Signal()
    verify_clicked = Signal()
    settings_clicked = Signal()

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(0)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)

        for label, signal in (
            ("Sanitize", self.home_clicked),
            ("Verify", self.verify_clicked),
            ("Settings", self.settings_clicked),
        ):
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.clicked.connect(signal)
            self.group.addButton(button)
            layout.addWidget(button)

        layout.addStretch()
        self.group.buttons()[0].setChecked(True)

    def select(self, index):
        self.group.buttons()[index].setChecked(True)
