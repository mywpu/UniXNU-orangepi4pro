/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * Hardware register definitions for the Allwinner A733 (sun60i-a733)
 * SD/MMC Host Controller (SMHC0 @ 0x04020000, SMHC2 @ 0x04022000).
 *
 * Verified against mainline U-Boot v2026.07 sunxi_mmc.c + A733 NCAT2 patches.
 */
#ifndef SUNXI_MMC_REGS_H
#define SUNXI_MMC_REGS_H

#include <stdint.h>

#define SUN60I_A733_SMHC0_BASE      0x04020000ULL  /* microSD (4-bit, SPI 55) */
#define SUN60I_A733_SMHC2_BASE      0x04022000ULL  /* eMMC    (8-bit, SPI 57) */
#define SUN60I_A733_SMHC_SIZE       0x1000ULL

/* SMHC Register Offsets */
#define SMHC_GCTRL                  0x000   /* Global Control */
#define SMHC_CLKCR                  0x004   /* Clock Control */
#define SMHC_TMOUT                  0x008   /* Time Out */
#define SMHC_WIDTH                  0x00C   /* Bus Width */
#define SMHC_BLKSZ                  0x010   /* Block Size */
#define SMHC_BYTECNT                0x014   /* Byte Count */
#define SMHC_CMD                    0x018   /* Command */
#define SMHC_ARG                    0x01C   /* Command Argument */
#define SMHC_RESP0                  0x020   /* Response 0 */
#define SMHC_RESP1                  0x024   /* Response 1 */
#define SMHC_RESP2                  0x028   /* Response 2 */
#define SMHC_RESP3                  0x02C   /* Response 3 */
#define SMHC_IMASK                  0x030   /* Interrupt Mask */
#define SMHC_MINT                   0x034   /* Masked Interrupt Status */
#define SMHC_RINT                   0x038   /* Raw Interrupt Status */
#define SMHC_STATUS                 0x03C   /* Status */
#define SMHC_FTRGL                  0x040   /* FIFO Threshold Watermark */
#define SMHC_DMAC                   0x080   /* Bus Mode Control (IDMAC) */
#define SMHC_DLBA                   0x084   /* Descriptor List Base Address */
#define SMHC_IDST                   0x088   /* IDMAC Status */
#define SMHC_IDIE                   0x08C   /* IDMAC Interrupt Enable */
#define SMHC_FIFO                   0x200   /* Read/Write FIFO (NCAT/H6/A733 offset) */

/* SMHC_GCTRL bits */
#define SMHC_GCTRL_SOFT_RESET       (1U << 0)
#define SMHC_GCTRL_FIFO_RESET       (1U << 1)
#define SMHC_GCTRL_DMA_RESET        (1U << 2)
#define SMHC_GCTRL_RESET_ALL        (SMHC_GCTRL_SOFT_RESET | SMHC_GCTRL_FIFO_RESET | SMHC_GCTRL_DMA_RESET)
#define SMHC_GCTRL_INT_ENABLE       (1U << 4)
#define SMHC_GCTRL_DMA_ENABLE       (1U << 5)
#define SMHC_GCTRL_ACCESS_BY_AHB    (1U << 31)

/* SMHC_CLKCR bits */
#define SMHC_CLKCR_CARD_CLOCK_ON    (1U << 16)
#define SMHC_CLKCR_LOW_POWER_ON     (1U << 17)
#define SMHC_CLKCR_DIV_MASK         0xFFU

/* SMHC_WIDTH values */
#define SMHC_WIDTH_1BIT             0U
#define SMHC_WIDTH_4BIT             1U
#define SMHC_WIDTH_8BIT             2U

/* SMHC_CMD bits */
#define SMHC_CMD_RESP_EXPIRE        (1U << 6)
#define SMHC_CMD_LONG_RESPONSE      (1U << 7)
#define SMHC_CMD_CHK_RESP_CRC       (1U << 8)
#define SMHC_CMD_DATA_EXPIRE        (1U << 9)
#define SMHC_CMD_WRITE              (1U << 10)
#define SMHC_CMD_AUTO_STOP          (1U << 12)
#define SMHC_CMD_WAIT_PRE_OVER      (1U << 13)
#define SMHC_CMD_SEND_INIT_SEQ      (1U << 15)
#define SMHC_CMD_UPCLK_ONLY         (1U << 21)
#define SMHC_CMD_START              (1U << 31)

/* SMHC_RINT bits */
#define SMHC_RINT_RESP_ERROR        (1U << 1)
#define SMHC_RINT_CMD_DONE          (1U << 2)
#define SMHC_RINT_DATA_OVER         (1U << 3)
#define SMHC_RINT_TX_DATA_REQ       (1U << 4)
#define SMHC_RINT_RX_DATA_REQ       (1U << 5)
#define SMHC_RINT_RESP_CRC_ERROR    (1U << 6)
#define SMHC_RINT_DATA_CRC_ERROR    (1U << 7)
#define SMHC_RINT_RESP_TIMEOUT      (1U << 8)
#define SMHC_RINT_DATA_TIMEOUT      (1U << 9)
#define SMHC_RINT_FIFO_RUN_ERROR    (1U << 11)
#define SMHC_RINT_HARD_WARE_LOCKED  (1U << 12)
#define SMHC_RINT_START_BIT_ERROR   (1U << 13)
#define SMHC_RINT_AUTO_CMD_DONE     (1U << 14)
#define SMHC_RINT_END_BIT_ERROR     (1U << 15)

#define SMHC_RINT_INTERRUPT_ERROR_BIT \
    (SMHC_RINT_RESP_ERROR | SMHC_RINT_RESP_CRC_ERROR | SMHC_RINT_DATA_CRC_ERROR | \
     SMHC_RINT_RESP_TIMEOUT | SMHC_RINT_DATA_TIMEOUT | SMHC_RINT_FIFO_RUN_ERROR | \
     SMHC_RINT_HARD_WARE_LOCKED | SMHC_RINT_START_BIT_ERROR | SMHC_RINT_END_BIT_ERROR)

/* SMHC_STATUS bits */
#define SMHC_STATUS_FIFO_RX_LEVEL   (1U << 0)
#define SMHC_STATUS_FIFO_EMPTY      (1U << 2)
#define SMHC_STATUS_FIFO_FULL       (1U << 3)
#define SMHC_STATUS_CARD_DATA_BUSY  (1U << 9)

/* Standard SD commands */
#define SD_CMD_GO_IDLE_STATE        0U
#define SD_CMD_ALL_SEND_CID         2U
#define SD_CMD_SEND_RELATIVE_ADDR   3U
#define SD_CMD_SELECT_DESELECT      7U
#define SD_CMD_SEND_IF_COND         8U
#define SD_CMD_SEND_CSD             9U
#define SD_CMD_STOP_TRANSMISSION    12U
#define SD_CMD_SEND_STATUS          13U
#define SD_CMD_SET_BLOCKLEN         16U
#define SD_CMD_READ_SINGLE_BLOCK    17U
#define SD_CMD_READ_MULTIPLE_BLOCK  18U
#define SD_CMD_APP_CMD              55U
#define SD_ACMD_SD_SEND_OP_COND     41U

/* OCR bits */
#define SD_OCR_HCS                  (1U << 30)
#define SD_OCR_CCS                  (1U << 30)
#define SD_OCR_BUSY                 (1U << 31)

#define SUNXI_MMC_BLOCK_SIZE        512U
#define SUNXI_MMC_DEFAULT_TIMEOUT   2000000U

#endif /* SUNXI_MMC_REGS_H */
