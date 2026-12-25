#!/usr/bin/env python3
"""Rewrite trapping ARMv8.3+ PAC instructions inside executable Mach-O 64-bit sections
so a prelinked arm64e XNU kernel can execute on ARMv8.2-A CPUs (Allwinner A733, no FEAT_PAuth).

Only sections with S_ATTR_PURE_INSTRUCTIONS or S_ATTR_SOME_INSTRUCTIONS inside
VM_PROT_EXECUTE segments are modified; data and string tables are never touched.
"""
from __future__ import annotations

import argparse
import collections
import struct
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
MH_FILESET = 12
LC_SEGMENT_64 = 0x19
LC_FILESET_ENTRY = 0x80000035
VM_PROT_EXECUTE = 0x4
S_ATTR_PURE_INSTRUCTIONS = 0x80000000
S_ATTR_SOME_INSTRUCTIONS = 0x00000400

INSN_NOP = 0xD503201F
INSN_RET = 0xD65F03C0


def _collect_macho_exec_sections(
    data: bytes | bytearray,
    base_off: int,
    prefix: str,
    exec_ranges: list[tuple[str, int, int]],
) -> None:
    if base_off + 32 > len(data):
        return
    magic, _cputype, _cpusubtype, filetype, ncmds, _sizeofcmds, _flags, _res = struct.unpack_from(
        "<IIIIIIII", data, base_off
    )
    if magic != MH_MAGIC_64:
        raise SystemExit(
            f"ERROR: Unsupported Mach-O magic 0x{magic:08x} at 0x{base_off:x} (expected 0x{MH_MAGIC_64:08x})."
        )

    off = base_off + 32
    fileset_entries: list[tuple[str, int]] = []
    for _ in range(ncmds):
        if off + 8 > len(data):
            break
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == LC_SEGMENT_64 and cmdsize >= 72:
            segname = data[off + 8:off + 24].split(b"\x00", 1)[0].decode("ascii", "replace")
            _vmaddr, _vmsize, seg_fileoff, seg_filesize, _maxprot, initprot, nsects, _segflags = struct.unpack_from(
                "<QQQQIIII", data, off + 24
            )
            if (
                nsects == 0
                and (initprot & VM_PROT_EXECUTE)
                and segname == "__TEXT_EXEC"
                and seg_filesize > 0
                and seg_fileoff + seg_filesize <= len(data)
            ):
                label = f"{prefix}:{segname}" if prefix else segname
                exec_ranges.append((label, seg_fileoff, seg_filesize))
            sect_off = off + 72
            for _s in range(nsects):
                if sect_off + 80 > off + cmdsize:
                    break
                sectname = data[sect_off:sect_off + 16].split(b"\x00", 1)[0].decode("ascii", "replace")
                _saddr, ssize, sfileoff, _align, _reloff, _nreloc, sflags = struct.unpack_from(
                    "<QQIIIII", data, sect_off + 32
                )
                is_code = bool(
                    (initprot & VM_PROT_EXECUTE)
                    and (
                        (sflags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS))
                        or segname == "__TEXT_EXEC"
                    )
                )
                if is_code and ssize > 0 and sfileoff + ssize <= len(data):
                    label = f"{prefix}:{segname},{sectname}" if prefix else f"{segname},{sectname}"
                    exec_ranges.append((label, sfileoff, ssize))
                sect_off += 80
        elif cmd == LC_FILESET_ENTRY and cmdsize >= 32 and filetype == MH_FILESET:
            _vmaddr, fileoff, entry_id_off, _res2 = struct.unpack_from("<QQII", data, off + 8)
            entry_id = data[off + entry_id_off:off + cmdsize].split(b"\x00", 1)[0].decode("ascii", "replace")
            fileset_entries.append((entry_id, fileoff))
        off += cmdsize

    for entry_id, entry_off in fileset_entries:
        _collect_macho_exec_sections(data, entry_off, entry_id, exec_ranges)


def _merge_ranges(ranges: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """Merge overlapping (label, start, size) spans so each byte is scanned once."""
    if not ranges:
        return []
    ordered = sorted(ranges, key=lambda item: (item[1], -item[2]))
    merged: list[tuple[str, int, int]] = []
    cur_label, cur_start, cur_size = ordered[0]
    cur_end = cur_start + cur_size
    for label, start, size in ordered[1:]:
        end = start + size
        if start < cur_end:
            if end > cur_end:
                cur_end = end
                cur_label = f"{cur_label}+{label}"
        else:
            merged.append((cur_label, cur_start, cur_end - cur_start))
            cur_label, cur_start, cur_end = label, start, end
    merged.append((cur_label, cur_start, cur_end - cur_start))
    return merged


def iter_exec_sections(data: bytes | bytearray) -> list[tuple[str, int, int]]:
    if len(data) < 32:
        raise SystemExit("ERROR: File too small to be a Mach-O 64-bit binary.")
    exec_ranges: list[tuple[str, int, int]] = []
    _collect_macho_exec_sections(data, 0, "", exec_ranges)

    # XnuPrelink MH_FILESET images may place native AArch64 code immediately after
    # outer __TEXT_EXEC before the next outer segment (e.g. __DATA). Include that gap.
    magic, _ct, _cs, filetype, ncmds, _sc, _fl, _r = struct.unpack_from("<IIIIIIII", data, 0)
    if magic == MH_MAGIC_64 and filetype == MH_FILESET:
        outer_segs: list[tuple[str, int, int]] = []
        off = 32
        for _ in range(ncmds):
            if off + 8 > len(data):
                break
            cmd, cmdsize = struct.unpack_from("<II", data, off)
            if cmd == LC_SEGMENT_64 and cmdsize >= 72:
                segname = data[off + 8:off + 24].split(b"\x00", 1)[0].decode("ascii", "replace")
                _va, _vs, sf, ss = struct.unpack_from("<QQQQ", data, off + 24)
                if ss > 0:
                    outer_segs.append((segname, sf, sf + ss))
            off += cmdsize
        outer_segs.sort(key=lambda s: s[1])
        for idx, (segname, _s, end) in enumerate(outer_segs):
            if segname == "__TEXT_EXEC" and idx + 1 < len(outer_segs):
                next_start = outer_segs[idx + 1][1]
                if next_start > end and next_start <= len(data):
                    exec_ranges.append(("__TEXT_EXEC_GAP", end, next_start - end))

    return _merge_ranges(exec_ranges)


def rewrite_pac_insn(insn: int) -> tuple[int, str] | None:
    if insn == 0xD65F0BFF:
        return INSN_RET, "retaa -> ret"
    if insn == 0xD65F0FFF:
        return INSN_RET, "retab -> ret"

    rn = (insn >> 5) & 0x1F
    rt = insn & 0x1F

    # BRAAZ / BRABZ Xn -> BR Xn
    if (insn & 0xFFFFFC1F) == 0xD71F081F:
        return (0xD61F0000 | (rn << 5)), "braaz -> br"
    if (insn & 0xFFFFFC1F) == 0xD71F0C1F:
        return (0xD61F0000 | (rn << 5)), "brabz -> br"
    # BLRAAZ / BLRABZ Xn -> BLR Xn
    if (insn & 0xFFFFFC1F) == 0xD63F081F:
        return (0xD63F0000 | (rn << 5)), "blraaz -> blr"
    if (insn & 0xFFFFFC1F) == 0xD63F0C1F:
        return (0xD63F0000 | (rn << 5)), "blrabz -> blr"

    # BRAA / BRAB Xn, Xm -> BR Xn
    if (insn & 0xFFFFFC00) == 0xD71F0800:
        return (0xD61F0000 | (rn << 5)), "braa -> br"
    if (insn & 0xFFFFFC00) == 0xD71F0C00:
        return (0xD61F0000 | (rn << 5)), "brab -> br"
    # BLRAA / BLRAB Xn, Xm -> BLR Xn
    if (insn & 0xFFFFFC00) == 0xD63F0800:
        return (0xD63F0000 | (rn << 5)), "blraa -> blr"
    if (insn & 0xFFFFFC00) == 0xD63F0C00:
        return (0xD63F0000 | (rn << 5)), "blrab -> blr"

    # Single-source PAC/AUT/XPAC data-processing instructions -> NOP
    if (insn & 0xFFFFE000) == 0xDAC10000:
        return INSN_NOP, "pac/aut/xpac -> nop"

    # MSR/MRS for APIAKey/APIBKey/APDAKey/APDBKey/APGAKey (Op0=3, Op1=0, CRn=2, CRm=1..2)
    if (insn & 0xFFDFF800) == 0xD5182000 and ((insn >> 12) & 0xF) == 2 and ((insn >> 8) & 0xE) == 2:
        return INSN_NOP, "msr_pac_key -> nop"
    if (insn & 0xFFDFF800) == 0xD5382000 and ((insn >> 12) & 0xF) == 2 and ((insn >> 8) & 0xE) == 2:
        return (0xAA1F03E0 | rt), "mrs_pac_key -> mov xzr"

    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path, help="Input arm64e kernel.macho")
    ap.add_argument("-o", "--output", type=Path, required=True, help="Output ARMv8.2-A patched kernel.macho")
    args = ap.parse_args()

    buf = bytearray(args.input.read_bytes())
    sections = iter_exec_sections(buf)
    if not sections:
        raise SystemExit("ERROR: No executable Mach-O instruction sections found.")

    counts: collections.Counter[str] = collections.Counter()
    for name, start, size in sections:
        end = start + (size & ~3)
        sec_hits = 0
        for off in range(start, end, 4):
            (insn,) = struct.unpack_from("<I", buf, off)
            res = rewrite_pac_insn(insn)
            if res is not None:
                new_insn, kind = res
                struct.pack_into("<I", buf, off, new_insn)
                counts[kind] += 1
                sec_hits += 1
        if sec_hits:
            print(f"  {name:32s}  {sec_hits:8d} rewritten")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(buf)
    total = sum(counts.values())
    print(f"\nWrote {args.output} ({len(buf)} bytes), total rewritten: {total}")
    for k, v in counts.most_common():
        print(f"  {v:8d}  {k}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
