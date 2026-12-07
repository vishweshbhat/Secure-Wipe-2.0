import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "ui"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src import keys as key_store
from src import reports, wipe_history


@pytest.fixture(scope="session")
def key_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("keys")
    key_store.generate_keypair(key_dir=str(directory), key_size=2048)
    return str(directory)


@pytest.fixture
def sandbox(tmp_path, key_dir, monkeypatch):
    """Point keys, certificates and the register at a throwaway directory."""
    reports_dir = tmp_path / "reports"
    monkeypatch.setattr(key_store, "DEFAULT_KEY_DIR", key_dir)
    monkeypatch.setattr(reports, "REPORTS_DIR", str(reports_dir))
    monkeypatch.setattr(wipe_history, "HISTORY_FILE", str(reports_dir / "wipe_history.json"))
    return tmp_path
