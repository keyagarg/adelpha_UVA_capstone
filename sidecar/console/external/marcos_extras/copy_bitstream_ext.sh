
#!/bin/bash
# Vlad Negnevitsky, October 2020
# Modified to support custom bitstream filenames
# Modified to prompt for IP address in terminal

set -o pipefail

# --------------------------------------------------
# Check arguments
# --------------------------------------------------

if [[ "$#" -lt 1 || "$#" -gt 2 || \
      ( "$1" != "rp-125" && "$1" != "rp-122" ) ]]; then

    echo "Usage: ./copy_bitstream_ext.sh DEVICE [BITSTREAM]"
    echo "DEVICE: rp-122 or rp-125"
    echo "BITSTREAM: optional custom .bit filename"
    echo
    echo "Example:"
    echo "   ./copy_bitstream_ext.sh rp-122"
    echo "   ./copy_bitstream_ext.sh rp-122 marcos_fpga_ext2.bit"
    exit 1
fi

DEVICE="$1"
BITSTREAM="${2:-marcos_fpga_${DEVICE}.bit}"

# --------------------------------------------------
# Ask for IP address
# --------------------------------------------------

echo
read -r -p "Enter Red Pitaya IP address: " IP

if [[ ! "$IP" =~ ^[0-9a-fA-F:.]+$ ]]; then
    echo "ERROR: Invalid IP address."
    exit 1
fi

echo
echo "=========================================="
echo "Red Pitaya: $IP"
echo "Device:     $DEVICE"
echo "Bitstream:  $BITSTREAM"
echo "=========================================="

# --------------------------------------------------
# Check local files
# --------------------------------------------------

if [[ ! -f "readme.org" ]]; then
    echo "ERROR: readme.org not found."
    exit 1
fi

if [[ ! -f "$BITSTREAM" ]]; then
    echo "ERROR: Bitstream not found: $BITSTREAM"
    exit 1
fi

# --------------------------------------------------
# SSH configuration
# --------------------------------------------------

SSH=(ssh -o ConnectTimeout=3 -o ConnectionAttempts=1)
SCP=(scp -o ConnectTimeout=3 -o ConnectionAttempts=1)

# --------------------------------------------------
# Check SSH connection quickly
# --------------------------------------------------

echo
echo "Checking connection to $IP..."

if ! "${SSH[@]}" "root@$IP" "echo Connected" >/dev/null 2>&1; then
    echo
    echo "ERROR: Cannot connect to Red Pitaya at $IP."
    echo "Check that the board is powered on and reachable."
    exit 1
fi

echo "Connection successful!"

# --------------------------------------------------
# Decide which SCP command to use
# --------------------------------------------------

echo
echo "Checking SCP compatibility..."

if ! "${SCP[@]}" readme.org "root@$IP:/tmp/readme.org" \
    >/dev/null 2>&1; then

    echo "Using legacy SCP mode..."
    SCP=(scp -O -o ConnectTimeout=3 -o ConnectionAttempts=1)
else
    echo "Using standard SCP mode..."
fi

# Check SCP works
if ! "${SCP[@]}" readme.org "root@$IP:/tmp/readme.org" \
    >/dev/null 2>&1; then

    echo "ERROR: SCP command does not work."
    exit 1
fi

# --------------------------------------------------
# Identify Red Pitaya Linux image
# --------------------------------------------------

echo
echo "Identifying Red Pitaya Linux image..."

rp_uname=$("${SSH[@]}" "root@$IP" "uname -n") || {
    echo "ERROR: Could not identify Red Pitaya image."
    exit 1
}

# --------------------------------------------------
# OCRA LINUX
# --------------------------------------------------

if [[ "$rp_uname" == "redpitaya" ]]; then

    echo
    echo "Writing bitstream to FPGA, Ocra Linux image"

    if [[ ! -f "${BITSTREAM%.bit}.dtbo" ]]; then
        echo "ERROR: Device tree overlay not found:"
        echo "${BITSTREAM%.bit}.dtbo"
        exit 1
    fi

    "${SCP[@]}" "$BITSTREAM" \
        "root@$IP:/lib/firmware/marcos_fpga.bit.bin" || exit 1

    "${SCP[@]}" "${BITSTREAM%.bit}.dtbo" \
        "root@$IP:/lib/firmware/marcos_fpga.dtbo" || exit 1

    echo
    echo "(You should see a blue light appear)..."

    "${SSH[@]}" "root@$IP" <<'EOF'
#!/bin/bash

if [ -d /sys/kernel/config/device-tree/overlays/full ]; then
    rmdir /sys/kernel/config/device-tree/overlays/full
fi

echo 0 > /sys/class/fpga_manager/fpga0/flags

mkdir /sys/kernel/config/device-tree/overlays/full
echo -n "marcos_fpga.dtbo" > /sys/kernel/config/device-tree/overlays/full/path
EOF

# --------------------------------------------------
# STANDARD RED PITAYA LINUX
# --------------------------------------------------

else

    echo
    echo "Writing bitstream to FPGA, standard Red Pitaya Linux image"
    echo "(You should see a blue light appear)..."

    "${SCP[@]}" "$BITSTREAM" \
        "root@$IP:/tmp/marcos_fpga.bit" || exit 1

    "${SSH[@]}" "root@$IP" <<'EOF'
cat /tmp/marcos_fpga.bit > /dev/xdevcfg
rm /tmp/marcos_fpga.bit
EOF

fi

echo
echo "=========================================="
echo "       BITSTREAM UPLOAD COMPLETE"
echo "=========================================="
echo "Red Pitaya: $IP"
echo "Bitstream:  $BITSTREAM"

echo
echo "Connecting to Red Pitaya..."
echo

ssh -o ConnectTimeout=3 -o ConnectionAttempts=1 "root@$IP"
