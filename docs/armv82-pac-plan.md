# ARMv8.2-A (Allwinner A733) vs macOS 27.3 `arm64e` PAC Plan

Orange Pi 4 Pro uses the **Allwinner A733 (`sun60i-a733`)**: 2× Cortex-A76 + 6× Cortex-A55 (**ARMv8.2-A**), which does **not** implement `FEAT_PAuth` (hardware ARMv8.3 Pointer Authentication).

## Instruction Classification
Use `scripts/scan-arm64e-pac.py <binary>` to separate:
1. **HINT-space PAC** (`paciasp`, `autiasp`, `paciaz`, `autiaz`, `pacibsp`, `autibsp`, `xpaclri`):
   - Execute harmlessly as `NOP` on ARMv8.2-A. No rewrite needed.
2. **Trapping non-HINT PAC** (`retaa`/`retab`, `braa`/`brab`, `blraa`/`blrab`, `pacia`/`autia`/`pacda`/`autda`/`xpac*`, `mrs/msr APIAKey*_EL1`):
   - Raise `Undefined Instruction` / `EC_UNKNOWN` exception on A733 unless rewritten or emulated.

## Options for Pure Bare-Metal (No Linux) Bring-Up
| Approach | Effort | Runtime Speed | Notes |
| --- | --- | --- | --- |
| **1. Kernel + Loader Static Rewrite** (recommended for kernel bring-up) | Medium | Native | Rewrite trapping PAC instructions to plain `ret`/`br`/`blr`/mask using the same approach as `UniXNU/scripts/rust-pac-rewrite.py`; gate `APIAKey*_EL1` writes in XNU on `ID_AA64ISAR1_EL1.{APA,API}`. |
| **2. EL1/EL2 Trap Emulation** | Low | Very slow | Catch `EC_UNKNOWN` for PAC opcodes in XNU/BL31 and emulate software QARMA/stub strip before `eret`. Useful only for early bring-up verification. |
| **3. Userspace `arm64e` Rewrite / Decrypted `.dmg.aea`** | High | Native | Requires decrypting Apple's `OS` / `Cryptex1,SystemOS` `.dmg.aea` archives and stripping/rewriting trapping PAC opcodes in `dyld shared cache` (with matching AMFI policy). |

## Verified Status
- `board.toml` currently targets `macos-27.3-26C5035r` (`xnu-12377.121.6`, 16 KiB pages).
- Hardware `uart0` (`0x02500000`, PB9/PB10) and `mmc0` (`0x04020000`, SMHC0) are verified against mainline U-Boot `v2026.07`.
- `drivers/SunxiMmc/` provides the Stage 1 OS-independent SMHC PIO read core (including SD `CMD9` CSD v1.0/v2.0 capacity parsing) and `NativeSunxiMmc.cpp` (`IOBlockStorageDevice` wrapper with `TARGET_OS_OSX=1`).
- **`scripts/rewrite-kernel-pac.py` verified on the real 142.7 MB `kernel.macho`**:
  - Rewrote **487,905 / 487,905** trapping non-HINT ARMv8.3+ PAC instructions (`471,821` in `__TEXT_EXEC` + `16,084` in `__TEXT_EXEC_GAP` between `0x052dc000` and `0x05880000`).
  - Post-rewrite `scripts/scan-arm64e-pac.py` reports **`(none)`** remaining trapping PAC instructions.
  - Note: Userspace binaries inside Apple's encrypted `OS` / `Cryptex1,SystemOS` `.dmg.aea` archives still require decryption and separate `arm64e` rewriting before booting into macOS userspace on ARMv8.2-A hardware.
