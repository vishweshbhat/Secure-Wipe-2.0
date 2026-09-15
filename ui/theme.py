"""Shared dark theme for the ByteShift interface."""

BG = "#191a1d"
PANEL = "#202227"
ACCENT = "#FFD60A"
TEXT = "#e8e8e8"
MUTED = "#9a9a9a"
DANGER = "#d32f2f"
OK = "#1b7f3b"

STYLESHEET = f"""
QWidget {{
    background: {BG};
    color: {TEXT};
    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    font-size: 13px;
}}
QLabel#header {{
    font-size: 26px; font-weight: bold; color: {ACCENT};
}}
QLabel#subtitle {{
    font-size: 12px; color: {MUTED}; margin-bottom: 6px;
}}
QLabel#banner {{
    font-size: 13px; font-weight: bold; padding: 9px;
    border-radius: 8px; color: #191a1d; background: {ACCENT};
}}
QLabel#banner[live="true"] {{
    background: {DANGER}; color: white;
}}
QLabel#status {{
    font-size: 12px; color: {MUTED}; background: {PANEL};
    border-radius: 8px; padding: 8px;
}}
QLabel#note {{
    font-size: 11px; color: {MUTED};
}}
QGroupBox {{
    border: 1px solid #33363d; border-radius: 10px;
    margin-top: 14px; padding: 12px 10px 10px 10px;
    font-weight: bold;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 12px; padding: 0 6px;
    color: {ACCENT};
}}
QLineEdit, QComboBox, QTextEdit {{
    background: {PANEL}; border: 1px solid #3a3d44;
    border-radius: 6px; padding: 6px; color: {TEXT};
    selection-background-color: {ACCENT}; selection-color: #191a1d;
}}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QTextEdit#result {{ font-family: Consolas, monospace; font-size: 11px; }}
QPushButton {{
    background: {ACCENT}; color: #191a1d; font-weight: bold;
    border-radius: 10px; padding: 10px 16px; border: none;
}}
QPushButton:hover {{ background: #ffe066; }}
QPushButton:disabled {{ background: #55565a; color: #9a9a9a; }}
QPushButton#small {{ padding: 6px 12px; font-size: 12px; border-radius: 7px; }}
QPushButton#run {{ font-size: 15px; padding: 13px; }}
QPushButton#nav {{
    background: transparent; color: {MUTED}; border-radius: 0px;
    padding: 9px 20px; font-weight: normal;
}}
QPushButton#nav:hover {{ color: {ACCENT}; }}
QPushButton#nav:checked {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; }}
QCheckBox, QRadioButton {{ spacing: 8px; padding: 2px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px; height: 15px;
    border: 2px solid #6b6e76; background: {PANEL};
}}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator {{ border-radius: 4px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    border: 2px solid {ACCENT}; background: {ACCENT};
}}
QCheckBox#dryrun {{ font-weight: bold; color: {ACCENT}; }}
QProgressBar {{
    border: 1px solid #3a3d44; border-radius: 7px;
    background: {PANEL}; text-align: center; height: 20px; color: {TEXT};
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QScrollArea {{ border: none; }}
QToolBar {{ background: {PANEL}; border: none; spacing: 2px; }}
"""
