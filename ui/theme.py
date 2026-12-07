"""Design tokens, stylesheet and icon rendering for the ByteShift interface."""

import platform

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

BG = "#0c0f14"
SIDEBAR = "#08090d"
SURFACE = "#131720"
SURFACE_2 = "#181d28"
SURFACE_3 = "#202635"
BORDER = "#222838"
BORDER_STRONG = "#2e3647"
TEXT = "#e8ebf1"
MUTED = "#8b94a8"
FAINT = "#5b6377"

ACCENT = "#FFD60A"
ACCENT_HOVER = "#ffe152"
ON_ACCENT = "#15171c"
SUCCESS = "#22c55e"
DANGER = "#f04646"
DANGER_HOVER = "#ff5c5c"
WARNING = "#f5a524"
INFO = "#5aa2ff"
PURGE = "#a78bfa"

TONES = {
    "neutral": MUTED,
    "accent": ACCENT,
    "success": SUCCESS,
    "danger": DANGER,
    "warning": WARNING,
    "info": INFO,
    "purge": PURGE,
}

MONO = "'Cascadia Mono', Consolas, 'JetBrains Mono', 'DejaVu Sans Mono', monospace"


def rgba(hex_color, alpha):
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {int(alpha * 255)})"


def _tone_rules():
    rules = []
    for tone, color in TONES.items():
        rules.append(f"""
QLabel#chip[tone="{tone}"] {{
    color: {color}; background: {rgba(color, 0.12)}; border: 1px solid {rgba(color, 0.32)};
}}
QFrame#notice[tone="{tone}"] {{
    background: {rgba(color, 0.08)}; border: 1px solid {rgba(color, 0.28)};
}}
QFrame#verdict[tone="{tone}"] {{
    background: {rgba(color, 0.10)}; border: 1px solid {rgba(color, 0.40)};
}}
QFrame#verdict[tone="{tone}"] QLabel#verdictTitle {{ color: {color}; }}
""")
    return "".join(rules)


STYLESHEET = f"""
* {{ outline: none; }}
QMainWindow, QDialog, QWidget#content, QWidget#scrollBody {{ background: {BG}; }}
QWidget#transparentBody {{ background: transparent; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QLabel {{ background: transparent; }}
QToolTip {{
    background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
    padding: 6px 8px; border-radius: 6px;
}}

/* --- sidebar ---------------------------------------------------------- */
QFrame#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QLabel#brandMark {{ background: {ACCENT}; border-radius: 10px; }}
QLabel#brandName {{ font-size: 17px; font-weight: 700; color: {TEXT}; }}
QLabel#brandTag {{ font-size: 11px; color: {MUTED}; }}
QLabel#sectionLabel {{ font-size: 11px; font-weight: 700; color: {FAINT}; padding: 0 10px; }}
QPushButton#navItem {{
    background: transparent; color: {MUTED}; border: none; border-radius: 9px;
    padding: 10px 12px; text-align: left; font-size: 13px; font-weight: 600;
}}
QPushButton#navItem:hover {{ background: {SURFACE}; color: {TEXT}; }}
QPushButton#navItem:checked {{ background: {rgba(ACCENT, 0.10)}; color: {ACCENT}; }}
QFrame#sidebarStatus {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px;
}}
QLabel#statusTitle {{ font-size: 11px; font-weight: 700; color: {FAINT}; }}
QLabel#statusText {{ font-size: 12px; color: {MUTED}; }}

/* --- page structure ---------------------------------------------------- */
QLabel#pageTitle {{ font-size: 26px; font-weight: 700; color: {TEXT}; }}
QLabel#pageSubtitle {{ font-size: 13px; color: {MUTED}; }}
QFrame#card {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px;
}}
QFrame#panel {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px;
}}
QLabel#cardTitle {{ font-size: 15px; font-weight: 700; color: {TEXT}; }}
QLabel#cardSubtitle {{ font-size: 12px; color: {MUTED}; }}
QLabel#stepBadge {{
    background: {rgba(ACCENT, 0.12)}; color: {ACCENT}; border: 1px solid {rgba(ACCENT, 0.35)};
    border-radius: 14px; font-weight: 700; font-size: 13px;
}}
QLabel#fieldLabel {{ font-size: 11px; font-weight: 700; color: {MUTED}; }}
QLabel#groupLabel {{ font-size: 12px; font-weight: 700; color: {TEXT}; padding-top: 4px; }}
QLabel#muted {{ font-size: 12px; color: {MUTED}; }}
QLabel#faint {{ font-size: 11px; color: {FAINT}; }}
QLabel#mono {{ font-family: {MONO}; font-size: 12px; color: {TEXT}; }}
QLabel#kvKey {{ font-size: 12px; color: {MUTED}; }}
QLabel#kvValue {{ font-size: 12px; color: {TEXT}; }}
QLabel#kvValue[mono="true"] {{ font-family: {MONO}; }}
QFrame#divider {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#monoBox {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 10px;
}}

/* --- chips, notices, verdicts ---------------------------------------- */
QLabel#chip {{
    font-size: 10px; font-weight: 700; border-radius: 9px; padding: 2px 8px;
}}
QFrame#notice {{ border-radius: 12px; }}
QLabel#noticeText {{ font-size: 12px; color: {TEXT}; }}
QFrame#verdict {{ border-radius: 14px; }}
QLabel#verdictTitle {{ font-size: 16px; font-weight: 700; }}
QLabel#verdictSubtitle {{ font-size: 12px; color: {TEXT}; }}

/* --- selectable tiles ------------------------------------------------- */
QFrame#tile {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 12px;
}}
QFrame#tile:hover {{ border-color: {FAINT}; }}
QFrame#tile:focus {{ border-color: {MUTED}; }}
QFrame#tile[selected="true"] {{
    background: {rgba(ACCENT, 0.07)}; border: 1px solid {ACCENT};
}}
QFrame#tile:disabled {{ background: {SURFACE}; border: 1px dashed {BORDER_STRONG}; }}
QLabel#tileIcon {{ background: {SURFACE_3}; border-radius: 10px; }}
QFrame#tile[selected="true"] QLabel#tileIcon {{ background: {rgba(ACCENT, 0.14)}; }}
QLabel#tileTitle {{ font-size: 13px; font-weight: 700; color: {TEXT}; }}
QFrame#tile:disabled QLabel#tileTitle {{ color: {MUTED}; }}
QLabel#tileCaption {{ font-size: 12px; color: {MUTED}; }}

/* --- segmented control ------------------------------------------------ */
QFrame#segment {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 11px;
}}
QPushButton#segmentButton {{
    background: transparent; color: {MUTED}; border: none; border-radius: 8px;
    padding: 7px 14px; font-weight: 600;
}}
QPushButton#segmentButton:hover {{ color: {TEXT}; }}
QPushButton#segmentButton:checked {{ background: {SURFACE_3}; color: {TEXT}; }}
QPushButton#segmentButton[tone="accent"]:checked {{ background: {ACCENT}; color: {ON_ACCENT}; }}
QPushButton#segmentButton[tone="danger"]:checked {{ background: {DANGER}; color: white; }}
QPushButton#segmentButton:disabled {{ color: {FAINT}; }}

/* --- buttons ---------------------------------------------------------- */
QPushButton {{
    background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
    border-radius: 9px; padding: 8px 14px; font-weight: 600;
}}
QPushButton:hover {{ border-color: {FAINT}; background: #262d3e; }}
QPushButton:pressed {{ background: {SURFACE_2}; }}
QPushButton:disabled {{ color: {FAINT}; background: {SURFACE_2}; border-color: {BORDER}; }}
QPushButton#primary {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: {SURFACE_3}; color: {FAINT}; }}
QPushButton#danger {{ background: {DANGER}; color: white; border: none; }}
QPushButton#danger:hover {{ background: {DANGER_HOVER}; }}
QPushButton#danger:disabled {{ background: {SURFACE_3}; color: {FAINT}; }}
QPushButton#ghost {{ background: transparent; border: none; color: {MUTED}; padding: 6px 10px; }}
QPushButton#ghost:hover {{ color: {TEXT}; background: {SURFACE_2}; }}
QPushButton#run {{
    font-size: 15px; font-weight: 700; border: none; border-radius: 12px; padding: 14px;
}}
QPushButton#run[tone="accent"] {{ background: {ACCENT}; color: {ON_ACCENT}; }}
QPushButton#run[tone="accent"]:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#run[tone="danger"] {{ background: {DANGER}; color: white; }}
QPushButton#run[tone="danger"]:hover {{ background: {DANGER_HOVER}; }}
QPushButton#run:disabled {{ background: {SURFACE_3}; color: {FAINT}; }}

/* --- inputs ----------------------------------------------------------- */
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 9px;
    padding: 8px 10px; color: {TEXT};
    selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
}}
QLineEdit:hover, QComboBox:hover {{ border-color: {FAINT}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {FAINT}; background: {SURFACE}; }}
QLineEdit#confirmInput {{ font-family: {MONO}; font-size: 15px; padding: 10px 12px; }}
QPlainTextEdit#details {{ font-family: {MONO}; font-size: 11px; color: {MUTED}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
    selection-background-color: {SURFACE_3}; selection-color: {TEXT}; padding: 4px;
}}
QCheckBox {{ spacing: 10px; color: {TEXT}; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 5px;
    border: 2px solid {FAINT}; background: {SURFACE_2};
}}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ border: 2px solid {ACCENT}; background: {ACCENT}; }}

/* --- progress --------------------------------------------------------- */
QProgressBar {{
    background: {SURFACE_3}; border: none; border-radius: 4px;
    max-height: 8px; min-height: 8px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QProgressBar[tone="danger"]::chunk {{ background: {DANGER}; }}

/* --- tables ----------------------------------------------------------- */
QTableWidget {{
    background: {SURFACE}; alternate-background-color: {SURFACE_2};
    border: 1px solid {BORDER}; border-radius: 10px; gridline-color: transparent;
    selection-background-color: {SURFACE_3}; selection-color: {TEXT};
}}
QTableWidget::item {{ padding: 6px 8px; border: none; }}
QHeaderView::section {{
    background: {SURFACE_2}; color: {MUTED}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 8px; font-size: 11px; font-weight: 700;
}}
QTableCornerButton::section {{ background: {SURFACE_2}; border: none; }}

/* --- scrolling -------------------------------------------------------- */
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {FAINT}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: 3px; min-width: 36px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QMenu {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; padding: 4px;
}}
QMenu::item {{ padding: 8px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {SURFACE_3}; }}
QMessageBox QLabel {{ color: {TEXT}; }}
{_tone_rules()}
"""


# Stroke icons in the Lucide style, drawn on a 24x24 grid.
_ICONS = {
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "shield-check": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
    "file-check": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="m9 15 2 2 4-4"/>',
    "file-text": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "folder": '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    "drive": '<path d="M22 12H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/><path d="M6 16h.01"/><path d="M10 16h.01"/>',
    "usb": '<rect x="7" y="9" width="10" height="13" rx="2"/><path d="M9 9V3h6v6"/><path d="M11 5.5h.01"/><path d="M13 5.5h.01"/>',
    "sliders": '<path d="M4 21v-7"/><path d="M4 10V3"/><path d="M12 21v-9"/><path d="M12 8V3"/><path d="M20 21v-5"/><path d="M20 12V3"/><path d="M1 14h6"/><path d="M9 8h6"/><path d="M17 16h6"/>',
    "refresh": '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    "key": '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    "check-circle": '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    "x-circle": '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/>',
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    "play": '<path d="M6 3l14 9-14 9V3z"/>',
    "flame": '<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.07-2.14-.22-4.05 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.15.43-2.29 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>',
    "eject": '<path d="M5 14h14L12 5z"/><path d="M5 19h14"/>',
    "search": '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "external": '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    "list": '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>',
    "terminal": '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
}


def pixmap(name, color=TEXT, size=18):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round" '
        f'stroke-linejoin="round">{_ICONS[name]}</svg>'
    )
    scale = 3
    image = QPixmap(size * scale, size * scale)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter)
    painter.end()
    image.setDevicePixelRatio(scale)
    return image


def icon(name, color=TEXT, size=18):
    return QIcon(pixmap(name, color, size))


def apply(app):
    """Install the Fusion style, a dark palette, the UI font and the stylesheet."""
    app.setStyle("Fusion")

    palette = QPalette()
    for role, color in (
        (QPalette.Window, BG),
        (QPalette.WindowText, TEXT),
        (QPalette.Base, SURFACE_2),
        (QPalette.AlternateBase, SURFACE),
        (QPalette.Text, TEXT),
        (QPalette.Button, SURFACE_3),
        (QPalette.ButtonText, TEXT),
        (QPalette.Highlight, ACCENT),
        (QPalette.HighlightedText, ON_ACCENT),
        (QPalette.ToolTipBase, SURFACE_3),
        (QPalette.ToolTipText, TEXT),
        (QPalette.PlaceholderText, FAINT),
        (QPalette.Link, INFO),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        palette.setColor(QPalette.Disabled, role, QColor(FAINT))
    app.setPalette(palette)

    font = QFont()
    if platform.system() == "Windows":
        font.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
    else:
        font.setFamilies(["Inter", "Noto Sans", "DejaVu Sans"])
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)
