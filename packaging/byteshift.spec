# PyInstaller spec for the portable Windows build of ByteShift (one folder).
# Run it through packaging/build_windows.py, which makes the icon first:
#   .venv\Scripts\python.exe packaging\build_windows.py
import os

REPO = os.path.abspath(os.path.join(SPECPATH, ".."))
ICON = os.environ["BS_ICON"]

a = Analysis(
    [os.path.join(REPO, "ui", "main.py")],
    pathex=[REPO, os.path.join(REPO, "ui")],
    binaries=[],
    # Only the intro video ships with the app. Signing keys, certificates and
    # the register are created next to ByteShift.exe on each machine and never
    # bundled.
    datas=[(os.path.join(REPO, "ui", "assets", "intro.mp4"), "assets")],
    # The intro imports Qt Multimedia lazily, so name it for the analysis.
    hiddenimports=["PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets"],
    hookspath=[],
    excludes=["tkinter", "pytest", "_pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ByteShift",
    icon=ICON,
    console=False,      # a windowed app: no console window, ever
    uac_admin=True,     # raw drive access needs Administrator; asks once at launch
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="ByteShift")
