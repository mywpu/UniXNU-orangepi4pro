# UniXNU-orangepi4pro — Bare-Metal macOS 27.3 (XNU + UEFI) for Orange Pi 4 Pro

Clean bare-metal **[UniXNU](https://github.com/UniXNU/UniXNU)** port of **macOS 27.3 (`26C5035r`)** for **Orange Pi 4 Pro** (**Allwinner A733 / `sun60i-a733`**, 2× Cortex-A76 + 6× Cortex-A55, 12 GiB LPDDR5) — native Apple XNU Darwin kernel (`kernel.macho`) + ARM64 UEFI (`UniXNU.efi` + `DarwinBoot.efi`), **zero iDroid / zero HLE**.

## Target Hardware (`sun60i-a733`)

| Component | Orange Pi 4 Pro Specification |
| --- | --- |
| **SoC** | Allwinner A733 (`sun60i-a733`), ARMv8.2-A |
| **CPU** | 6× Cortex-A55 (`0x000..0x500`) + 2× Cortex-A76 (`0x600..0x700`), PSCI 1.0 (`smc`) |
| **Memory** | 12 GiB LPDDR5 at `0x40000000` (4 GiB contiguous kernel-owned window) |
| **Interrupt Controller** | ARM GICv3 (`GICD @ 0x03400000`, `GICR @ 0x03460000`, stride `0x20000`) |
| **Generic Timer** | `24 MHz` (matches native Apple Silicon timebase frequency) |
| **Serial Console** | Synopsys DW APB UART0 (`0x02500000`, 115200n8) / UART2 (`0x02502000`) |
| **OS Profile** | `macos-27.3-26C5035r` (`xnu-12377.121.6`, 16 KiB pages, `Mac17,11`) |

## What GitHub Actions Compiles

The workflow [`.github/workflows/build-macos27.yml`](.github/workflows/build-macos27.yml) runs on GitHub Actions (`macos-26` + `ubuntu-24.04`) and produces:

1. **`orangepi4pro-macos27-sdcard.img.xz`** — **All-in-one Rufus-flashable microSD card image** combining:
   - **64-bit Mainline U-Boot `v2026.07` + TF-A BL31 (`sun60i_a733`)** at 8 KiB (`u-boot-sunxi-with-spl.bin`) with open-source auto-geometry 4/6/8/12/16 GiB LPDDR5 SPL DRAM init, HDMI DE3.5 GOP, and full ARM64 UEFI `EFI_LOADER`
   - Bootable FAT32 EFI System Partition with `boot.scr` auto-launching `EFI/BOOT/BOOTAA64.EFI`
2. **`kernel.macho`** — Native prelinked Apple XNU Darwin kernel (`macos-27.3-26C5035r`, 16 KiB pages) linked with `ArmDTPlatform`, `ArmCpu`, `corecrypto`, and `libpthread`.
3. **`UniXNU.efi` & `DarwinBoot.efi`** — ARM64 UEFI boot manager (`EFI/BOOT/BOOTAA64.EFI`) and XNU UEFI loader (`EFI/UniXNU/Payloads/DarwinBoot.efi`).
4. **`kernel.macho.adt`** — Compiled Orange Pi 4 Pro Allwinner A733 Apple Device Tree (`sun60i-a733`).
5. **`orangepi4pro-macos27-uefi-esp.img.xz`** & **`.zip`** — Standalone FAT32 UEFI ESP volume / `EFI/` archive.

## Flash with Rufus (microSD)

1. Download **`orangepi4pro-macos27-sdcard.img.xz`** from [Releases](https://github.com/mywpu/UniXNU-orangepi4pro/releases/tag/opi4pro-macos27-uefi-latest).
2. Open **Rufus** → select your microSD card → choose `orangepi4pro-macos27-sdcard.img.xz` → click **Start**.
3. Insert the microSD card into Orange Pi 4 Pro, connect HDMI and/or 3.3V USB-TTL serial (`115200 8N1` on UART0), and power on.
4. Mainline U-Boot `v2026.07` automatically boots `boot.scr` → `UniXNU.efi` → `DarwinBoot.efi` → `kernel.macho`.

## Current Bring-Up Scope

- **Stage 1 (Kernel + 64-bit UEFI Bring-Up):** Boots straight from microSD into 64-bit U-Boot `v2026.07` UEFI → `UniXNU.efi` → `DarwinBoot.efi` → real Apple XNU `kernel.macho` (`GICv3`, `24 MHz` timer, `PSCI`, `DW UART0`, `12 GiB` LPDDR5).
- **Remaining Hardware Work for Full Bare-Metal Desktop:** XNU storage/input/GPU kexts for Allwinner A733 (`sunxi-mmc` or PCIe NVMe, USB xHCI, PowerVR BXM-4-64) are still required to mount an APFS root volume and drive desktop peripherals natively on bare metal.
