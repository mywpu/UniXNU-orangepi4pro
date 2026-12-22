#!/usr/bin/env python3
"""Merge official Apple macOS 27.3 (26C5035r) APFS volumes from an IPSW directly into
the pure bare-metal UEFI + XNU Orange Pi 4 Pro Rufus-flashable microSD card image.

Resulting MBR layout (msdos — avoids Allwinner A733 BROM SPL at LBA 16):
  - LBA 0 (512 B)         : MBR partition table (4 primary partitions)
  - LBA 16 (8 KiB)        : Mainline 64-bit U-Boot v2026.07 + SPL + TF-A BL31 (preserved)
  - Partition 1 (0xef)    : FAT32 UEFI ESP (boot.scr, UniXNU.efi, DarwinBoot.efi, kernel.macho, kernel.macho.adt)
  - Partition 2 (0xaf)    : macOS OS (APFS volume from IPSW component "OS")
  - Partition 3 (0xaf)    : Cryptex1,SystemOS (optional, if present)
  - Partition 4 (0xaf)    : Cryptex1,AppOS (optional, if present)

Uses Python standard library only (works on Windows, macOS, and Linux — no sfdisk required).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import plistlib
import shutil
import struct
import sys
import zipfile
from pathlib import Path

SECTOR_SIZE = 512
ALIGN_BYTES = 1024 * 1024  # 1 MiB alignment
CHUNK_BYTES = 8 * 1024 * 1024
MBR_SIG_OFFSET = 510
MBR_PART_OFFSET = 446
MBR_PART_SIZE = 16
MBR_TYPE_APPLE_HFS_APFS = 0xAF


def align_up(value: int, align: int = ALIGN_BYTES) -> int:
    return (value + align - 1) // align * align


def chs_lba_end() -> bytes:
    """Standard LBA-mode dummy CHS tuple (0xFE, 0xFF, 0xFF)."""
    return bytes((0xFE, 0xFF, 0xFF))


def read_mbr_entries(mbr: bytearray) -> list[dict]:
    if len(mbr) != SECTOR_SIZE or mbr[MBR_SIG_OFFSET:MBR_SIG_OFFSET + 2] != b"\x55\xAA":
        raise SystemExit("ERROR: Base image does not have a valid MBR boot signature (0x55AA).")
    entries = []
    for i in range(4):
        off = MBR_PART_OFFSET + i * MBR_PART_SIZE
        raw = mbr[off:off + MBR_PART_SIZE]
        boot_flag, ptype = raw[0], raw[4]
        start_lba, sectors = struct.unpack_from("<II", raw, 8)
        entries.append({
            "slot": i + 1,
            "bootable": boot_flag == 0x80,
            "type": ptype,
            "start_lba": start_lba,
            "sectors": sectors,
        })
    return entries


def write_mbr_entry(mbr: bytearray, slot_index_1based: int, start_lba: int, sectors: int, ptype: int, bootable: bool = False) -> None:
    if not (1 <= slot_index_1based <= 4):
        raise ValueError(f"Invalid MBR slot: {slot_index_1based}")
    if start_lba >= (1 << 32) or sectors >= (1 << 32):
        raise SystemExit(
            f"ERROR: Partition {slot_index_1based} exceeds 32-bit MBR LBA limit (2 TiB)."
        )
    off = MBR_PART_OFFSET + (slot_index_1based - 1) * MBR_PART_SIZE
    boot = 0x80 if bootable else 0x00
    entry = struct.pack(
        "<B3sB3sII",
        boot,
        chs_lba_end(),
        ptype,
        chs_lba_end(),
        start_lba,
        sectors,
    )
    mbr[off:off + MBR_PART_SIZE] = entry
    mbr[MBR_SIG_OFFSET:MBR_SIG_OFFSET + 2] = b"\x55\xAA"


def copy_base_image(base_path: Path, out_path: Path) -> int:
    print(f"[1/3] Copying base pure-UEFI image: {base_path} -> {out_path}", flush=True)
    opener = lzma.open if base_path.suffix == ".xz" else open
    total = 0
    with opener(base_path, "rb") as src, out_path.open("wb") as dst:
        while chunk := src.read(CHUNK_BYTES):
            dst.write(chunk)
            total += len(chunk)
    print(f"      Base image size: {total / (1024 * 1024):.1f} MiB", flush=True)
    return total


def select_build_identity(manifest: dict, product: str, device_class: str, build: str) -> dict:
    identities = manifest.get("BuildIdentities", [])
    if not identities:
        raise SystemExit("ERROR: BuildManifest.plist has no BuildIdentities.")
    # Prefer exact Mac17,11 / k114cap Erase identity
    for item in identities:
        info = item.get("Info", {})
        if (
            info.get("DeviceClass") == device_class
            and info.get("RestoreBehavior") == "Erase"
        ):
            return item
    # Fallback: any Erase identity
    for item in identities:
        if item.get("Info", {}).get("RestoreBehavior") == "Erase":
            print(
                f"WARNING: DeviceClass '{device_class}' not found for build "
                f"{manifest.get('ProductBuildVersion')}; using first Erase identity "
                f"({item.get('Info', {}).get('DeviceClass')}).",
                file=sys.stderr,
            )
            return item
    raise SystemExit(
        f"ERROR: Could not find a matching Erase identity for {product} ({device_class}, {build})."
    )


def stream_zip_member(
    archive: zipfile.ZipFile,
    member: str,
    dst,
    label: str,
) -> tuple[int, str]:
    info = archive.getinfo(member)
    print(
        f"      Streaming {label} ({member}, {info.file_size / (1024 * 1024):.1f} MiB)...",
        flush=True,
    )
    digest = hashlib.sha256()
    written = 0
    with archive.open(info, "r") as src:
        while chunk := src.read(CHUNK_BYTES):
            dst.write(chunk)
            digest.update(chunk)
            written += len(chunk)
    if written != info.file_size:
        raise SystemExit(f"ERROR: Incomplete extraction for {member}: {written} != {info.file_size}")
    return written, digest.hexdigest()


def stream_file(path: Path, dst, label: str) -> tuple[int, str]:
    size = path.stat().st_size
    print(f"      Streaming {label} ({path}, {size / (1024 * 1024):.1f} MiB)...", flush=True)
    digest = hashlib.sha256()
    written = 0
    with path.open("rb") as src:
        while chunk := src.read(CHUNK_BYTES):
            dst.write(chunk)
            digest.update(chunk)
            written += len(chunk)
    return written, digest.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--base-img",
        type=Path,
        required=True,
        help="Path to orangepi4pro-macos27-sdcard.img.xz (or decompressed .img)",
    )
    ap.add_argument(
        "--ipsw",
        type=Path,
        help="Path to official Apple UniversalMac_27.3_26C5035r_Restore.ipsw",
    )
    ap.add_argument("--os-dmg", type=Path, help="Optional pre-extracted macOS OS volume image")
    ap.add_argument("--systemos-dmg", type=Path, help="Optional pre-extracted Cryptex1,SystemOS volume image")
    ap.add_argument("--app-dmg", type=Path, help="Optional pre-extracted Cryptex1,AppOS volume image")
    ap.add_argument(
        "--output",
        type=Path,
        default=Path("orangepi4pro-macos27-full-sdcard.img"),
        help="Output merged Rufus-flashable .img path",
    )
    ap.add_argument(
        "--trustcache-dir",
        type=Path,
        help="Optional directory to also extract IPSW TrustCache IM4P files into",
    )
    ap.add_argument("--product", default="Mac17,11")
    ap.add_argument("--device-class", default="k114cap")
    ap.add_argument("--build", default="26C5035r")
    args = ap.parse_args()

    if not args.ipsw and not args.os_dmg:
        ap.error("Provide either --ipsw <UniversalMac_..._Restore.ipsw> or --os-dmg <file>.")
    if not args.base_img.is_file():
        raise SystemExit(f"ERROR: Base image not found: {args.base_img}")

    out_path = args.output.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base_size = copy_base_image(args.base_img, out_path)

    with out_path.open("r+b") as dst:
        dst.seek(0)
        mbr = bytearray(dst.read(SECTOR_SIZE))
        existing = read_mbr_entries(mbr)
        p1 = existing[0]
        if p1["type"] != 0xEF or p1["sectors"] == 0:
            raise SystemExit(
                f"ERROR: Expected Partition 1 to be bootable EFI (0xef), got type=0x{p1['type']:02x}."
            )
        p1_end = (p1["start_lba"] + p1["sectors"]) * SECTOR_SIZE
        cursor = align_up(max(base_size, p1_end))

        print("[2/3] Appending macOS APFS volumes as MBR partitions 2..4...", flush=True)
        report_parts: list[dict] = [{
            "slot": 1,
            "name": "UEFI_ESP",
            "type": "0xef",
            "start_lba": p1["start_lba"],
            "sectors": p1["sectors"],
            "size_bytes": p1["sectors"] * SECTOR_SIZE,
        }]
        trust_extracted: list[str] = []

        if args.ipsw:
            if not args.ipsw.is_file():
                raise SystemExit(f"ERROR: IPSW not found: {args.ipsw}")
            with zipfile.ZipFile(args.ipsw, "r") as zf:
                manifest = plistlib.loads(zf.read("BuildManifest.plist"))
                print(
                    f"      IPSW: {manifest.get('ProductVersion')} ({manifest.get('ProductBuildVersion')})",
                    flush=True,
                )
                identity = select_build_identity(manifest, args.product, args.device_class, args.build)
                id_manifest = identity["Manifest"]

                components = [
                    (2, "OS", False),
                    (3, "Cryptex1,SystemOS", True),
                    (4, "Cryptex1,AppOS", True),
                ]
                for slot, comp_name, optional in components:
                    comp = id_manifest.get(comp_name)
                    if not comp:
                        if optional:
                            continue
                        raise SystemExit(f"ERROR: Required IPSW component missing: {comp_name}")
                    member = comp["Info"]["Path"]
                    dst.seek(cursor)
                    written, sha256 = stream_zip_member(zf, member, dst, comp_name)
                    padded = align_up(written)
                    if padded > written:
                        dst.truncate(cursor + padded)
                    start_lba = cursor // SECTOR_SIZE
                    sectors = padded // SECTOR_SIZE
                    write_mbr_entry(mbr, slot, start_lba, sectors, MBR_TYPE_APPLE_HFS_APFS, bootable=False)
                    report_parts.append({
                        "slot": slot,
                        "name": comp_name,
                        "member": member,
                        "type": f"0x{MBR_TYPE_APPLE_HFS_APFS:02x}",
                        "start_lba": start_lba,
                        "sectors": sectors,
                        "size_bytes": written,
                        "partition_bytes": padded,
                        "sha256": sha256,
                    })
                    cursor += padded

                if args.trustcache_dir:
                    args.trustcache_dir.mkdir(parents=True, exist_ok=True)
                    for tc_name in ("StaticTrustCache", "Cryptex1,SystemTrustCache", "Cryptex1,AppTrustCache"):
                        tc = id_manifest.get(tc_name)
                        if not tc:
                            continue
                        tc_member = tc["Info"]["Path"]
                        tc_out = args.trustcache_dir / Path(tc_member).name
                        with zf.open(tc_member, "r") as src, tc_out.open("wb") as tcf:
                            shutil.copyfileobj(src, tcf)
                        trust_extracted.append(str(tc_out))
                        print(f"      Extracted trust cache: {tc_out}", flush=True)
        else:
            raw_inputs = [
                (2, "OS", args.os_dmg),
                (3, "Cryptex1,SystemOS", args.systemos_dmg),
                (4, "Cryptex1,AppOS", args.app_dmg),
            ]
            for slot, comp_name, path in raw_inputs:
                if not path:
                    continue
                if not path.is_file():
                    raise SystemExit(f"ERROR: Volume file not found: {path}")
                dst.seek(cursor)
                written, sha256 = stream_file(path, dst, comp_name)
                padded = align_up(written)
                if padded > written:
                    dst.truncate(cursor + padded)
                start_lba = cursor // SECTOR_SIZE
                sectors = padded // SECTOR_SIZE
                write_mbr_entry(mbr, slot, start_lba, sectors, MBR_TYPE_APPLE_HFS_APFS, bootable=False)
                report_parts.append({
                    "slot": slot,
                    "name": comp_name,
                    "source": str(path),
                    "type": f"0x{MBR_TYPE_APPLE_HFS_APFS:02x}",
                    "start_lba": start_lba,
                    "sectors": sectors,
                    "size_bytes": written,
                    "partition_bytes": padded,
                    "sha256": sha256,
                })
                cursor += padded

        dst.truncate(cursor)
        dst.seek(0)
        dst.write(mbr)

    manifest_out = out_path.with_suffix(".manifest.json")
    report = {
        "image": str(out_path),
        "total_bytes": cursor,
        "total_gib": round(cursor / (1024 ** 3), 3),
        "partitions": report_parts,
        "trust_caches": trust_extracted,
        "note": (
            "Pure UEFI + Apple XNU + macOS APFS partition layout (Zero Linux, Zero iDroid). "
            "Allwinner A733 currently lacks native XNU sunxi-mmc SD/eMMC driver kext and hardware ARMv8.3 PAC."
        ),
    }
    manifest_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"[3/3] Done! Output: {out_path} ({cursor / (1024 ** 3):.2f} GiB)", flush=True)
    print(f"      Manifest: {manifest_out}", flush=True)
    print("      Flash directly to a microSD card using Rufus (DD mode / default).", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
