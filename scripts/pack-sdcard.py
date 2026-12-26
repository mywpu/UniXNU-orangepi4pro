#!/usr/bin/env python3
"""Assemble a single Rufus-flashable microSD card image for Orange Pi 4 Pro (Allwinner A733):

EDK2 UEFI mode (--boot0 + --boot-package, default):
  - LBA 0 (512 B): MBR (msdos) partition table (avoids Allwinner BROM LBA 16 conflict with GPT)
  - LBA 16 (8 KiB): Official Orange Pi 4 Pro boot0_sdcard_a733.fex (4/6/8/12/16 GB LPDDR5 SPL)
  - LBA 32800 (16,400 KiB): edk2-a733-boot_package.fex (BL31 + SCP + 64-bit TianoCore EDK2 UEFI)
  - LBA 65536 (32 MiB): Bootable FAT32 EFI System Partition (type 0xef) containing EFI/BOOT/BOOTAA64.EFI

Legacy U-Boot mode (--uboot-spl):
  - LBA 16 (8 KiB): u-boot-sunxi-with-spl.bin
  - LBA 32768 (16 MiB): Bootable FAT32 EFI System Partition (type 0xef) + boot.scr
"""
import argparse
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

BOOT0_OFFSET = 8 * 1024                 # 8 KiB (LBA 16, Allwinner BROM SD boot offset)
BOOT_PACKAGE_OFFSET = 32800 * 512       # 16,400 KiB (LBA 32800 = bs=8k seek=2050)
SECTOR_SIZE = 512


def run(cmd: list[str], *, input_text: str | None = None, env=None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, input=input_text, text=(input_text is not None), check=True, env=env)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--boot0", type=Path, help="Path to official boot0_sdcard_a733.fex (written at 8 KiB)")
    ap.add_argument("--boot-package", type=Path, help="Path to edk2-a733-boot_package.fex (written at LBA 32800)")
    ap.add_argument("--uboot-spl", type=Path, help="Legacy path to u-boot-sunxi-with-spl.bin (written at 8 KiB)")
    ap.add_argument("--esp-zip", type=Path, required=True, help="Path to orangepi4pro-macos27-uefi-esp.zip")
    ap.add_argument("--boot-scr", type=Path, help="Optional U-Boot boot.scr (not required for EDK2 UEFI)")
    ap.add_argument("--output", type=Path, required=True, help="Output raw .img path")
    ap.add_argument("--total-mib", type=int, default=272, help="Total SD card image size in MiB")
    args = ap.parse_args()

    use_edk2 = args.boot0 is not None or args.boot_package is not None
    if use_edk2:
        if not (args.boot0 and args.boot_package):
            raise SystemExit("Both --boot0 and --boot-package are required in EDK2 mode")
        part_offset_mib = 32
        boot0_bytes = args.boot0.read_bytes()
        pkg_bytes = args.boot_package.read_bytes()
        if BOOT0_OFFSET + len(boot0_bytes) > BOOT_PACKAGE_OFFSET:
            raise SystemExit(f"boot0 ({len(boot0_bytes)} B) overlaps boot_package at {BOOT_PACKAGE_OFFSET}")
        if BOOT_PACKAGE_OFFSET + len(pkg_bytes) > part_offset_mib * 1024 * 1024:
            raise SystemExit(f"boot_package ({len(pkg_bytes)} B) overflows before {part_offset_mib} MiB ESP")
    else:
        if not args.uboot_spl:
            raise SystemExit("Provide either (--boot0 and --boot-package) or --uboot-spl")
        part_offset_mib = 16
        uboot_bytes = args.uboot_spl.read_bytes()
        if BOOT0_OFFSET + len(uboot_bytes) >= part_offset_mib * 1024 * 1024:
            raise SystemExit(f"u-boot-sunxi-with-spl.bin ({len(uboot_bytes)} B) overflows before {part_offset_mib} MiB")

    part_offset_sectors = part_offset_mib * 2048
    out = args.output.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    total_bytes = args.total_mib * 1024 * 1024
    part_sectors = (total_bytes // SECTOR_SIZE) - part_offset_sectors

    # 1. Allocate blank raw SD image
    with out.open("wb") as f:
        f.truncate(total_bytes)

    # 2. Write MBR (msdos) partition table with one bootable FAT32 LBA partition (0x0c)
    # Using 0x0c instead of 0xef lets Windows Explorer mount OPI4MAC automatically (for reading DARWINBOOT.LOG)
    # while EDK2 UEFI still boots EFI/BOOT/BOOTAA64.EFI cleanly.
    sfdisk_script = (
        "label: dos\n"
        "unit: sectors\n"
        f"start={part_offset_sectors}, size={part_sectors}, type=0c, bootable\n"
    )
    run(["sfdisk", str(out)], input_text=sfdisk_script)

    # 3. Write bootloader firmware without touching MBR (LBA 0)
    with out.open("r+b") as f:
        if use_edk2:
            f.seek(BOOT0_OFFSET)
            f.write(boot0_bytes)
            f.seek(BOOT_PACKAGE_OFFSET)
            f.write(pkg_bytes)
            print(f"Wrote boot0 ({len(boot0_bytes)} B) at 8 KiB & boot_package ({len(pkg_bytes)} B) at LBA 32800")
        else:
            f.seek(BOOT0_OFFSET)
            f.write(uboot_bytes)
            print(f"Wrote u-boot-sunxi-with-spl.bin ({len(uboot_bytes)} B) at 8 KiB")

    # 4. Format Partition 1 as FAT32 and populate EFI/ (+ optional boot.scr) using mtools
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    target = f"{out}@@{part_offset_mib}M"
    run(["mformat", "-i", target, "-F", "-v", "OPI4MAC", "::"], env=env)

    with tempfile.TemporaryDirectory(prefix="opi4pro-sd-") as tmp:
        stage = Path(tmp)
        with zipfile.ZipFile(args.esp_zip, "r") as zf:
            zf.extractall(stage)
        efi_dir = stage / "EFI"
        if not (efi_dir / "BOOT" / "BOOTAA64.EFI").is_file():
            raise SystemExit("ESP zip missing EFI/BOOT/BOOTAA64.EFI")
        run(["mcopy", "-i", target, "-s", str(efi_dir), "::/"], env=env)
        if args.boot_scr and args.boot_scr.is_file():
            run(["mcopy", "-i", target, str(args.boot_scr), "::/boot.scr"], env=env)

    # 5. Verify partition table & FAT32 contents
    run(["sfdisk", "-l", str(out)])
    run(["mdir", "-i", target, "-/", "::/"], env=env)
    print(f"Built Rufus-flashable SD image: {out} ({out.stat().st_size >> 20} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
