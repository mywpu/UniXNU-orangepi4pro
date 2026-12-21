#!/usr/bin/env python3
"""Assemble a single Rufus-flashable microSD card image for Orange Pi 4 Pro (Allwinner A733):
  - LBA 0 (512 B): MBR (msdos) partition table (avoids Allwinner BROM LBA 16 conflict with GPT)
  - LBA 16 (8 KiB): Mainline 64-bit U-Boot v2026.07 + SPL + TF-A BL31 (u-boot-sunxi-with-spl.bin)
  - LBA 32768 (16 MiB): Bootable FAT32 EFI System Partition (type 0xef) containing:
      EFI/BOOT/BOOTAA64.EFI, EFI/UniXNU/{UniXNU.efi,unixnu.toml,Payloads/*}, and boot.scr
"""
import argparse
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

SPL_OFFSET = 8 * 1024           # 8 KiB (LBA 16, Allwinner BROM SD boot offset)
PART_OFFSET_MIB = 16            # 16 MiB (LBA 32768, leaves plenty of room for SPL + U-Boot)
PART_OFFSET_SECTORS = PART_OFFSET_MIB * 2048
SECTOR_SIZE = 512


def run(cmd: list[str], *, input_text: str | None = None, env=None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, input=input_text, text=(input_text is not None), check=True, env=env)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--uboot-spl", type=Path, required=True, help="Path to u-boot-sunxi-with-spl.bin")
    ap.add_argument("--esp-zip", type=Path, required=True, help="Path to orangepi4pro-macos27-uefi-esp.zip")
    ap.add_argument("--boot-scr", type=Path, required=True, help="Path to compiled boot.scr")
    ap.add_argument("--output", type=Path, required=True, help="Output raw .img path")
    ap.add_argument("--total-mib", type=int, default=256, help="Total SD card image size in MiB")
    args = ap.parse_args()

    uboot_bytes = args.uboot_spl.read_bytes()
    part_offset_bytes = PART_OFFSET_MIB * 1024 * 1024
    if SPL_OFFSET + len(uboot_bytes) >= part_offset_bytes:
        raise SystemExit(
            f"u-boot-sunxi-with-spl.bin ({len(uboot_bytes)} bytes) overflows before partition start ({part_offset_bytes} bytes)"
        )

    out = args.output.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    total_bytes = args.total_mib * 1024 * 1024
    part_sectors = (total_bytes // SECTOR_SIZE) - PART_OFFSET_SECTORS

    # 1. Allocate blank raw SD image
    with out.open("wb") as f:
        f.truncate(total_bytes)

    # 2. Write MBR (msdos) partition table with one bootable FAT32 EFI partition (0xef)
    sfdisk_script = (
        "label: dos\n"
        "unit: sectors\n"
        f"start={PART_OFFSET_SECTORS}, size={part_sectors}, type=ef, bootable\n"
    )
    run(["sfdisk", str(out)], input_text=sfdisk_script)

    # 3. Write u-boot-sunxi-with-spl.bin at 8 KiB (LBA 16) without touching MBR (LBA 0)
    with out.open("r+b") as f:
        f.seek(SPL_OFFSET)
        f.write(uboot_bytes)

    # 4. Format Partition 1 as FAT32 and populate EFI/ + boot.scr using mtools (no root mount needed)
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    target = f"{out}@@{PART_OFFSET_MIB}M"
    run(["mformat", "-i", target, "-F", "-v", "OPI4MAC", "::"], env=env)

    with tempfile.TemporaryDirectory(prefix="opi4pro-sd-") as tmp:
        stage = Path(tmp)
        with zipfile.ZipFile(args.esp_zip, "r") as zf:
            zf.extractall(stage)
        efi_dir = stage / "EFI"
        if not (efi_dir / "BOOT" / "BOOTAA64.EFI").is_file():
            raise SystemExit("ESP zip missing EFI/BOOT/BOOTAA64.EFI")
        run(["mcopy", "-i", target, "-s", str(efi_dir), "::/"], env=env)
        run(["mcopy", "-i", target, str(args.boot_scr), "::/boot.scr"], env=env)

    # 5. Verify partition table & FAT32 contents
    run(["sfdisk", "-l", str(out)])
    run(["mdir", "-i", target, "-/", "::/"], env=env)
    print(f"Built Rufus-flashable SD image: {out} ({out.stat().st_size >> 20} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
