#!/usr/bin/env python3
"""Compile minimal kernel platform link stubs for Orange Pi 4 Pro (Allwinner A733) Stage 1 bring-up."""
import json
import subprocess
from pathlib import Path

from kernel_target import TRIPLE, check_object

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
OUT = ROOT / 'build/opi4pro-stubs'

STUB_SOURCE = """#include <stdint.h>
#include <stdbool.h>
#include <sys/types.h>

extern "C" {

/* ArmCpu optional platform power/idle hooks (not used on Stage 1 A733 bring-up). */
void (*arm64_platform_sleep_hook)(int boot_cpu) = 0;
int (*arm64_platform_idle_enter_hook)(void *cpu_id, int no_local_timer,
                                      int (*migrate_local_timers)(void)) = 0;
void (*arm64_platform_idle_resume_hook)(void *cpu_id) = 0;

/* ArmCpu / display / scheduler state slots queried by ArmCpu::psciIdleEnter. */
volatile uint32_t native_legacy_panel_off = 0;
volatile uint32_t native_external_display_active = 0;
volatile uint32_t sheng_system_sleeping = 0;

bool sheng_sched_has_active_gpu_render(void) {
    return false;
}

/* macos-droidvm-k27-parity.patch calls native_exit_trace on process exit. */
void native_exit_trace(int pid, const char *name, int status) {
    (void)pid;
    (void)name;
    (void)status;
}

/* macOS 27.3 GPU bundle / owner root state slots when optional owner-storage/GPU addons are disabled. */
volatile int native_gpu_addon_stage = 0;
volatile int native_owner_root_accepted = 0;
volatile dev_t native_owner_root_mount_device = -1;

/* Bound to AMFI's PAGE_SHIFT_CONST GOT slot by XnuPrelink fileset-26C5035r-symbols.json
 * (14 = 16 KiB kernel stack alignment, matching CONFIG_XNU_ARM64_16K_PAGES=y). */
int unixnu_kernel_stack_shift = 14;

}
"""


def main():
    if not RECIPE.is_file():
        raise SystemExit(f'Missing XNU compile recipe: {RECIPE}')
    record = json.loads(RECIPE.read_text().strip().rstrip(','))
    OUT.mkdir(parents=True, exist_ok=True)
    source = OUT / 'opi4pro_stubs.cpp'
    destination = OUT / 'opi4pro_stubs.o'
    source.write_text(STUB_SOURCE)

    arguments = record['arguments']
    command = []
    index = 0
    while index < len(arguments):
        value = arguments[index]
        if value == record['file']:
            command.append(str(source))
        elif value == '-o':
            command.extend(['-o', str(destination)])
            index += 1
        elif value in ('-MF', '-MT'):
            index += 1
        elif value in ('-MMD', '-MD'):
            pass
        elif value == '-Xclang' and index + 1 < len(arguments) and arguments[index + 1].startswith('-W'):
            index += 1
        elif not value.startswith('-W'):
            command.append(value)
        index += 1

    command.extend(['-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter'])
    (OUT / 'compile-command.json').write_text(json.dumps(command, indent=2) + '\n')
    result = subprocess.run(command, cwd=record['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    (OUT / 'compile.log').write_text(result.stdout)
    if result.returncode:
        raise SystemExit(result.stdout[-3500:])

    check_object(destination.read_bytes(), 'Opi4ProStubs')
    archive = OUT / 'libOpi4ProStubs.a'
    archive.unlink(missing_ok=True)
    subprocess.run(['xcrun', 'ar', 'rcs', str(archive), str(destination)], check=True)
    subprocess.run(['xcrun', 'nm', '-g', str(archive)], check=True)
    print(f'Opi4ProStubs: built {archive} ({TRIPLE})')


if __name__ == '__main__':
    main()
