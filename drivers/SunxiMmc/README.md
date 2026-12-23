# SunxiMmc — Allwinner A733 (`sun60i-a733`) Native XNU Block Driver (Stage 1)

This directory contains the hardware-accurate, OS-independent PIO read core for the Allwinner A733 SD/eMMC Host Controller (`SMHC0 @ 0x04020000`, `SMHC2 @ 0x04022000`) verified against mainline U-Boot `v2026.07` (`sunxi_mmc.c` + NCAT2 A733 patches).

## Files
- `sunxi_mmc_regs.h` — SMHC register map (`GCTRL`, `CLKCR`, `CMD`, `ARG`, `RESP0..3`, `RINT`, `STATUS`, `FIFO @ 0x200`), error bits, and SD command constants.
- `sunxi_mmc_core.c` — Portable C99 SMHC reset, clock divider update, command engine, SD card identification (`CMD0/8/ACMD41/2/3/7/16`), and 512-byte PIO block reads (`CMD17`).

## Next Integration Step
Wrap `sunxi_mmc_core.c` inside an `IOBlockStorageDevice` subclass following `UniXNU/scripts/build-sheng-source-storage.py` so Apple's native `apfs.kext` can discover MBR partitions 2–4 (`OS`, `Cryptex1,SystemOS`, `Cryptex1,AppOS`) on the microSD card without Linux.
