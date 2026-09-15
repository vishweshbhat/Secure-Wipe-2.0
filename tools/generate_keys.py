"""Create the RSA keypair used to sign sanitization certificates.

    python tools/generate_keys.py
    python tools/generate_keys.py --key-dir D:\\keys --key-size 3072
"""

import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.keys import DEFAULT_KEY_DIR, DEFAULT_KEY_SIZE, generate_keypair


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--key-dir", default=DEFAULT_KEY_DIR)
    parser.add_argument("--key-size", type=int, default=DEFAULT_KEY_SIZE, choices=[2048, 3072, 4096])
    parser.add_argument(
        "--passphrase",
        action="store_true",
        help="prompt for a passphrase to encrypt the private key at rest",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing key (invalidates certificates already issued)",
    )
    args = parser.parse_args()

    passphrase = None
    if args.passphrase:
        passphrase = getpass.getpass("Passphrase for the private key: ")
        if passphrase != getpass.getpass("Confirm passphrase: "):
            print("Passphrases did not match.", file=sys.stderr)
            return 1
        if not passphrase:
            passphrase = None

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

    print(f"Private key : {private_path}")
    print(f"Public key  : {public_path}")
    print(f"Fingerprint : {fingerprint}")
    print()
    print("Distribute the PUBLIC key to anyone who needs to verify certificates.")
    print("Keep the private key secret and backed up; it cannot be regenerated.")
    if os.name == "nt":
        print()
        print("On Windows, restrict access to the private key with:")
        print(f'  icacls "{private_path}" /inheritance:r /grant:r "%USERNAME%:R"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
