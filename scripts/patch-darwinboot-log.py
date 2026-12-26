#!/usr/bin/env python3
"""Patch UniXNU DarwinBoot.c to write a persistent plain-text boot log to
\\DARWINBOOT.LOG on the FAT32 ESP microSD partition before ExitBootServices().

This enables zero-UART hardware debugging on Orange Pi 4 Pro: after booting,
plug the microSD card into Windows and read F:\\DARWINBOOT.LOG in Notepad.
"""
from __future__ import annotations

import sys
from pathlib import Path

LOG_HELPERS = r'''
STATIC CHAR8  mEspLogBuf[8192];
STATIC UINTN  mEspLogLen = 0;

STATIC
VOID
EspLogAppend (
  CONST CHAR8  *Text
  )
{
  UINTN  Len;
  if (Text == NULL) { return; }
  Len = AsciiStrLen (Text);
  if (mEspLogLen + Len >= sizeof (mEspLogBuf) - 1) {
    Len = (sizeof (mEspLogBuf) - 1) - mEspLogLen;
  }
  if (Len > 0) {
    CopyMem (mEspLogBuf + mEspLogLen, Text, Len);
    mEspLogLen += Len;
    mEspLogBuf[mEspLogLen] = '\0';
  }
}

STATIC
VOID
EspLogFlush (
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL  *Fs
  )
{
  EFI_FILE_PROTOCOL  *Vol;
  EFI_FILE_PROTOCOL  *File;
  EFI_STATUS         St;
  UINTN              Size;

  if ((Fs == NULL) || (mEspLogLen == 0)) { return; }
  Vol = NULL;
  File = NULL;
  St = Fs->OpenVolume (Fs, &Vol);
  if (EFI_ERROR (St) || (Vol == NULL)) { return; }
  St = Vol->Open (
              Vol,
              &File,
              L"DARWINBOOT.LOG",
              EFI_FILE_MODE_READ | EFI_FILE_MODE_WRITE | EFI_FILE_MODE_CREATE,
              0
              );
  if (!EFI_ERROR (St) && (File != NULL)) {
    Size = mEspLogLen;
    File->Write (File, &Size, mEspLogBuf);
    File->Flush (File);
    File->Close (File);
  }
  Vol->Flush (Vol);
  Vol->Close (Vol);
}

#define ESP_LOG(Fmt, ...) do { \
  CHAR8 _EspTmp[256]; \
  AsciiSPrint (_EspTmp, sizeof (_EspTmp), Fmt, ##__VA_ARGS__); \
  EspLogAppend (_EspTmp); \
} while (0)
'''

ANCHOR_HELPERS = "#define MAX_SEGMENTS 64"

ANCHOR_START = """  Status = Fs->OpenVolume (Fs, &Root);
  if (EFI_ERROR (Status)) { return Status; }"""

INJECT_START = """  Status = Fs->OpenVolume (Fs, &Root);
  if (EFI_ERROR (Status)) { return Status; }
  mEspLogLen = 0;
  {
    UINT64 _Mmfr0 = READ_SYSREG (id_aa64mmfr0_el1);
    UINT64 _Pfr0  = READ_SYSREG (id_aa64pfr0_el1);
    ESP_LOG ("=== DARWINBOOT.LOG (Orange Pi 4 Pro A733) ===\\r\\n");
    ESP_LOG ("CurrentEL=%lu SCTLR_EL1=0x%lx TCR_EL1=0x%lx\\r\\n",
             (UINT64)(DarwinCurrentEl () >> 2), READ_SYSREG (sctlr_el1), READ_SYSREG (tcr_el1));
    ESP_LOG ("ID_AA64MMFR0_EL1=0x%lx (PARange=%lu TGran4=%lu TGran16=%lu)\\r\\n",
             _Mmfr0, _Mmfr0 & 0xF, (_Mmfr0 >> 28) & 0xF, (_Mmfr0 >> 20) & 0xF);
    ESP_LOG ("ID_AA64PFR0_EL1=0x%lx\\r\\n", _Pfr0);
    EspLogFlush (Fs);
  }"""

ANCHOR_AFTER_PARSE = """  Status = ParseKernel (Image, ImageSize, &Kernel);
  if (EFI_ERROR (Status)) { goto Fail; }"""

INJECT_AFTER_PARSE = """  Status = ParseKernel (Image, ImageSize, &Kernel);
  ESP_LOG ("Kernel: size=%lu parse=%r base=0x%lx entry=0x%lx end=0x%lx segs=%lu\\r\\n",
           (UINT64)ImageSize, Status, Kernel.Base, Kernel.Entry, Kernel.End, (UINT64)Kernel.Count);
  EspLogFlush (Fs);
  if (EFI_ERROR (Status)) { goto Fail; }"""

ANCHOR_AFTER_ALLOC = """  if (EFI_ERROR (Status)) { goto Fail; }
  PlaceImage (Address, &Kernel, TreeSize, RamdiskBytes, TrustCacheSize, AddonSize, PolicySize, &Layout);"""

INJECT_AFTER_ALLOC = """  ESP_LOG ("Alloc: status=%r addr=0x%lx window=0x%lx head=0x%lx alloc=0x%lx\\r\\n",
           Status, (UINT64)Address, (UINT64)WindowSize, (UINT64)HeadSize, (UINT64)Allocated);
  EspLogFlush (Fs);
  if (EFI_ERROR (Status)) { goto Fail; }
  PlaceImage (Address, &Kernel, TreeSize, RamdiskBytes, TrustCacheSize, AddonSize, PolicySize, &Layout);"""

ANCHOR_BEFORE_EBS = """  DEBUG ((DEBUG_ERROR, "\\nExiting boot services. A green square in the bottom-right\\ncorner marks the loader handoff before the kernel branch.\\n"));"""

INJECT_BEFORE_EBS = """  DEBUG ((DEBUG_ERROR, "\\nExiting boot services. A green square in the bottom-right\\ncorner marks the loader handoff before the kernel branch.\\n"));
  {
    UINTN _Off;
    EFI_MEMORY_DESCRIPTOR *_Desc;
    ESP_LOG ("Video: base=0x%lx disp=%lu row=%lu %lux%lu bpp=%lu\\r\\n",
             Video[0], Video[1], Video[2], Video[3], Video[4], Video[5]);
    ESP_LOG ("Handoff: pa=0x%lx entry_pa=0x%lx args_pa=0x%lx window=0x%lx\\r\\n",
             (UINT64)Address, (UINT64)(Address + Kernel.Entry - Kernel.Base),
             (UINT64)ArgsAddress, (UINT64)WindowSize);
    ESP_LOG ("EntryWords: %08x %08x %08x %08x\\r\\n",
             ReadUnaligned32 ((CONST UINT32 *)(UINTN)(Address + Kernel.Entry - Kernel.Base)),
             ReadUnaligned32 ((CONST UINT32 *)(UINTN)(Address + Kernel.Entry - Kernel.Base + 4)),
             ReadUnaligned32 ((CONST UINT32 *)(UINTN)(Address + Kernel.Entry - Kernel.Base + 8)),
             ReadUnaligned32 ((CONST UINT32 *)(UINTN)(Address + Kernel.Entry - Kernel.Base + 12)));
    ESP_LOG ("CmdLine: %a\\r\\n", CommandLine);
    ESP_LOG ("UEFI ConventionalMemory map:\\r\\n");
    if (Map != NULL) {
      for (_Off = 0; _Off + Stride <= MapSize; _Off += Stride) {
        _Desc = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)Map + _Off);
        if (_Desc->Type == EfiConventionalMemory) {
          ESP_LOG ("  RAM 0x%010lx .. 0x%010lx (%lu MiB)\\r\\n",
                   (UINT64)_Desc->PhysicalStart,
                   (UINT64)(_Desc->PhysicalStart + EFI_PAGES_TO_SIZE (_Desc->NumberOfPages)),
                   (UINT64)(EFI_PAGES_TO_SIZE (_Desc->NumberOfPages) >> 20));
        }
      }
    }
    ESP_LOG ("STATUS: Calling ExitBootServices -> DarwinEnter\\r\\n");
    EspLogFlush (Fs);
  }"""

ANCHOR_FAIL = """Fail:
  if (Root != NULL) { Root->Close (Root); }"""

INJECT_FAIL = """Fail:
  ESP_LOG ("STATUS: FAIL (%r / 0x%lx)\\r\\n", Status, (UINT64)Status);
  if (Root != NULL) { Root->Close (Root); Root = NULL; }
  EspLogFlush (Fs);"""


def patch_file(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "DARWINBOOT.LOG" in text:
        print(f"Already patched: {path}")
        return
    replacements = [
        ("helpers", ANCHOR_HELPERS, ANCHOR_HELPERS + "\n" + LOG_HELPERS),
        ("boot-start", ANCHOR_START, INJECT_START),
        ("after-parse", ANCHOR_AFTER_PARSE, INJECT_AFTER_PARSE),
        ("after-alloc", ANCHOR_AFTER_ALLOC, INJECT_AFTER_ALLOC),
        ("before-ebs", ANCHOR_BEFORE_EBS, INJECT_BEFORE_EBS),
        ("fail", ANCHOR_FAIL, INJECT_FAIL),
    ]
    for name, old, new in replacements:
        if old not in text:
            raise SystemExit(f"ERROR: anchor '{name}' not found in {path}")
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print(f"Patched {path} with DARWINBOOT.LOG SD card logger (6 hooks).")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <path/to/DarwinBoot.c>", file=sys.stderr)
        return 2
    patch_file(Path(sys.argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
