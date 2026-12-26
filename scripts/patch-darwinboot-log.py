#!/usr/bin/env python3
"""Patch UniXNU DarwinBoot.c to:
  1. Draw every boot checkpoint, CPU/MMFR0/PFR0 register, UEFI memory map summary,
     video framebuffer info, and failure status DIRECTLY onto the HDMI GOP framebuffer
     with explicit `dc civac` cache flushes (required for non-coherent Allwinner A733 DE3.5).
  2. Paint full-width 1920x100 color bands (with `dc civac`) around ExitBootServices():
       - YELLOW band (rows 0..99)    : right BEFORE gBS->ExitBootServices() (2s pause)
       - GREEN band  (rows 100..199) : right AFTER gBS->ExitBootServices() SUCCEEDED (before DarwinEnter)
       - RED band    (rows 100..199) : if gBS->ExitBootServices() FAILED
"""
from __future__ import annotations

import sys
from pathlib import Path

LOG_HELPERS = r'''
STATIC CHAR8  mEspLogBuf[8192];
STATIC UINTN  mEspLogLen = 0;
STATIC UINTN  mHdmiLogRow = 0;

STATIC
VOID
HdmiFlushRange (
  UINTN  Start,
  UINTN  Size
  )
{
  UINTN  Addr;
  UINTN  End;

  Addr = Start & ~(UINTN)63;
  End  = Start + Size;
  __asm__ volatile ("dsb sy" ::: "memory");
  while (Addr < End) {
    __asm__ volatile ("dc civac, %0" :: "r"(Addr) : "memory");
    Addr += 64;
  }
  __asm__ volatile ("dsb sy" ::: "memory");
}

STATIC
VOID
HdmiPaintBand (
  UINT64  FbBase,
  UINT64  RowBytes,
  UINT64  Width,
  UINTN   YStart,
  UINTN   Height,
  UINT32  Color
  )
{
  UINTN   Y;
  UINTN   X;
  UINT32  *Row;

  if ((FbBase == 0) || (RowBytes == 0) || (Width == 0)) { return; }
  for (Y = YStart; Y < YStart + Height; Y++) {
    Row = (UINT32 *)(UINTN)(FbBase + (UINT64)Y * RowBytes);
    for (X = 0; X < Width; X++) {
      Row[X] = Color;
    }
    HdmiFlushRange ((UINTN)Row, (UINTN)(Width * 4));
  }
}

STATIC
VOID
HdmiLogDrawLine (
  CONST CHAR8  *Text
  )
{
  EFI_GRAPHICS_OUTPUT_PROTOCOL  *Gop;
  UINT64                        Video[6];
  UINTN                         Scale = 2, X = 16, Y, Index, Gx, Gy, Dx, Dy, Cell, Line;
  UINT32                        *Fb;
  UINT64                        Glyph, Data;
  CHAR8                         Ch;

  if ((Text == NULL) ||
      EFI_ERROR (gBS->LocateProtocol (&gEfiGraphicsOutputProtocolGuid, NULL, (VOID **)&Gop)) ||
      EFI_ERROR (DarwinBootVideoFromGop (Gop, Video)) ||
      (Video[0] == 0) || (Video[2] == 0) || (Video[3] == 0) || (Video[4] == 0)) {
    return;
  }
  Cell = 6 * Scale;
  Line = 14 * Scale;
  Y = 16 + mHdmiLogRow * Line;
  if (Y + Line > Video[4]) {
    return;
  }
  Fb = (UINT32 *)(UINTN)Video[0];
  for (Index = 0; Text[Index] != '\0'; Index++) {
    Ch = Text[Index];
    if ((Ch == '\r') || (Ch == '\n')) { continue; }
    if ((Ch < 32) || (Ch > 126)) { Ch = '?'; }
    if (X + Cell > Video[3] - 16) {
      HdmiFlushRange ((UINTN)Fb + Y * (UINTN)Video[2], Line * (UINTN)Video[2]);
      mHdmiLogRow++;
      X = 16;
      Y = 16 + mHdmiLogRow * Line;
      if (Y + Line > Video[4]) { return; }
    }
    Glyph = mDiagFont[(UINT8)Ch - 32];
    for (Gy = 0; Gy < Line; Gy++) {
      for (Gx = 0; Gx < Cell; Gx++) {
        Fb[(Y + Gy) * (Video[2] / 4) + X + Gx] = 0xFF000000;
      }
    }
    for (Gy = 0; Gy < 12; Gy++) {
      Data = (Gy < 6) ? ((Glyph >> 32) >> (Gy * 5)) : ((Glyph & 0xFFFFFFFFULL) >> ((Gy - 6) * 5));
      for (Gx = 0; Gx < 5; Gx++) {
        if ((Data >> Gx) & 1) {
          for (Dy = 0; Dy < Scale; Dy++) {
            for (Dx = 0; Dx < Scale; Dx++) {
              Fb[(Y + Gy * Scale + Dy) * (Video[2] / 4) + X + Gx * Scale + Dx] = 0xFFFFFFFF;
            }
          }
        }
      }
    }
    X += Cell;
  }
  HdmiFlushRange ((UINTN)Fb + Y * (UINTN)Video[2], Line * (UINTN)Video[2]);
  mHdmiLogRow++;
}

STATIC
VOID
EspLogAppend (
  CONST CHAR8  *Text
  )
{
  UINTN  Len;
  if (Text == NULL) { return; }
  HdmiLogDrawLine (Text);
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

ANCHOR_HELPERS = "STATIC CONST UINT64 mDiagFont[] = GLYPH_FONT;"

ANCHOR_START = """  Status = Fs->OpenVolume (Fs, &Root);
  if (EFI_ERROR (Status)) { return Status; }"""

INJECT_START = """  Status = Fs->OpenVolume (Fs, &Root);
  if (EFI_ERROR (Status)) { return Status; }
  mEspLogLen = 0;
  mHdmiLogRow = 0;
  {
    UINT64 _Mmfr0 = READ_SYSREG (id_aa64mmfr0_el1);
    UINT64 _Pfr0  = READ_SYSREG (id_aa64pfr0_el1);
    ESP_LOG ("=== DARWINBOOT DIAG v2 (Orange Pi 4 Pro A733) ===\\r\\n");
    ESP_LOG ("CurrentEL=%lu SCTLR_EL1=0x%lx TCR_EL1=0x%lx\\r\\n",
             (UINT64)(DarwinCurrentEl () >> 2), READ_SYSREG (sctlr_el1), READ_SYSREG (tcr_el1));
    ESP_LOG ("MMFR0=0x%lx (PARange=%lu TGran4=%lu TGran16=%lu) PFR0=0x%lx\\r\\n",
             _Mmfr0, _Mmfr0 & 0xF, (_Mmfr0 >> 28) & 0xF, (_Mmfr0 >> 20) & 0xF, _Pfr0);
  }"""

ANCHOR_AFTER_PARSE = """  Status = ParseKernel (Image, ImageSize, &Kernel);
  if (EFI_ERROR (Status)) { goto Fail; }"""

INJECT_AFTER_PARSE = """  Status = ParseKernel (Image, ImageSize, &Kernel);
  ESP_LOG ("Kernel: size=%lu parse=%r base=0x%lx entry=0x%lx segs=%lu\\r\\n",
           (UINT64)ImageSize, Status, Kernel.Base, Kernel.Entry, (UINT64)Kernel.Count);
  if (EFI_ERROR (Status)) { goto Fail; }"""

ANCHOR_AFTER_ALLOC = """  if (EFI_ERROR (Status)) { goto Fail; }
  PlaceImage (Address, &Kernel, TreeSize, RamdiskBytes, TrustCacheSize, AddonSize, PolicySize, &Layout);"""

INJECT_AFTER_ALLOC = """  ESP_LOG ("Alloc: status=%r addr=0x%lx win=0x%lx head=0x%lx\\r\\n",
           Status, (UINT64)Address, (UINT64)WindowSize, (UINT64)HeadSize);
  if (EFI_ERROR (Status)) { goto Fail; }
  PlaceImage (Address, &Kernel, TreeSize, RamdiskBytes, TrustCacheSize, AddonSize, PolicySize, &Layout);"""

ANCHOR_BEFORE_EBS = """  DEBUG ((DEBUG_ERROR, "\\nExiting boot services. A green square in the bottom-right\\ncorner marks the loader handoff before the kernel branch.\\n"));"""

INJECT_BEFORE_EBS = """  DEBUG ((DEBUG_ERROR, "\\nExiting boot services. A green square in the bottom-right\\ncorner marks the loader handoff before the kernel branch.\\n"));
  {
    UINTN _Off;
    UINTN _Shown = 0;
    EFI_MEMORY_DESCRIPTOR *_Desc;
    ESP_LOG ("Video: base=0x%lx disp=%lu row=%lu %lux%lu bpp=%lu\\r\\n",
             Video[0], Video[1], Video[2], Video[3], Video[4], Video[5]);
    ESP_LOG ("Handoff: pa=0x%lx entry=0x%lx args=0x%lx win=0x%lx\\r\\n",
             (UINT64)Address, (UINT64)(Address + Kernel.Entry - Kernel.Base),
             (UINT64)ArgsAddress, (UINT64)WindowSize);
    if (Map != NULL) {
      for (_Off = 0; _Off + Stride <= MapSize; _Off += Stride) {
        _Desc = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)Map + _Off);
        if ((_Desc->Type == EfiConventionalMemory) && ((EFI_PAGES_TO_SIZE (_Desc->NumberOfPages) >> 20) >= 16) && (_Shown < 10)) {
          ESP_LOG ("RAM: 0x%010lx..0x%010lx (%lu MiB)\\r\\n",
                   (UINT64)_Desc->PhysicalStart,
                   (UINT64)(_Desc->PhysicalStart + EFI_PAGES_TO_SIZE (_Desc->NumberOfPages)),
                   (UINT64)(EFI_PAGES_TO_SIZE (_Desc->NumberOfPages) >> 20));
          _Shown++;
        }
      }
    }
    ESP_LOG ("STATUS: Pre-EBS pause 5s -> YELLOW band -> ExitBootServices\\r\\n");
    gBS->Stall (5000000);
    HdmiPaintBand (Video[0], Video[2], Video[3], 0, 100, 0xFFFFFF00);
    gBS->Stall (2000000);
  }"""

ANCHOR_EBS_CALL = """    Status = gBS->ExitBootServices (mImage, Key);
    if (!EFI_ERROR (Status)) {"""

INJECT_EBS_CALL = """    Status = gBS->ExitBootServices (mImage, Key);
    if (!EFI_ERROR (Status)) {
      HdmiPaintBand (Video[0], Video[2], Video[3], 100, 100, 0xFF00FF00);"""

ANCHOR_EBS_FAIL = """    if (Status != EFI_INVALID_PARAMETER) {
      DEBUG ((DEBUG_ERROR, "EBS FAIL(ExitBootServices): status=0x%lx attempt=%lu map=0x%lx cap=0x%lx\\n", (UINT64)Status, (UINT64)Attempt, (UINT64)MapSize, (UINT64)Capacity));
      CpuDeadLoop ();
    }"""

INJECT_EBS_FAIL = """    if (Status != EFI_INVALID_PARAMETER) {
      HdmiPaintBand (Video[0], Video[2], Video[3], 100, 100, 0xFFFF0000);
      DEBUG ((DEBUG_ERROR, "EBS FAIL(ExitBootServices): status=0x%lx attempt=%lu map=0x%lx cap=0x%lx\\n", (UINT64)Status, (UINT64)Attempt, (UINT64)MapSize, (UINT64)Capacity));
      CpuDeadLoop ();
    }"""

ANCHOR_FAIL = """Fail:
  if (Root != NULL) { Root->Close (Root); }"""

INJECT_FAIL = """Fail:
  ESP_LOG ("STATUS: FAIL (%r / 0x%lx) - waiting 15s\\r\\n", Status, (UINT64)Status);
  if (Root != NULL) { Root->Close (Root); Root = NULL; }
  EspLogFlush (Fs);
  gBS->Stall (15000000);"""


def patch_file(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "HdmiPaintBand" in text:
        print(f"Already patched: {path}")
        return
    replacements = [
        ("helpers", ANCHOR_HELPERS, ANCHOR_HELPERS + "\n" + LOG_HELPERS),
        ("boot-start", ANCHOR_START, INJECT_START),
        ("after-parse", ANCHOR_AFTER_PARSE, INJECT_AFTER_PARSE),
        ("after-alloc", ANCHOR_AFTER_ALLOC, INJECT_AFTER_ALLOC),
        ("before-ebs", ANCHOR_BEFORE_EBS, INJECT_BEFORE_EBS),
        ("ebs-call", ANCHOR_EBS_CALL, INJECT_EBS_CALL),
        ("ebs-fail", ANCHOR_EBS_FAIL, INJECT_EBS_FAIL),
        ("fail", ANCHOR_FAIL, INJECT_FAIL),
    ]
    for name, old, new in replacements:
        if old not in text:
            raise SystemExit(f"ERROR: anchor '{name}' not found in {path}")
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print(f"Patched {path} with dc-civac HDMI diagnostics + pre/post-EBS color bands (8 hooks).")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <path/to/DarwinBoot.c>", file=sys.stderr)
        return 2
    patch_file(Path(sys.argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
