
#!/bin/bash
# Modified to support custom bitstream filenames
# Uploads and programs a custom MaRCoS FPGA bitstream.

if [[ "$#" -lt 2 || "$#" -gt 3 || ( "$2" != "rp-125" && "$2" != "rp-122" ) ]]; then
    echo "Usage: ./copy_bitstream_ext.sh IP DEVICE [BITSTREAM]"
    echo "IP: the IP address of your SDRLab/Red Pitaya"
    echo "DEVICE: rp-122 or rp-125"
    echo "BITSTREAM: optional custom .bit filename"
    echo ""
    echo "Example:"
    echo "  ./copy_bitstream_ext.sh 192.168.1.163 rp-122"
    echo "  ./copy_bitstream_ext.sh 192.168.1.163 rp-122 marcos_fpga_ext2.bit"
    exit 1
fi

IP="$1"
DEVICE="$2"
BITSTREAM="${3:-marcos_fpga_$DEVICE.bit}"

# Check bitstream exists
if [[ ! -f "$BITSTREAM" ]]; then
    echo "ERROR: Bitstream not found: $BITSTREAM"
    exit 1
fi

echo "Copying FPGA bitstream: $BITSTREAM"

# Check SSH connectivity
echo "Checking SSH connection to $IP..."

if ! ssh root@"$IP" "echo Connected"; then
    echo "ERROR: Cannot connect to Red Pitaya at $IP"
    exit 1
fi

# Use legacy SCP protocol for compatibility with older Red Pitaya systems
scp_="scp -O"

# Determine Red Pitaya Linux image
rp_uname=$(ssh root@"$IP" "uname -n") || exit 1

if [[ "$rp_uname" == "redpitaya" ]]; then

    echo "Writing bitstream to FPGA, Ocra Linux image"

    DTBO="${BITSTREAM%.bit}.dtbo"

    if [[ ! -f "$DTBO" ]]; then
        echo "ERROR: Device tree overlay not found: $DTBO"
        exit 1
    fi

    $scp_ "$BITSTREAM" root@"$IP":/lib/firmware/marcos_fpga.bit.bin || exit 1
    $scp_ "$DTBO" root@"$IP":/lib/firmware/marcos_fpga.dtbo || exit 1

    echo "Applying FPGA overlay..."
    echo "(you should see a blue light appear) ..."

    ssh root@"$IP" <<EOF
#!/bin/bash

if [ -d /sys/kernel/config/device-tree/overlays/full ]; then
    rmdir /sys/kernel/config/device-tree/overlays/full
fi

echo 0 > /sys/class/fpga_manager/fpga0/flags

mkdir /sys/kernel/config/device-tree/overlays/full
echo -n "marcos_fpga.dtbo" > /sys/kernel/config/device-tree/overlays/full/path
EOF

else

    echo "Writing bitstream to FPGA, standard Red Pitaya Linux image"
    echo "(you should see a blue light appear) ..."

    $scp_ "$BITSTREAM" root@"$IP":/tmp/marcos_fpga.bit || exit 1

    ssh root@"$IP" <<EOF
cat /tmp/marcos_fpga.bit > /dev/xdevcfg
rm /tmp/marcos_fpga.bit
EOF

fi

echo "FPGA bitstream upload/programming command completed."
