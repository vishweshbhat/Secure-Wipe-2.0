"""Create the RSA keypair used to sign sanitization certificates.

    python tools/generate_keys.py
    python tools/generate_keys.py --key-dir D:\\keys --key-size 3072

The private key is protected with a passphrase by default. Anyone who copies
an unprotected key file can sign certificates in your name.
"""

import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.keys import (
    DEFAULT_KEY_DIR,
    DEFAULT_KEY_SIZE,
    KDF_ROUNDS,
    MIN_PASSPHRASE_LENGTH,
    generate_keypair,
)


def _read_passphrase():
    print(
        f"Choose a passphrase of at least {MIN_PASSPHRASE_LENGTH} characters. "
        "Several unrelated words work well.\nIt cannot be recovered if forgotten."
    )
    for _attempt in range(3):
        passphrase = getpass.getpass("Passphrase for the private key: ")
        if len(passphrase) < MIN_PASSPHRASE_LENGTH:
            print(f"Too short: use at least {MIN_PASSPHRASE_LENGTH} characters.", file=sys.stderr)
            continue
        if passphrase != getpass.getpass("Confirm passphrase: "):
            print("Passphrases did not match. Try again.", file=sys.stderr)
            continue
        return passphrase
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--key-dir", default=DEFAULT_KEY_DIR)
    parser.add_argument("--key-size", type=int, default=DEFAULT_KEY_SIZE, choices=[2048, 3072, 4096])
    parser.add_argument(
        "--no-passphrase",
        action="store_true",
        help="store the private key unencrypted (anyone who copies it can sign as you)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing key (invalidates certificates already issued)",
    )
    args = parser.parse_args()

    passphrase = None
    if not args.no_passphrase:
        passphrase = _read_passphrase()
        if passphrase is None:
            print("No key was created.", file=sys.stderr)
            return 1

    print("Generating the keypair...")
    try:
        private_path, public_path, fingerprint = generate_keypair(
            key_dir=args.key_dir,
            key_size=args.key_size,
            force=args.force,
            passphrase=passphrase,
        )
    except FileExistsError as exc:
        print(f"Refusing to overwrite: {exc}", file=sys.stderr)
        print("Re-run with --force only if you intend to retire the old key.", file=sys.stderr)
        return 1

    print()
    print(f"Private key : {private_path}")
    print(f"Public key  : {public_path}")
    print(f"Fingerprint : {fingerprint}")
    print()
    if passphrase:
        print(f"Protection  : encrypted PKCS#8, AES-256-CBC, PBKDF2-SHA256 x {KDF_ROUNDS:,}")
    else:
        print("Protection  : NONE - anyone who copies the private key can sign as you.")
    print()
    print("Distribute the PUBLIC key to anyone who needs to verify certificates.")
    print("Back up the private key off this machine; it cannot be regenerated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
