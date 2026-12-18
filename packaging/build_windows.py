"""Build the portable Windows package of ByteShift.

    .venv\\Scripts\\python.exe packaging\\build_windows.py

Produces dist\\ByteShift\\ (the app folder) and dist\\ByteShift-<version>-windows.zip
to share (BS_DIST_DIR and BS_BUILD_DIR move them). On the other PC: unzip anywhere the user can write to (Desktop,
Documents, a USB stick), then run ByteShift.exe. Nothing to install: Python,
Qt and the video codecs travel inside the folder.

Steps: render the icon, run PyInstaller with packaging/byteshift.spec, run the
packaged app's --selftest (signs and verifies a certificate end to end), check
the intro video and Qt's FFmpeg plug-in are in the bundle, write a short
read-me, and zip.
"""

import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
# Override with BS_BUILD_DIR / BS_DIST_DIR, e.g. to keep ~300 MB of build
# files out of a synced folder such as OneDrive.
BUILD = os.environ.get("BS_BUILD_DIR") or os.path.join(REPO, "build", "pyinstaller")
DIST = os.environ.get("BS_DIST_DIR") or os.path.join(REPO, "dist")
APP = os.path.join(DIST, "ByteShift")

sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "ui"))

README = """ByteShift {version} - portable Windows build
=============================================

Run
  1. Unzip this folder somewhere you can write to: Desktop, Documents or a
     USB stick. Not inside "Program Files".
  2. Double-click ByteShift.exe and choose Yes when Windows asks for
     Administrator access. Wiping whole drives needs it.

First run on a new PC
  - Windows SmartScreen may say "Windows protected your PC", because the app
    is not code-signed. Click "More info", then "Run anyway".
  - Open Settings and create a signing key, or copy your existing keys folder
    next to ByteShift.exe. Certificates can't be signed without a key.

Your data
  Signing keys, certificates and the sanitization register are saved in the
  "keys" and "reports" folders next to ByteShift.exe. Back them up; keep the
  private key private.

Intro video
  To change it, put a file named intro.mp4 next to ByteShift.exe.
  To skip it, start ByteShift.exe with --no-intro.

Drive-level erase commands (NVMe/ATA Sanitize, Auto) and wiping a computer's
own system disk need the ByteShift boot stick; this Windows app wipes files,
folders and external drives.
"""


def make_icon(path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    import theme

    size = 256
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(theme.ACCENT))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(QRectF(8, 8, size - 16, size - 16), 56, 56)
    mark = theme.pixmap("shield-check", theme.ON_ACCENT, 160)
    painter.drawPixmap((size - 160) // 2, (size - 160) // 2, mark)
    painter.end()
    if not image.save(path):
        raise SystemExit(f"could not write the icon to {path}")


def run(argv, **kwargs):
    print("+", " ".join(argv), flush=True)
    return subprocess.run(argv, **kwargs)


def main():
    from src.nist import TOOL_VERSION

    os.makedirs(BUILD, exist_ok=True)
    icon = os.path.join(BUILD, "byteshift.png")
    make_icon(icon)

    env = dict(os.environ, BS_ICON=icon)
    env.pop("QT_QPA_PLATFORM", None)
    built = run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", DIST, "--workpath", BUILD, os.path.join(HERE, "byteshift.spec")],
        env=env,
    )
    if built.returncode:
        raise SystemExit("PyInstaller failed")

    exe = os.path.join(APP, "ByteShift.exe")
    internal = os.path.join(APP, "_internal")
    missing = [p for p in (
        exe,
        os.path.join(internal, "assets", "intro.mp4"),
        os.path.join(internal, "PySide6", "plugins", "multimedia", "ffmpegmediaplugin.dll"),
    ) if not os.path.isfile(p)]
    if missing:
        raise SystemExit("missing from the bundle: " + ", ".join(missing))

    # The exe asks for Administrator; RunAsInvoker lets this check run without
    # a UAC prompt. The self-test touches no drives.
    test = run([exe, "--selftest"], env=dict(os.environ, __COMPAT_LAYER="RunAsInvoker"),
               capture_output=True, text=True, timeout=180)
    if test.returncode:
        raise SystemExit(f"packaged self-test failed (exit {test.returncode})")
    print("packaged self-test: PASS")

    with open(os.path.join(APP, "README.txt"), "w", encoding="utf-8") as handle:
        handle.write(README.format(version=TOOL_VERSION))
    for leftover in ("keys", "reports"):  # never ship a key or certificates
        shutil.rmtree(os.path.join(APP, leftover), ignore_errors=True)

    archive = os.path.join(DIST, f"ByteShift-{TOOL_VERSION}-windows.zip")
    if os.path.exists(archive):
        os.remove(archive)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for folder, _dirs, files in os.walk(APP):
            for name in files:
                full = os.path.join(folder, name)
                zf.write(full, os.path.join("ByteShift", os.path.relpath(full, APP)))
    print(f"package: {archive} ({os.path.getsize(archive) / 2**20:.0f} MB)")


if __name__ == "__main__":
    main()
