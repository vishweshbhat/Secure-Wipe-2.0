"""Signing key management for sanitization certificates.

Certificates are signed with RSA-PSS/SHA-256. The public key fingerprint is
recorded on every certificate so a verifier can tell which key to check it
against.
"""

import hashlib
import os
import stat

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.exceptions import InvalidSignature

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_KEY_DIR = os.path.join(BASE_DIR, "keys")
PRIVATE_KEY_NAME = "private.pem"
PUBLIC_KEY_NAME = "public.pem"
DEFAULT_KEY_SIZE = 4096

_PSS = padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH)


def key_paths(key_dir=None):
    key_dir = key_dir or DEFAULT_KEY_DIR
    return (
        os.path.join(key_dir, PRIVATE_KEY_NAME),
        os.path.join(key_dir, PUBLIC_KEY_NAME),
    )


def keys_exist(key_dir=None):
    private_path, public_path = key_paths(key_dir)
    return os.path.isfile(private_path) and os.path.isfile(public_path)


def generate_keypair(key_dir=None, key_size=DEFAULT_KEY_SIZE, force=False, passphrase=None):
    """Create an RSA signing keypair.

    Refuses to overwrite an existing private key unless forced: replacing it
    makes every certificate previously issued by this installation
    unverifiable.
    """
    key_dir = key_dir or DEFAULT_KEY_DIR
    private_path, public_path = key_paths(key_dir)

    if os.path.exists(private_path) and not force:
        raise FileExistsError(
            f"A signing key already exists at {private_path}. Replacing it will "
            "make every certificate previously issued by this installation "
            "impossible to verify. Pass force=True only if that is intended."
        )

    os.makedirs(key_dir, exist_ok=True)
    private_key = rsa.generate_private_key(
        public_exponent=65537, key_size=key_size, backend=default_backend()
    )

    if passphrase:
        encryption = serialization.BestAvailableEncryption(passphrase.encode("utf-8"))
    else:
        encryption = serialization.NoEncryption()

    with open(private_path, "wb") as handle:
        handle.write(
            private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=encryption,
            )
        )
    try:
        os.chmod(private_path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass

    with open(public_path, "wb") as handle:
        handle.write(
            private_key.public_key().public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

    return private_path, public_path, fingerprint(private_key.public_key())


def load_private_key(path=None, passphrase=None):
    path = path or key_paths()[0]
    with open(path, "rb") as handle:
        return serialization.load_pem_private_key(
            handle.read(),
            password=passphrase.encode("utf-8") if passphrase else None,
            backend=default_backend(),
        )


def load_public_key(path=None):
    path = path or key_paths()[1]
    with open(path, "rb") as handle:
        return serialization.load_pem_public_key(handle.read(), backend=default_backend())


def fingerprint(public_key):
    """SHA-256 over the DER SubjectPublicKeyInfo, formatted in colon pairs."""
    der = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    digest = hashlib.sha256(der).hexdigest()
    return ":".join(digest[i : i + 4] for i in range(0, len(digest), 4))


def sign_data(private_key, data):
    return private_key.sign(data, _PSS, hashes.SHA256())


def verify_signature(public_key, signature, data):
    try:
        public_key.verify(signature, data, _PSS, hashes.SHA256())
        return True
    except InvalidSignature:
        return False
