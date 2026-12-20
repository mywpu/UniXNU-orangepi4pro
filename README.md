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

The workflow [`.github/workflows/build-macos27.yml`](.github/workflows/build-macos27.yml) runs on Apple Silicon (`macos-26`) and produces:

1. **`kernel.macho`** — Native prelinked Apple XNU Darwin kernel (`macos-27.3-26C5035r`, 16 KiB pages) linked with `ArmDTPlatform`, `ArmCpu`, `corecrypto`, and `libpthread`.
2. **`UniXNU.efi` & `DarwinBoot.efi`** — ARM64 UEFI boot manager (`EFI/BOOT/BOOTAA64.EFI`) and XNU UEFI loader (`EFI/UniXNU/Payloads/DarwinBoot.efi`).
3. **`kernel.macho.adt`** — Compiled Orange Pi 4 Pro Allwinner A733 Apple Device Tree (`sun60i-a733`).
4. **`orangepi4pro-macos27-uefi-esp.img.xz`** & **`.zip`** — Ready-to-flash FAT32 UEFI ESP image + `EFI/` archive.

## Current Bring-Up Scope

- **Stage 1 (Kernel + UEFI Bring-Up):** Compiles real XNU `kernel.macho`, UEFI loaders, and Allwinner A733 ADT (`GICv3`, `24 MHz` timer, `PSCI`, `DW UART0`, 12 GiB DRAM).
- **Remaining Hardware Work for Full Bare-Metal Desktop:** Orange Pi 4 Pro needs an ARM64 UEFI firmware (U-Boot `EFI_LOADER` or EDK2) to execute `EFI/BOOT/BOOTAA64.EFI`, and XNU storage/input/GPU kexts for Allwinner A733 (`sunxi-mmc` or PCIe NVMe, USB xHCI, PowerVR BXM-4-64) to mount APFS rootfs and drive peripherals on bare metal.
