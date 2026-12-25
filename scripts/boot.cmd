# U-Boot auto-boot script for Orange Pi 4 Pro (Allwinner A733) UniXNU macOS 27.3
# Compiled with: mkimage -C none -A arm64 -T script -d scripts/boot.cmd boot.scr
gpio set PB6
setenv stdout serial,vidconsole
setenv stderr serial,vidconsole

echo "=== Orange Pi 4 Pro (Allwinner A733) UniXNU macOS 27.3 UEFI Boot ==="

if test -z "${devtype}"; then setenv devtype mmc; fi
if test -z "${devnum}"; then setenv devnum 0; fi
if test -z "${distro_bootpart}"; then setenv distro_bootpart 1; fi
if test -z "${kernel_addr_r}"; then setenv kernel_addr_r 0x42000000; fi

mmc dev ${devnum}
echo "Loading EFI/BOOT/BOOTAA64.EFI from ${devtype} ${devnum}:${distro_bootpart}..."
if load ${devtype} ${devnum}:${distro_bootpart} ${kernel_addr_r} EFI/BOOT/BOOTAA64.EFI; then
    echo "Starting UniXNU.efi via UEFI bootefi..."
    bootefi ${kernel_addr_r} ${fdtcontroladdr}
fi

echo "ERROR: Failed to load EFI/BOOT/BOOTAA64.EFI from ${devtype} ${devnum}:${distro_bootpart}"
mmc info
ls ${devtype} ${devnum}:${distro_bootpart} /
