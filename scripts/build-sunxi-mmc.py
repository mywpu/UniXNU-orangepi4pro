#!/usr/bin/env python3
"""Compile SunxiMmc (sunxi_mmc_core.c + NativeSunxiMmc.cpp) into libSunxiMmc.a
for static linking into the Orange Pi 4 Pro UniXNU macOS 27.3 kernel.

Follows UniXNU/scripts/build-sheng-source-storage.py conventions, including
forcing TARGET_OS_OSX=1 so IOBlockStorageDevice's vtable matches macOS 27.3.
"""
import argparse
import json
import os
import subprocess
from pathlib import Path

from kernel_target import TRIPLE, check_object

ROOT = Path(__file__).resolve().parents[1]
OBJ_DIR = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'
CPP_RECIPE = OBJ_DIR / 'iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
C_RECIPE = OBJ_DIR / 'osfmk/DEVELOPMENT/startup.o.json'
OUT = ROOT / 'build/sunxi-mmc'


def make_cmd(recipe: dict, src: Path, dst: Path, extra_includes: list[str], extra_flags: list[str]) -> list[str]:
    arguments = recipe['arguments']
    cmd = []
    i = 0
    while i < len(arguments):
        val = arguments[i]
        if val == recipe['file']:
            cmd.append(str(src))
        elif val == '-o':
            cmd.extend(['-o', str(dst)])
            i += 1
        elif val in ('-MF', '-MT'):
            i += 1
        elif val in ('-MMD', '-MD'):
            pass
        elif val == '-Xclang' and i + 1 < len(arguments) and arguments[i + 1].startswith('-W'):
            i += 1
        elif not val.startswith('-W'):
            cmd.append(val)
        i += 1
    cmd.extend(extra_includes)
    cmd.extend(extra_flags)
    cmd.extend(['-Wall', '-Wextra', '-Wno-unused-parameter'])
    return cmd


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--driver-dir', type=Path, default=ROOT / 'drivers/SunxiMmc')
    ap.add_argument('--check-inputs', action='store_true')
    args = ap.parse_args()

    drv = args.driver_dir.resolve()
    c_src = drv / 'sunxi_mmc_core.c'
    cpp_src = drv / 'NativeSunxiMmc.cpp'
    if args.check_inputs:
        for p in (c_src, cpp_src, drv / 'sunxi_mmc_regs.h'):
            if not p.is_file():
                raise SystemExit(f'Missing SunxiMmc input: {p}')
        print('SunxiMmc inputs OK')
        return 0

    if not CPP_RECIPE.is_file() or not C_RECIPE.is_file():
        raise SystemExit(f'Missing XNU compile recipes under {OBJ_DIR}')

    OUT.mkdir(parents=True, exist_ok=True)
    includes = ['-I', str(drv)]
    flags = []
    if os.environ.get('UNIXNU_XNU_TARGET') == 'macosx':
        osx_hdr = OUT / 'macos-target.h'
        osx_hdr.write_text(
            '/* Match macOS IOStorageFamily ABI on the iOS-triple kernel. */\n'
            '#include <TargetConditionals.h>\n#undef TARGET_OS_OSX\n#define TARGET_OS_OSX 1\n'
        )
        flags.extend(['-include', str(osx_hdr)])

    c_recipe = json.loads(C_RECIPE.read_text().strip().rstrip(','))
    cpp_recipe = json.loads(CPP_RECIPE.read_text().strip().rstrip(','))
    objects = []
    for recipe, src in ((c_recipe, c_src), (cpp_recipe, cpp_src)):
        obj = OUT / (src.stem + '.o')
        cmd = make_cmd(recipe, src, obj, includes, flags if src.suffix == '.cpp' else [])
        res = subprocess.run(cmd, cwd=recipe['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        (OUT / (src.stem + '.log')).write_text(res.stdout)
        if res.returncode:
            raise SystemExit(res.stdout[-4000:])
        check_object(obj.read_bytes(), src.name)
        objects.append(str(obj))

    archive = OUT / 'libSunxiMmc.a'
    archive.unlink(missing_ok=True)
    subprocess.run(['xcrun', 'ar', 'rcs', str(archive), *objects], check=True)
    print(f'SunxiMmc: built {archive} ({TRIPLE})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
