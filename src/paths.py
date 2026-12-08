"""Where the installation keeps its signing key and certificates.

Running from source, that is the repository root. Frozen into an executable
(PyInstaller), the source files live in a temporary extraction directory that
is deleted on exit, so the key and certificates are kept next to the
executable instead, where they persist across launches.
"""

import os
import sys


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


BASE_DIR = base_dir()
