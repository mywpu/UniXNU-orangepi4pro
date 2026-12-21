#!/usr/bin/env python3
"""Generate QEMU virt Apple Device Trees (TCG 62.5 MHz + KVM 24 MHz) and UEFI ESP for UniXNU macOS 27.3."""
import argparse
import copy
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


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
    ap.add_argument("--unique-chip-id", default="A7330402")
    ap.add_argument("--output-dir", type=Path, required=True)
    args = ap.parse_args()

    sys.path.insert(0, str(args.unixnu_root / "scripts"))
    import unixnu.cli as ucli
    from unixnu import devicetree, payload as upayload

    uargs = ucli.parser().parse_args(["status", "-D", str(args.device_root)])
    ctx = ucli.Context(uargs)

    out_dir = args.output_dir.resolve()
    adt_dir = out_dir / "adt"
    esp_dir = out_dir / "esp"
    adt_dir.mkdir(parents=True, exist_ok=True)
    (esp_dir / "EFI" / "BOOT").mkdir(parents=True, exist_ok=True)
    (esp_dir / "EFI" / "UniXNU" / "Payloads").mkdir(parents=True, exist_ok=True)

    # Compile both TCG (62.5 MHz) and KVM (24 MHz) QEMU virt ADTs using UniXNU's devicetree generator
    qemu_board = copy.deepcopy(ctx.board)
    qemu_board.setdefault("payload", {})["dram_size"] = "0x180000000"  # 6 GiB guest RAM
    qemu_board["payload"].setdefault("adt", {})["owned_memory_size"] = "0x100000000"  # 4 GiB owned window
    qemu_board["payload"]["adt"]["chip_id"] = "0x8103"

    dts_dir = args.device_root / "qemu" / "dts"
    with tempfile.TemporaryDirectory(prefix="qemu-adt-") as tmp:
        tmp_path = Path(tmp)
        for mode in ("tcg", "kvm"):
            dts = dts_dir / f"qemu-virt-{mode}.dts"
            dtb = tmp_path / f"qemu-virt-{mode}.dtb"
            run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(dtb), str(dts)])
            adt_bytes = devicetree.generate(
                dtb,
                qemu_board,
                unique_chip_id=args.unique_chip_id,
                data=False,
                trust=False,
                addon=False,
                root_policies=False,
            )
            adt_out = adt_dir / f"kernel-qemu-{mode}.adt"
            adt_out.write_bytes(adt_bytes)
            print(f"Generated {adt_out} ({len(adt_bytes)} bytes)")

    # Write QEMU virt unixnu.toml (default TCG with timebase-hz=24000000 scaling)
    kernel_args_list = [
        "-v",
        "serial=3",
        "vc-text=1",
        "timebase-hz=24000000",
        "debug=0x14e",
        "kt_fixed_zones=120",
        "-no_slto_panic",
        "ml-timeout-lock-panic-scale=40",
        "use_contiguous_hint=0",
        "acm_fastsim=1",
        "smp=1",
        "armcpu-self-ipi=1",
        "exec-log=1",
    ]
    kernel_args = upayload.check_args(kernel_args_list)

    unixnu_toml = (
        'version = 1\n'
        '[boot]\n'
        'timeout = 2\n'
        'default = "xnu"\n'
        '[kits]\n'
        'autoload = false\n'
        '[[driver]]\n'
        'path = "Payloads/DarwinBoot.efi"\n'
        '[[entry]]\n'
        'id = "xnu"\n'
        'title = "UniXNU macOS 27.3 (Orange Pi 4 Pro QEMU/UEFI)"\n'
        'type = "xnu"\n'
        'path = "Payloads/kernel.macho"\n'
        f'args = "{kernel_args}"\n'
        '[[entry]]\n'
        'id = "reset"\n'
        'title = "Restart"\n'
        'type = "action"\n'
        'action = "reset"\n'
        '[[entry]]\n'
        'id = "shutdown"\n'
        'title = "Power off"\n'
        'type = "action"\n'
        'action = "shutdown"\n'
    )

    shutil.copyfile(args.unixnu_efi, esp_dir / "EFI" / "BOOT" / "BOOTAA64.EFI")
    shutil.copyfile(args.unixnu_efi, esp_dir / "EFI" / "UniXNU" / "UniXNU.efi")
    shutil.copyfile(args.darwinboot_efi, esp_dir / "EFI" / "UniXNU" / "Payloads" / "DarwinBoot.efi")
    shutil.copyfile(args.kernel, esp_dir / "EFI" / "UniXNU" / "Payloads" / "kernel.macho")
    shutil.copyfile(adt_dir / "kernel-qemu-tcg.adt", esp_dir / "EFI" / "UniXNU" / "Payloads" / "kernel.macho.adt")
    (esp_dir / "EFI" / "UniXNU" / "unixnu.toml").write_text(unixnu_toml)

    # Also build a standalone FAT32 ESP image for QEMU virtio-blk-pci
    esp_img = out_dir / "qemu-esp.img"
    size_mib = 192
    with esp_img.open("wb") as f:
        f.truncate(size_mib * 1024 * 1024)
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    run(["mformat", "-i", str(esp_img), "-F", "-v", "OPI4QEMU", "::"], env=env)
    run(["mcopy", "-i", str(esp_img), "-s", str(esp_dir / "EFI"), "::/"], env=env)
    print(f"QEMU ESP bundle ready in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
