#!/usr/bin/env bash
# Launch clean real-XNU macOS 27.3 (UniXNU, zero iDroid) inside QEMU on Orange Pi 4 Pro.
#
# Modes:
#   ACCEL=tcg (default) - Full ARMv8.3+ arm64e PAC emulation (-cpu max, 62.5 MHz timer).
#                         Required for arm64e macOS 27.3 on ARMv8.2-A Cortex-A76/A55 without hardware PAC.
#   ACCEL=kvm           - Hardware KVM (-accel kvm -cpu host, 24 MHz Allwinner A733 host timer).
#                         Uses /dev/kvm enabled by mainline 64-bit U-Boot v2026.07 + Linux 7.3.
#
# Access:
#   VNC      : <OPI4PRO_IP>:5900
#   Web VNC  : http://<OPI4PRO_IP>:6080/vnc.html (via unixnu-novnc.service)
#   Serial   : /opt/unixnu/serial.log (or SERIAL=stdio for interactive terminal)
set -euo pipefail

UNIXNU_DIR="${UNIXNU_DIR:-/opt/unixnu}"
ACCEL="${ACCEL:-tcg}"
RAM_MB="${RAM_MB:-6144}"
SMP="${SMP:-4}"
VNC_DISPLAY="${VNC_DISPLAY:-:0}"
SERIAL="${SERIAL:-file}"
AAVMF_CODE="${AAVMF_CODE:-/usr/share/AAVMF/AAVMF_CODE.fd}"

if [ ! -f "$AAVMF_CODE" ]; then
  AAVMF_CODE="/usr/share/qemu-efi-aarch64/QEMU_EFI.fd"
fi
if [ ! -f "$AAVMF_CODE" ]; then
  echo "ERROR: AAVMF UEFI firmware not found. Install qemu-efi-aarch64." >&2
  exit 1
fi

case "$ACCEL" in
  tcg)
    CPU_ARG="max"
    ADT_SRC="$UNIXNU_DIR/adt/kernel-qemu-tcg.adt"
    ACCEL_ARGS=(-accel tcg,thread=multi)
    ;;
  kvm)
    if [ ! -e /dev/kvm ]; then
      echo "ERROR: /dev/kvm not found. Check kernel CONFIG_KVM=y and EL2 boot." >&2
      exit 1
    fi
    CPU_ARG="host"
    ADT_SRC="$UNIXNU_DIR/adt/kernel-qemu-kvm.adt"
    ACCEL_ARGS=(-accel kvm)
    ;;
  *)
    echo "ERROR: Invalid ACCEL='$ACCEL' (expected 'tcg' or 'kvm')." >&2
    exit 1
    ;;
esac

if [ -f "$ADT_SRC" ]; then
  cp -f "$ADT_SRC" "$UNIXNU_DIR/esp/EFI/UniXNU/Payloads/kernel.macho.adt"
fi

# Refresh FAT32 ESP image from /opt/unixnu/esp so the selected ADT is active
if [ ! -f "$UNIXNU_DIR/qemu-esp.img" ] || [ "$ADT_SRC" -nt "$UNIXNU_DIR/qemu-esp.img" ]; then
  truncate -s 192M "$UNIXNU_DIR/qemu-esp.img"
  MTOOLS_SKIP_CHECK=1 mformat -i "$UNIXNU_DIR/qemu-esp.img" -F -v OPI4QEMU ::
  MTOOLS_SKIP_CHECK=1 mcopy -i "$UNIXNU_DIR/qemu-esp.img" -s "$UNIXNU_DIR/esp/EFI" ::/
fi

QEMU_ARGS=(
  -M virt,virtualization=off,secure=off,gic-version=3
  "${ACCEL_ARGS[@]}"
  -cpu "$CPU_ARG"
  -smp "$SMP"
  -m "${RAM_MB}M"
  -bios "$AAVMF_CODE"
  -drive "if=none,id=esp,format=raw,readonly=on,file=$UNIXNU_DIR/qemu-esp.img"
  -device virtio-blk-pci,drive=esp
  -device ramfb
  -device qemu-xhci
  -device usb-kbd
  -global virtio-mmio.force-legacy=false
  -device virtio-tablet-device
  -device virtio-keyboard-device
  -netdev user,id=net0
  -device virtio-net-pci,netdev=net0,romfile=
)

# Optional macOS 27.3 APFS disk images (populated by prepare-macos-disks.sh)
DISK_DIR="$UNIXNU_DIR/disks"
for name in os systemos app; do
  if [ -f "$DISK_DIR/${name}.raw" ]; then
    QEMU_ARGS+=(
      -blockdev "driver=file,node-name=${name},filename=$DISK_DIR/${name}.raw,read-only=on"
      -device "virtio-blk-device,drive=${name}"
    )
  fi
done
if [ -f "$DISK_DIR/data.raw" ]; then
  QEMU_ARGS+=(
    -blockdev "driver=file,node-name=data,filename=$DISK_DIR/data.raw"
    -device "virtio-blk-device,drive=data"
  )
fi

if [ "$SERIAL" = "stdio" ]; then
  QEMU_ARGS+=(-nographic)
else
  QEMU_ARGS+=(-display none -vnc "$VNC_DISPLAY" -serial "file:$UNIXNU_DIR/serial.log")
fi

echo "Starting UniXNU macOS 27.3 QEMU (${ACCEL}, cpu=${CPU_ARG}, smp=${SMP}, ram=${RAM_MB}M)..."
if [ "$SERIAL" != "stdio" ]; then
  echo "  Serial log : $UNIXNU_DIR/serial.log"
  echo "  VNC        : port 5900 (display $VNC_DISPLAY)"
  echo "  Web VNC    : http://$(hostname -I 2>/dev/null | awk '{print $1}'):6080/vnc.html"
fi

exec qemu-system-aarch64 "${QEMU_ARGS[@]}"
