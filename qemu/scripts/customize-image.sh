#!/bin/bash
# Armbian userpatches/customize-image.sh hook for Orange Pi 4 Pro UniXNU macOS 27.3 QEMU/KVM image.
set -euo pipefail

RELEASE="$1"
LINUXFAMILY="$2"
BOARD="$3"
BUILD_DESKTOP="$4"

echo "=== [UniXNU-QEMU-KVM] Customizing ${BOARD} (${LINUXFAMILY} / ${RELEASE}) image ==="

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  qemu-system-arm qemu-efi-aarch64 qemu-utils ipxe-qemu \
  mtools python3 novnc websockify curl ca-certificates git

mkdir -p /opt/unixnu/adt /opt/unixnu/esp /opt/unixnu/disks /etc/systemd/system

# Install precompiled UniXNU macOS 27.3 QEMU ESP, ADTs, and scripts
cp -a /tmp/overlay/unixnu/esp/. /opt/unixnu/esp/
cp -a /tmp/overlay/unixnu/adt/. /opt/unixnu/adt/
install -m 755 /tmp/overlay/unixnu/run-macos-qemu.sh /opt/unixnu/run-macos-qemu.sh
install -m 644 /tmp/overlay/unixnu/qemu-esp.img /opt/unixnu/qemu-esp.img

# Systemd unit for browser noVNC access (http://<OPI4PRO_IP>:6080/vnc.html -> localhost:5900)
cat > /etc/systemd/system/unixnu-novnc.service << 'UNIT'
[Unit]
Description=noVNC Web Console for UniXNU macOS 27.3 QEMU
After=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/websockify --web=/usr/share/novnc/ 6080 127.0.0.1:5900
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

# Systemd unit for UniXNU macOS 27.3 QEMU VM
cat > /etc/systemd/system/unixnu-macos.service << 'UNIT'
[Unit]
Description=UniXNU Real-XNU macOS 27.3 QEMU VM (Zero iDroid)
After=network-online.target unixnu-novnc.service
Wants=unixnu-novnc.service

[Service]
Type=simple
Environment=ACCEL=tcg
Environment=RAM_MB=6144
Environment=SMP=4
ExecStart=/opt/unixnu/run-macos-qemu.sh
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

systemctl enable unixnu-novnc.service

# Verify Linux 7.3 kernel config actually has CONFIG_KVM=y
KCFG="$(ls /boot/config-* 2>/dev/null | head -n 1 || true)"
if [ -n "$KCFG" ]; then
  echo "=== [UniXNU-QEMU-KVM] Checking kernel KVM config: $KCFG ==="
  grep -E "^CONFIG_(VIRTUALIZATION|KVM)=" "$KCFG" || true
  if ! grep -q "^CONFIG_KVM=y$" "$KCFG"; then
    echo "ERROR: Built kernel in $KCFG does NOT have CONFIG_KVM=y!" >&2
    exit 1
  fi
fi

# Add informative login MOTD
cat > /etc/update-motd.d/99-unixnu-macos << 'MOTD'
#!/bin/sh
KVM_STATE="unavailable"
[ -e /dev/kvm ] && KVM_STATE="READY (/dev/kvm)"
IP_ADDR=$(hostname -I 2>/dev/null | awk '{print $1}')
echo ""
echo "=================================================================="
echo "  Orange Pi 4 Pro — UniXNU Real-XNU macOS 27.3 QEMU/KVM Host"
echo "  Hardware KVM : ${KVM_STATE}"
echo "  Start macOS  : sudo /opt/unixnu/run-macos-qemu.sh"
echo "  Serial mode  : sudo SERIAL=stdio /opt/unixnu/run-macos-qemu.sh"
echo "  KVM mode     : sudo ACCEL=kvm /opt/unixnu/run-macos-qemu.sh"
echo "  Web VNC      : http://${IP_ADDR:-<OPI4PRO_IP>}:6080/vnc.html"
echo "  Serial log   : tail -f /opt/unixnu/serial.log"
echo "=================================================================="
echo ""
MOTD
chmod 755 /etc/update-motd.d/99-unixnu-macos

apt-get clean
rm -rf /var/lib/apt/lists/*
echo "=== [UniXNU-QEMU-KVM] Image customization complete ==="
