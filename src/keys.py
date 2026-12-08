"""Signing key management for sanitization certificates.

Certificates are signed with RSA-PSS/SHA-256. The public key fingerprint is
recorded on every certificate so a verifier can tell which key to check it
against.

A passphrase-protected private key is standard encrypted PKCS#8 (PBES2:
PBKDF2-HMAC-SHA256 at KDF_ROUNDS iterations, AES-256-CBC), readable by OpenSSL.
It is assembled here because the library's own encrypted PEM fixes PBKDF2 at
2048 iterations, and PKCS#12 adds a password MAC at 2048 iterations; either
would let a copied key file be guessed offline far faster than KDF_ROUNDS
implies. The passphrase is never stored: `unlock` keeps the decrypted key in
memory for the running session only.
"""

import base64
import hashlib
import os
import stat

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives import padding as block_padding
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.exceptions import InvalidSignature

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_KEY_DIR = os.path.join(BASE_DIR, "keys")
PRIVATE_KEY_NAME = "private.pem"
PUBLIC_KEY_NAME = "public.pem"
DEFAULT_KEY_SIZE = 4096
KDF_ROUNDS = 600_000
MIN_PASSPHRASE_LENGTH = 12

_PSS = padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH)

# Decrypted keys for this process only, by private key path.
_session = {}


class PassphraseRequired(Exception):
    """The private key is protected and has not been unlocked."""


def key_paths(key_dir=None):
    key_dir = key_dir or DEFAULT_KEY_DIR
    return (
        os.path.join(key_dir, PRIVATE_KEY_NAME),
        os.path.join(key_dir, PUBLIC_KEY_NAME),
    )


def keys_exist(key_dir=None):
    private_path, public_path = key_paths(key_dir)
    return os.path.isfile(private_path) and os.path.isfile(public_path)


def is_protected(path=None):
    """Whether the private key needs a passphrase to be used."""
    path = path or key_paths()[0]
    with open(path, "rb") as handle:
        return b"ENCRYPTED" in handle.read(64)


# --- encrypted PKCS#8 (RFC 5958 / RFC 8018 PBES2) ---------------------------

_OID_PBES2 = "1.2.840.113549.1.5.13"
_OID_PBKDF2 = "1.2.840.113549.1.5.12"
_OID_HMAC_SHA256 = "1.2.840.113549.2.9"
_OID_AES256_CBC = "2.16.840.1.101.3.4.1.42"


def _der(tag, content):
    length = len(content)
    if length < 0x80:
        header = bytes([length])
    else:
        encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
        header = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + header + content


def _sequence(*parts):
    return _der(0x30, b"".join(parts))


def _oid(dotted):
    numbers = [int(n) for n in dotted.split(".")]
    body = bytearray([40 * numbers[0] + numbers[1]])
    for number in numbers[2:]:
        chunk = [number & 0x7F]
        number >>= 7
        while number:
            chunk.append(0x80 | (number & 0x7F))
            number >>= 7
        body.extend(reversed(chunk))
    return _der(0x06, bytes(body))


def _integer(value):
    return _der(0x02, value.to_bytes(value.bit_length() // 8 + 1, "big"))


def _encrypt_pkcs8(private_key, passphrase):
    plain = private_key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    salt, iv = os.urandom(16), os.urandom(16)
    key = PBKDF2HMAC(hashes.SHA256(), 32, salt, KDF_ROUNDS).derive(passphrase.encode("utf-8"))
    padder = block_padding.PKCS7(128).padder()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(padder.update(plain) + padder.finalize()) + encryptor.finalize()

    algorithm = _sequence(
        _oid(_OID_PBES2),
        _sequence(
            _sequence(
                _oid(_OID_PBKDF2),
                _sequence(
                    _der(0x04, salt),
                    _integer(KDF_ROUNDS),
                    _sequence(_oid(_OID_HMAC_SHA256), b"\x05\x00"),
                ),
            ),
            _sequence(_oid(_OID_AES256_CBC), _der(0x04, iv)),
        ),
    )
    body = base64.encodebytes(_sequence(algorithm, _der(0x04, ciphertext))).replace(b"\n", b"")
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    return (
        b"-----BEGIN ENCRYPTED PRIVATE KEY-----\n"
        + b"\n".join(lines)
        + b"\n-----END ENCRYPTED PRIVATE KEY-----\n"
    )


def is_unlocked(key_dir=None):
    path = key_paths(key_dir)[0]
    return path in _session or not is_protected(path)


def unlock(passphrase, key_dir=None):
    """Decrypt the private key for this session. Raises ValueError if wrong."""
    path = key_paths(key_dir)[0]
    _session[path] = load_private_key(path, passphrase)


def lock():
    _session.clear()


def generate_keypair(key_dir=None, key_size=DEFAULT_KEY_SIZE, force=False, passphrase=None):
    """Create an RSA signing keypair, protected when a passphrase is given.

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
        data = _encrypt_pkcs8(private_key, passphrase)
    else:
        data = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    _session.pop(private_path, None)

    with open(private_path, "wb") as handle:
        handle.write(data)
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
    """Read a private key from disk. Raises ValueError on a wrong passphrase."""
    path = path or key_paths()[0]
    if is_protected(path) and not passphrase:
        raise PassphraseRequired(f"{path} is protected; a passphrase is required to use it.")
    password = passphrase.encode("utf-8") if passphrase else None
    with open(path, "rb") as handle:
        data = handle.read()
    try:
        return serialization.load_pem_private_key(data, password=password, backend=default_backend())
    except ValueError:
        raise ValueError("Wrong passphrase for the signing key.") from None


def signing_key(path=None, passphrase=None):
    """The key to sign with: the unlocked session key, or one loaded from disk."""
    path = path or key_paths()[0]
    if passphrase is None and path in _session:
        return _session[path]
    return load_private_key(path, passphrase)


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
