#!/bin/bash
# Add a persistence partition to a USB stick already written with the ByteShift
# ISO, so signing keys and issued certificates survive a reboot.
#
#   sudo ./iso/setup-persistence.sh /dev/sdX
#
# The live image itself stays read-only and reproducible; only /opt/byteshift/keys
# and /opt/byteshift/reports are persisted.

set -euo pipefail

CONFIRM_PHRASE="PERSIST"
LABEL="persistence"

die() { echo "error: $*" >&2; exit 1; }
note() { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }

[[ $# -eq 1 ]] || die "usage: $0 /dev/sdX   (the whole device, not a partition)"
DEVICE="$1"

[[ ${EUID} -eq 0 ]] || die "This script must run as root."
[[ -b "${DEVICE}" ]] || die "${DEVICE} is not a block device."

for tool in parted mkfs.ext4 blkid lsblk partprobe; do
    command -v "${tool}" >/dev/null 2>&1 || die "${tool} is required but not installed."
done

# --- Safety checks --------------------------------------------------------

if lsblk -nro TYPE "${DEVICE}" | head -n1 | grep -qv '^disk$'; then
    die "${DEVICE} is not a whole disk. Pass the device, not a partition."
fi

ROOT_SOURCE="$(findmnt -n -o SOURCE / || true)"
ROOT_DISK="$(lsblk -no PKNAME "${ROOT_SOURCE}" 2>/dev/null | head -n1 || true)"
if [[ -n "${ROOT_DISK}" && "/dev/${ROOT_DISK}" == "${DEVICE}" ]]; then
    die "${DEVICE} hosts the running root filesystem. Refusing."
fi

MOUNTED="$(lsblk -nro MOUNTPOINT "${DEVICE}" | grep -v '^$' || true)"
if [[ -n "${MOUNTED}" ]]; then
    echo "The following filesystems on ${DEVICE} are mounted:" >&2
    echo "${MOUNTED}" | sed 's/^/  /' >&2
    die "Unmount them first."
fi

# The stick must already carry the ByteShift image; this script adds to it
# rather than creating it, and must not be pointed at an unrelated disk.
if ! blkid -o value -s LABEL "${DEVICE}"* 2>/dev/null | grep -qi 'BYTESHIFT'; then
    echo "warning: no BYTESHIFT volume label found on ${DEVICE}." >&2
    echo "         Write the ISO first with:" >&2
    echo "           sudo dd if=byteshift-*.iso of=${DEVICE} bs=4M status=progress conv=fsync" >&2
    die "Refusing to modify a device that does not carry the ByteShift image."
fi

if blkid -o value -s LABEL "${DEVICE}"* 2>/dev/null | grep -qx "${LABEL}"; then
    die "${DEVICE} already has a '${LABEL}' partition. Nothing to do."
fi

# --- Plan -----------------------------------------------------------------

note "Target device"
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT "${DEVICE}"

# parted's machine-readable output marks free regions with a trailing "free;".
FREE_LINE="$(parted -m -s "${DEVICE}" unit MiB print free 2>/dev/null \
    | awk -F: '$NF ~ /free;/ {print}' | tail -n1 || true)"
[[ -n "${FREE_LINE}" ]] || die "No free space found on ${DEVICE}."

START="$(echo "${FREE_LINE}" | cut -d: -f2 | tr -d 'MiB')"
END="$(echo "${FREE_LINE}" | cut -d: -f3 | tr -d 'MiB')"
SIZE="$(echo "${FREE_LINE}" | cut -d: -f4 | tr -d 'MiB')"

awk "BEGIN{exit !(${SIZE} < 64)}" && die \
    "Only ${SIZE} MiB free on ${DEVICE}; need at least 64 MiB. Use a larger stick."

note "Plan"
echo "  Create a partition of ${SIZE} MiB (${START} MiB -> ${END} MiB)"
echo "  Format it ext4, label '${LABEL}'"
echo "  Persist: /opt/byteshift/keys and /opt/byteshift/reports"
echo
echo "  Existing partitions on ${DEVICE} are NOT modified."
echo
read -r -p "Type ${CONFIRM_PHRASE} to proceed: " REPLY_TEXT
[[ "${REPLY_TEXT}" == "${CONFIRM_PHRASE}" ]] || die "Cancelled."

# --- Create ---------------------------------------------------------------

note "Creating partition"
parted -s -a optimal "${DEVICE}" mkpart primary ext4 "${START}MiB" "${END}MiB"
partprobe "${DEVICE}"
sleep 2

# nvme0n1 -> nvme0n1p3, sdb -> sdb3
PART_NUM="$(parted -m -s "${DEVICE}" print | tail -n1 | cut -d: -f1)"
if [[ "${DEVICE}" =~ [0-9]$ ]]; then
    PARTITION="${DEVICE}p${PART_NUM}"
else
    PARTITION="${DEVICE}${PART_NUM}"
fi
[[ -b "${PARTITION}" ]] || die "Expected new partition ${PARTITION} but it does not exist."

note "Formatting ${PARTITION}"
mkfs.ext4 -q -L "${LABEL}" "${PARTITION}"

note "Writing persistence configuration"
MOUNT_POINT="$(mktemp -d)"
cleanup() { umount "${MOUNT_POINT}" 2>/dev/null || true; rmdir "${MOUNT_POINT}" 2>/dev/null || true; }
trap cleanup EXIT

mount "${PARTITION}" "${MOUNT_POINT}"

# live-boot reads this at boot and binds each listed directory from `source`.
cat > "${MOUNT_POINT}/persistence.conf" <<'EOF'
/opt/byteshift/keys source=byteshift/keys
/opt/byteshift/reports source=byteshift/reports
EOF

mkdir -p "${MOUNT_POINT}/byteshift/keys" "${MOUNT_POINT}/byteshift/reports"
chmod 700 "${MOUNT_POINT}/byteshift/keys"
sync

note "Done"
echo "  Persistence partition : ${PARTITION} (label '${LABEL}')"
echo "  Persisted paths       : /opt/byteshift/keys, /opt/byteshift/reports"
echo
echo "Boot the stick, then generate the lab signing key once:"
echo "  /opt/byteshift/.venv/bin/python /opt/byteshift/tools/generate_keys.py"
echo
echo "Back that private key up somewhere off the stick. If the stick is lost or"
echo "the key is replaced, every certificate it signed becomes unverifiable."
