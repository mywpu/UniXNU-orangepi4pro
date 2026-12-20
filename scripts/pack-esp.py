#!/usr/bin/env python3
"""Package UniXNU bare-metal macOS 27.3 artifacts for Orange Pi 4 Pro into:
  1. A bootable FAT32 UEFI ESP volume (orangepi4pro-macos27-uefi-esp.img)
  2. A portable EFI/ zip archive (orangepi4pro-macos27-uefi-esp.zip)
  3. Standalone copies + SHA256SUMS.txt + manifest.json
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

EPOCH = 315532800  # 1980-01-01 deterministic FAT timestamp


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], env=None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, env=env)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--unixnu-root", type=Path, required=True)
    ap.add_argument("--device-root", type=Path, required=True)
    ap.add_argument("--unixnu-efi", type=Path, required=True)
    ap.add_argument("--darwinboot-efi", type=Path, required=True)
    ap.add_argument("--kernel", type=Path, required=True)
    ap.add_argument("--unique-chip-id", default="A7330401")
    ap.add_argument("--size-mib", type=int, default=192)
    ap.add_argument("--output-dir", type=Path, required=True)
    args = ap.parse_args()

    sys.path.insert(0, str(args.unixnu_root / "scripts"))
    import unixnu.cli as ucli
    from unixnu import devicetree, payload as upayload

    uargs = ucli.parser().parse_args(["status", "-D", str(args.device_root)])
    ctx = ucli.Context(uargs)
    dtb = devicetree.compile_hardware(ctx)
    adt_bytes = devicetree.generate(
        dtb,
        ctx.board,
        unique_chip_id=args.unique_chip_id,
        data=False,
        trust=False,
        addon=False,
        root_policies=False,
    )

    spec = ctx.board.get("payload", {})
    kernel_args = upayload.check_args(spec.get("kernel_args", []))
    title = spec.get("title", "UniXNU macOS 27.3 (Orange Pi 4 Pro A733)")
    volume = spec.get("volume", "OPI4MAC")[:11]

    unixnu_toml = (
        f'version = 1\n'
        f'[boot]\n'
        f'timeout = 3\n'
        f'default = "xnu"\n'
        f'[kits]\n'
        f'autoload = false\n'
        f'[[driver]]\n'
        f'path = "Payloads/DarwinBoot.efi"\n'
        f'[[entry]]\n'
        f'id = "xnu"\n'
        f'title = "{title}"\n'
        f'type = "xnu"\n'
        f'path = "Payloads/kernel.macho"\n'
        f'args = "{kernel_args}"\n'
        f'[[entry]]\n'
        f'id = "reset"\n'
        f'title = "Restart"\n'
        f'type = "action"\n'
        f'action = "reset"\n'
        f'[[entry]]\n'
        f'id = "shutdown"\n'
        f'title = "Power off"\n'
        f'type = "action"\n'
        f'action = "shutdown"\n'
    )

    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="opi4pro-esp-") as tmp:
        stage = Path(tmp) / "stage"
        efi_boot = stage / "EFI" / "BOOT"
        efi_unixnu = stage / "EFI" / "UniXNU"
        payloads = efi_unixnu / "Payloads"
        efi_boot.mkdir(parents=True, exist_ok=True)
        payloads.mkdir(parents=True, exist_ok=True)

        shutil.copyfile(args.unixnu_efi, efi_boot / "BOOTAA64.EFI")
        shutil.copyfile(args.unixnu_efi, efi_unixnu / "UniXNU.efi")
        shutil.copyfile(args.darwinboot_efi, payloads / "DarwinBoot.efi")
        shutil.copyfile(args.kernel, payloads / "kernel.macho")
        (payloads / "kernel.macho.adt").write_bytes(adt_bytes)
        (efi_unixnu / "unixnu.toml").write_text(unixnu_toml)

        for p in [stage, *stage.rglob("*")]:
            os.utime(p, (EPOCH, EPOCH))

        # 1. Build FAT32 UEFI ESP volume via mtools
        esp_img = out_dir / "orangepi4pro-macos27-uefi-esp.img"
        content_bytes = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
        size_mib = max(args.size_mib, (content_bytes >> 20) + 32)
        with esp_img.open("wb") as f:
            f.truncate(size_mib * 1024 * 1024)
        env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
        run(["mformat", "-i", str(esp_img), "-F", "-v", volume, "::"], env=env)
        run(["mcopy", "-i", str(esp_img), "-s", str(stage / "EFI"), "::/"], env=env)

        # 2. Build portable EFI zip
        esp_zip = out_dir / "orangepi4pro-macos27-uefi-esp.zip"
        with zipfile.ZipFile(esp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(stage).as_posix())

        # 3. Copy standalone files for direct inspection / release
        standalone = {
            "UniXNU.efi": efi_boot / "BOOTAA64.EFI",
            "DarwinBoot.efi": payloads / "DarwinBoot.efi",
            "kernel.macho": payloads / "kernel.macho",
            "kernel.macho.adt": payloads / "kernel.macho.adt",
            "unixnu.toml": efi_unixnu / "unixnu.toml",
            "hardware.dtb": dtb,
        }
        for name, src in standalone.items():
            shutil.copyfile(src, out_dir / name)

    # 4. Write manifest + checksums
    files_info = {}
    checksum_lines = []
    for p in sorted(out_dir.iterdir()):
        if p.is_file() and p.name not in ("SHA256SUMS.txt", "manifest.json"):
            digest = sha256_file(p)
            files_info[p.name] = {"bytes": p.stat().st_size, "sha256": digest}
            checksum_lines.append(f"{digest}  {p.name}")

    (out_dir / "SHA256SUMS.txt").write_text("\n".join(checksum_lines) + "\n")
    manifest = {
        "board": "orangepi4pro",
        "soc": "Allwinner A733 (sun60i-a733)",
        "os_profile": "macos-27.3-26C5035r",
        "unique_chip_id": args.unique_chip_id,
        "kernel_args": kernel_args,
        "files": files_info,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Packed ESP image ({esp_img.stat().st_size >> 20} MiB) and zip into {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
