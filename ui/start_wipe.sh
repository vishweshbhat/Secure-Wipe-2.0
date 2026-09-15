#!/bin/bash
# Launch ByteShift. Raw device sanitization needs root; file wipes do not.
set -e
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
exec "$PYTHON" main.py "$@"
