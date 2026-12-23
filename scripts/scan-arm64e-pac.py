#!/usr/bin/env python3
"""Scan an AArch64 binary/Mach-O for ARMv8.3+ Pointer Authentication (PAC) instructions
that will trap as Undefined Instruction on Allwinner A733 (ARMv8.2-A, Cortex-A76/A55).
"""
from __future__ import annotations

import argparse
import collections
import struct
from pathlib import Path

# Common ARMv8.3 PAC HINT-space encodings (NOP-space on ARMv8.2-A, do NOT trap):
HINT_PAC = {
    0xD503233F: "paciasp (HINT, safe NOP on v8.2)",
    0xD50323BF: "autiasp (HINT, safe NOP on v8.2)",
    0xD503231F: "paciaz  (HINT, safe NOP on v8.2)",
    0xD503239F: "autiaz  (HINT, safe NOP on v8.2)",
    0xD503235F: "pacibsp (HINT, safe NOP on v8.2)",
    0xD50323DF: "autibsp (HINT, safe NOP on v8.2)",
    0xD50320FF: "xpaclri (HINT, safe NOP on v8.2)",
}

# Non-HINT PAC encodings that DO trap on ARMv8.2-A without FEAT_PAuth:
def classify_trapping_pac(insn: int) -> str | None:
    if insn == 0xD65F0BFF:
        return "retaa"
    if insn == 0xD65F0FFF:
        return "retab"
    if (insn & 0xFFFFFC1F) == 0xD71F081F:
        return "braaz"
    if (insn & 0xFFFFFC1F) == 0xD71F0C1F:
        return "brabz"
    if (insn & 0xFFFFFC1F) == 0xD63F081F:
        return "blraaz"
    if (insn & 0xFFFFFC1F) == 0xD63F0C1F:
        return "blrabz"
    if (insn & 0xFFFFFC00) == 0xD71F0800:
        return "braa"
    if (insn & 0xFFFFFC00) == 0xD71F0C00:
        return "brab"
    if (insn & 0xFFFFFC00) == 0xD63F0800:
        return "blraa"
    if (insn & 0xFFFFFC00) == 0xD63F0C00:
        return "blrab"
    # Data-processing (1 source) PAC/AUT/XPAC family: 0xDAC10000..0xDAC14FFF
    if (insn & 0xFFFFE000) == 0xDAC10000:
        return "pacia/pacib/pacda/pacdb/aut*/xpac*"
    # MSR/MRS for APIAKey/APIBKey/APDAKey/APDBKey/APGAKey (Op0=3, Op1=0, CRn=2, CRm=1..2)
    if (insn & 0xFFDFF800) == 0xD5182000 and ((insn >> 12) & 0xF) == 2 and ((insn >> 8) & 0xE) == 2:
        return "msr_pac_key_sysreg"
    if (insn & 0xFFDFF800) == 0xD5382000 and ((insn >> 12) & 0xF) == 2 and ((insn >> 8) & 0xE) == 2:
        return "mrs_pac_key_sysreg"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("binary", type=Path, help="Path to AArch64 binary or Mach-O file")
    ap.add_argument("--max-samples", type=int, default=10)
    args = ap.parse_args()

    data = args.binary.read_bytes()
    usable = len(data) & ~3
    hint_counts: collections.Counter[str] = collections.Counter()
    trap_counts: collections.Counter[str] = collections.Counter()
    samples: list[tuple[int, str, int]] = []

    for off in range(0, usable, 4):
        (insn,) = struct.unpack_from("<I", data, off)
        h = HINT_PAC.get(insn)
        if h:
            hint_counts[h] += 1
            continue
        t = classify_trapping_pac(insn)
        if t:
            trap_counts[t] += 1
            if len(samples) < args.max_samples:
                samples.append((off, t, insn))

    print(f"Scanned {args.binary} ({usable} bytes, {usable // 4} words)")
    print("\nSafe HINT-space PAC instructions (execute as NOP on A733):")
    for k, v in hint_counts.most_common():
        print(f"  {v:8d}  {k}")
    if not hint_counts:
        print("  (none)")

    print("\nTRAPPING non-HINT PAC instructions (require rewrite or emulation on A733):")
    for k, v in trap_counts.most_common():
        print(f"  {v:8d}  {k}")
    if not trap_counts:
        print("  (none)")

    if samples:
        print(f"\nFirst {len(samples)} trapping instruction offsets:")
        for off, kind, insn in samples:
            print(f"  0x{off:08x}: 0x{insn:08x} ({kind})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
