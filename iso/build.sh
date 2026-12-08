#!/bin/bash
# Build the ByteShift live ISO with Debian live-build.
#
#   sudo ./iso/build.sh
#   sudo ./iso/build.sh --distribution trixie --output /srv/isos
#
# Produces a hybrid BIOS/UEFI ISO that boots straight into ByteShift running as
# root, with no desktop environment and nothing auto-mounted.

set -euo pipefail

ISO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${ISO_DIR}/.." && pwd)"

DISTRIBUTION="bookworm"
ARCHITECTURE="amd64"
OUTPUT_DIR="${ISO_DIR}/out"
BUILD_DIR="${ISO_DIR}/build"
KEEP_BUILD=0

usage() {
    sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    cat <<'EOF'

Options:
  --distribution NAME   Debian suite to build from (default: bookworm)
  --architecture ARCH   Target architecture (default: amd64)
  --output DIR          Where to place the finished ISO (default: iso/out)
  --keep-build          Do not delete the build tree afterwards
  -h, --help            Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --distribution) DISTRIBUTION="$2"; shift 2 ;;
        --architecture) ARCHITECTURE="$2"; shift 2 ;;
        --output)       OUTPUT_DIR="$2";   shift 2 ;;
        --keep-build)   KEEP_BUILD=1;      shift ;;
        -h|--help)      usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

die() { echo "error: $*" >&2; exit 1; }
note() { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }

[[ ${EUID} -eq 0 ]] || die "live-build must run as root. Re-run with sudo."
command -v lb >/dev/null 2>&1 || die \
    "live-build is not installed. Install it with: sudo apt install live-build"

for tool in tar xorriso; do
    command -v "${tool}" >/dev/null 2>&1 || die "${tool} is required but not installed."
done

# Version identifies which build sanitized which drive, so it goes in the image.
BUILD_DATE="$(date -u +%Y-%m-%d)"
BUILD_STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
ISO_VERSION="$(date -u +%Y.%m.%d)"
if GIT_COMMIT="$(git -C "${PROJECT_ROOT}" rev-parse --short HEAD 2>/dev/null)"; then
    if ! git -C "${PROJECT_ROOT}" diff-index --quiet HEAD -- 2>/dev/null; then
        GIT_COMMIT="${GIT_COMMIT}-dirty"
    fi
else
    GIT_COMMIT="unknown"
fi

ISO_NAME="byteshift-${ISO_VERSION}-${GIT_COMMIT}-${ARCHITECTURE}.iso"

note "ByteShift live ISO"
echo "  distribution : ${DISTRIBUTION}"
echo "  architecture : ${ARCHITECTURE}"
echo "  version      : ${ISO_VERSION}"
echo "  git commit   : ${GIT_COMMIT}"
echo "  output       : ${OUTPUT_DIR}/${ISO_NAME}"

if [[ "${GIT_COMMIT}" == *-dirty ]]; then
    echo
    echo "  WARNING: the working tree has uncommitted changes. This ISO will not"
    echo "           be reproducible from the recorded commit alone."
fi

note "Preparing build tree"
rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}" "${OUTPUT_DIR}"
cp -r "${ISO_DIR}/config" "${BUILD_DIR}/config"
cd "${BUILD_DIR}"

note "Configuring live-build"
lb config \
    --distribution "${DISTRIBUTION}" \
    --architectures "${ARCHITECTURE}" \
    --linux-flavours "${ARCHITECTURE}" \
    --binary-images iso-hybrid \
    --archive-areas "main contrib non-free non-free-firmware" \
    --debian-installer none \
    --memtest none \
    --apt-indices false \
    --apt-recommends false \
    --firmware-binary false \
    --firmware-chroot true \
    --iso-application "ByteShift" \
    --iso-publisher "ByteShift; NIST SP 800-88 Rev. 1 media sanitization" \
    --iso-volume "BYTESHIFT ${ISO_VERSION}" \
    --bootappend-live "boot=live components quiet splash noeject noswap persistence persistence-encryption=none"

note "Staging the ByteShift application"
APP_DEST="${BUILD_DIR}/config/includes.chroot/opt/byteshift"
mkdir -p "${APP_DEST}"
tar -C "${PROJECT_ROOT}" \
    --exclude='./.git' \
    --exclude='./.venv' \
    --exclude='./iso' \
    --exclude='./reports' \
    --exclude='./keys' \
    --exclude='./ui/reports' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='*.iso' \
    --exclude='*.pdf' \
    -cf - . | tar -C "${APP_DEST}" -xf -

# Read back by src/nist.py so every certificate names the build that issued it.
cat > "${APP_DEST}/BUILD_INFO" <<EOF
iso_version=${ISO_VERSION}
build_date=${BUILD_DATE}
build_stamp=${BUILD_STAMP}
git_commit=${GIT_COMMIT}
distribution=${DISTRIBUTION}
architecture=${ARCHITECTURE}
EOF

echo "  staged $(find "${APP_DEST}" -type f | wc -l) files into /opt/byteshift"

note "Building the image (this takes a while and needs network access)"
lb build

BUILT_ISO="$(find "${BUILD_DIR}" -maxdepth 1 -name 'live-image-*.hybrid.iso' -o -maxdepth 1 -name 'live-image-*.iso' | head -n 1)"
[[ -n "${BUILT_ISO}" ]] || die "live-build finished but produced no ISO. Check the log above."

note "Finalizing"
mv "${BUILT_ISO}" "${OUTPUT_DIR}/${ISO_NAME}"
cd "${OUTPUT_DIR}"
sha256sum "${ISO_NAME}" > "${ISO_NAME}.sha256"

if [[ ${KEEP_BUILD} -eq 0 ]]; then
    rm -rf "${BUILD_DIR}"
fi

note "Done"
echo "  ISO    : ${OUTPUT_DIR}/${ISO_NAME}"
echo "  SHA256 : $(cut -d' ' -f1 "${ISO_NAME}.sha256")"
echo "  Size   : $(du -h "${ISO_NAME}" | cut -f1)"
echo
echo "Write it to a USB stick with:"
echo "  sudo dd if=${OUTPUT_DIR}/${ISO_NAME} of=/dev/sdX bs=4M status=progress conv=fsync"
echo
echo "Then add persistent storage for keys and certificates:"
echo "  sudo ${ISO_DIR}/setup-persistence.sh /dev/sdX"
