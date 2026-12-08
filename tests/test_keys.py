import os
import sys

import pytest

from src import keys as key_store
from src import reports, wipe_engine

PASSPHRASE = "correct horse battery staple"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def protected_dir(tmp_path, monkeypatch):
    directory = str(tmp_path / "keys")
    key_store.generate_keypair(key_dir=directory, key_size=2048, passphrase=PASSPHRASE)
    monkeypatch.setattr(key_store, "DEFAULT_KEY_DIR", directory)
    key_store.lock()
    yield directory
    key_store.lock()


def _pbkdf2_iterations(pem):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key  # noqa: F401
    import base64

    der = base64.b64decode(b"".join(line for line in pem.splitlines() if not line.startswith(b"-----")))
    marker = der.find(bytes.fromhex("06092a864886f70d01050c"))  # OID PBKDF2
    salt_at = marker + 11 + 2  # skip OID, then the params SEQUENCE header
    salt_length = der[salt_at + 1]
    integer_at = salt_at + 2 + salt_length
    assert der[integer_at] == 0x02
    length = der[integer_at + 1]
    return int.from_bytes(der[integer_at + 2 : integer_at + 2 + length], "big")


def test_protected_key_uses_the_strong_kdf_and_no_weaker_check(protected_dir):
    private_path, _public = key_store.key_paths()
    assert key_store.is_protected()
    assert not key_store.is_unlocked()
    with open(private_path, "rb") as handle:
        pem = handle.read()
    assert pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
    assert _pbkdf2_iterations(pem) == key_store.KDF_ROUNDS
    assert pem.count(bytes.fromhex("06092a864886f70d01050c")) == 0  # PEM text, not DER
    assert b"MAC" not in pem


def test_locked_key_cannot_sign(protected_dir, tmp_path):
    target = tmp_path / "evidence.bin"
    target.write_bytes(os.urandom(4096))
    outcome = wipe_engine.sanitize_file(str(target), dry_run=True)
    with pytest.raises(key_store.PassphraseRequired):
        reports.generate_certificate(outcome, reports_dir=str(tmp_path / "reports"))


def test_wrong_passphrase_is_rejected(protected_dir):
    with pytest.raises(ValueError, match="Wrong passphrase"):
        key_store.unlock("not the passphrase")
    assert not key_store.is_unlocked()


def test_unlocked_session_signs_and_lock_forgets(protected_dir, tmp_path):
    key_store.unlock(PASSPHRASE)
    assert key_store.is_unlocked()
    target = tmp_path / "evidence.bin"
    target.write_bytes(os.urandom(4096))
    outcome = wipe_engine.sanitize_file(str(target), dry_run=True)
    json_path, _pdf, _document = reports.generate_certificate(outcome, reports_dir=str(tmp_path / "reports"))
    assert reports.verify_certificate(json_path)[0]
    key_store.lock()
    assert not key_store.is_unlocked()


def test_replacing_a_plain_key_with_a_protected_one(tmp_path):
    directory = str(tmp_path / "keys")
    key_store.generate_keypair(key_dir=directory, key_size=2048)
    assert not key_store.is_protected(key_store.key_paths(directory)[0])
    key_store.generate_keypair(key_dir=directory, key_size=2048, force=True, passphrase=PASSPHRASE)
    assert key_store.is_protected(key_store.key_paths(directory)[0])


def test_refuses_to_overwrite_without_force(protected_dir):
    with pytest.raises(FileExistsError):
        key_store.generate_keypair(key_dir=protected_dir, key_size=2048, passphrase=PASSPHRASE)


def _cli(monkeypatch, key_dir, answers):
    import importlib.util

    spec = importlib.util.spec_from_file_location("generate_keys", os.path.join(ROOT, "tools", "generate_keys.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    replies = iter(answers)
    monkeypatch.setattr(module.getpass, "getpass", lambda _prompt="": next(replies))
    monkeypatch.setattr(sys, "argv", ["generate_keys.py", "--key-dir", key_dir, "--key-size", "2048"])
    return module.main()


def test_cli_refuses_short_passphrases(tmp_path, monkeypatch):
    assert _cli(monkeypatch, str(tmp_path), ["short"] * 3) == 1
    assert not key_store.keys_exist(str(tmp_path))


def test_cli_creates_a_protected_key(tmp_path, monkeypatch):
    assert _cli(monkeypatch, str(tmp_path), [PASSPHRASE, PASSPHRASE]) == 0
    private_path = key_store.key_paths(str(tmp_path))[0]
    assert key_store.is_protected(private_path)
    assert key_store.load_private_key(private_path, PASSPHRASE)
