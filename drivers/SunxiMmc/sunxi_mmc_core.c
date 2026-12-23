/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * OS-independent PIO read core for Allwinner A733 (sun60i-a733) SMHC0/SMHC2.
 * Designed to be wrapped by UniXNU's IOBlockStorageDevice adapter (NativeSunxiMmc.cpp)
 * so Apple's native apfs.kext can discover and mount microSD partitions without Linux.
 */
#include "sunxi_mmc_regs.h"
#include <stddef.h>

struct sunxi_mmc_dev {
    volatile uint32_t *base;
    uint32_t rca;
    int high_capacity;   /* 1 = SDHC/SDXC (block addressing), 0 = SDSC (byte addressing) */
    int initialized;
    void (*udelay)(uint32_t us);
};

static inline uint32_t mmc_readl(const struct sunxi_mmc_dev *dev, uint32_t off) {
    return dev->base[off >> 2];
}

static inline void mmc_writel(const struct sunxi_mmc_dev *dev, uint32_t off, uint32_t val) {
    dev->base[off >> 2] = val;
}

static void mmc_delay(const struct sunxi_mmc_dev *dev, uint32_t us) {
    if (dev->udelay) {
        dev->udelay(us);
    } else {
        volatile uint32_t spin = us * 16U;
        while (spin--) {
            __asm__ volatile("" ::: "memory");
        }
    }
}

static int mmc_update_clk(struct sunxi_mmc_dev *dev) {
    uint32_t cmd = SMHC_CMD_START | SMHC_CMD_UPCLK_ONLY | SMHC_CMD_WAIT_PRE_OVER;
    mmc_writel(dev, SMHC_CMD, cmd);
    for (uint32_t i = 0; i < SUNXI_MMC_DEFAULT_TIMEOUT; i++) {
        if (!(mmc_readl(dev, SMHC_CMD) & SMHC_CMD_START)) {
            mmc_writel(dev, SMHC_RINT, mmc_readl(dev, SMHC_RINT));
            return 0;
        }
        mmc_delay(dev, 1);
    }
    return -1;
}

int sunxi_mmc_reset(struct sunxi_mmc_dev *dev) {
    if (!dev || !dev->base) {
        return -1;
    }
    mmc_writel(dev, SMHC_GCTRL, SMHC_GCTRL_RESET_ALL);
    for (uint32_t i = 0; i < SUNXI_MMC_DEFAULT_TIMEOUT; i++) {
        if (!(mmc_readl(dev, SMHC_GCTRL) & SMHC_GCTRL_RESET_ALL)) {
            break;
        }
        mmc_delay(dev, 1);
    }
    if (mmc_readl(dev, SMHC_GCTRL) & SMHC_GCTRL_RESET_ALL) {
        return -1;
    }
    /* Route FIFO access through AHB for simple PIO bring-up. */
    mmc_writel(dev, SMHC_GCTRL, SMHC_GCTRL_ACCESS_BY_AHB);
    mmc_writel(dev, SMHC_TMOUT, 0xFFFFFFFFU);
    mmc_writel(dev, SMHC_IMASK, 0U);
    mmc_writel(dev, SMHC_RINT, 0xFFFFFFFFU);
    return 0;
}

int sunxi_mmc_set_clock_div(struct sunxi_mmc_dev *dev, uint32_t div) {
    uint32_t clk = mmc_readl(dev, SMHC_CLKCR);
    clk &= ~SMHC_CLKCR_CARD_CLOCK_ON;
    mmc_writel(dev, SMHC_CLKCR, clk);
    if (mmc_update_clk(dev) != 0) {
        return -1;
    }
    clk = (clk & ~SMHC_CLKCR_DIV_MASK) | (div & SMHC_CLKCR_DIV_MASK);
    mmc_writel(dev, SMHC_CLKCR, clk);
    if (mmc_update_clk(dev) != 0) {
        return -1;
    }
    clk |= SMHC_CLKCR_CARD_CLOCK_ON;
    mmc_writel(dev, SMHC_CLKCR, clk);
    return mmc_update_clk(dev);
}

int sunxi_mmc_send_cmd(
    struct sunxi_mmc_dev *dev,
    uint32_t cmd_idx,
    uint32_t arg,
    uint32_t flags,
    uint32_t resp[4]
) {
    uint32_t cmd = SMHC_CMD_START | (cmd_idx & 0x3FU) | flags;
    mmc_writel(dev, SMHC_RINT, 0xFFFFFFFFU);
    mmc_writel(dev, SMHC_ARG, arg);
    mmc_writel(dev, SMHC_CMD, cmd);

    uint32_t status = 0;
    for (uint32_t i = 0; i < SUNXI_MMC_DEFAULT_TIMEOUT; i++) {
        status = mmc_readl(dev, SMHC_RINT);
        if (status & SMHC_RINT_INTERRUPT_ERROR_BIT) {
            mmc_writel(dev, SMHC_RINT, 0xFFFFFFFFU);
            return -2;
        }
        if (status & SMHC_RINT_CMD_DONE) {
            break;
        }
        mmc_delay(dev, 1);
    }
    if (!(status & SMHC_RINT_CMD_DONE)) {
        return -3;
    }

    if (resp) {
        resp[0] = mmc_readl(dev, SMHC_RESP0);
        if (flags & SMHC_CMD_LONG_RESPONSE) {
            resp[1] = mmc_readl(dev, SMHC_RESP1);
            resp[2] = mmc_readl(dev, SMHC_RESP2);
            resp[3] = mmc_readl(dev, SMHC_RESP3);
        }
    }
    return 0;
}

static int mmc_read_pio(struct sunxi_mmc_dev *dev, void *buf, uint32_t bytes) {
    uint32_t *out = (uint32_t *)buf;
    uint32_t words = bytes >> 2;
    uint32_t idx = 0;

    while (idx < words) {
        uint32_t timeout = SUNXI_MMC_DEFAULT_TIMEOUT;
        while ((mmc_readl(dev, SMHC_STATUS) & SMHC_STATUS_FIFO_EMPTY) && --timeout) {
            if (mmc_readl(dev, SMHC_RINT) & SMHC_RINT_INTERRUPT_ERROR_BIT) {
                return -4;
            }
        }
        if (!timeout) {
            return -5;
        }
        out[idx++] = mmc_readl(dev, SMHC_FIFO);
    }

    for (uint32_t i = 0; i < SUNXI_MMC_DEFAULT_TIMEOUT; i++) {
        uint32_t rint = mmc_readl(dev, SMHC_RINT);
        if (rint & SMHC_RINT_INTERRUPT_ERROR_BIT) {
            return -4;
        }
        if (rint & SMHC_RINT_DATA_OVER) {
            mmc_writel(dev, SMHC_RINT, 0xFFFFFFFFU);
            return 0;
        }
        mmc_delay(dev, 1);
    }
    return -5;
}

/*
 * Perform minimal SD card identification assuming U-Boot SPL/proper already
 * brought up CLDO3 (3.3V) and pinctrl for SMHC0 (PF0..PF5).
 */
int sunxi_mmc_card_init(struct sunxi_mmc_dev *dev) {
    uint32_t resp[4] = {0};

    if (sunxi_mmc_reset(dev) != 0) {
        return -1;
    }
    mmc_writel(dev, SMHC_WIDTH, SMHC_WIDTH_1BIT);
    if (sunxi_mmc_set_clock_div(dev, 30U) != 0) {
        return -1;
    }

    /* CMD0: GO_IDLE_STATE */
    if (sunxi_mmc_send_cmd(dev, SD_CMD_GO_IDLE_STATE, 0, SMHC_CMD_SEND_INIT_SEQ, NULL) != 0) {
        return -2;
    }
    mmc_delay(dev, 2000);

    /* CMD8: SEND_IF_COND (3.3V, check pattern 0xAA) */
    int sd_v2 = (sunxi_mmc_send_cmd(
        dev, SD_CMD_SEND_IF_COND, 0x000001AAU,
        SMHC_CMD_RESP_EXPIRE | SMHC_CMD_CHK_RESP_CRC | SMHC_CMD_WAIT_PRE_OVER,
        resp
    ) == 0 && (resp[0] & 0xFFFU) == 0x1AAU);

    /* Poll ACMD41 until OCR busy bit clears */
    uint32_t ocr = 0;
    for (uint32_t tries = 0; tries < 1000; tries++) {
        if (sunxi_mmc_send_cmd(
                dev, SD_CMD_APP_CMD, 0,
                SMHC_CMD_RESP_EXPIRE | SMHC_CMD_CHK_RESP_CRC, resp) != 0) {
            return -3;
        }
        uint32_t acmd_arg = 0x00FF8000U | (sd_v2 ? SD_OCR_HCS : 0U);
        if (sunxi_mmc_send_cmd(
                dev, SD_ACMD_SD_SEND_OP_COND, acmd_arg,
                SMHC_CMD_RESP_EXPIRE, resp) != 0) {
            return -3;
        }
        ocr = resp[0];
        if (ocr & SD_OCR_BUSY) {
            break;
        }
        mmc_delay(dev, 1000);
    }
    if (!(ocr & SD_OCR_BUSY)) {
        return -4;
    }
    dev->high_capacity = (ocr & SD_OCR_CCS) ? 1 : 0;

    /* CMD2: ALL_SEND_CID */
    if (sunxi_mmc_send_cmd(
            dev, SD_CMD_ALL_SEND_CID, 0,
            SMHC_CMD_RESP_EXPIRE | SMHC_CMD_LONG_RESPONSE | SMHC_CMD_CHK_RESP_CRC,
            resp) != 0) {
        return -5;
    }
    /* CMD3: SEND_RELATIVE_ADDR */
    if (sunxi_mmc_send_cmd(
            dev, SD_CMD_SEND_RELATIVE_ADDR, 0,
            SMHC_CMD_RESP_EXPIRE | SMHC_CMD_CHK_RESP_CRC, resp) != 0) {
        return -6;
    }
    dev->rca = resp[0] & 0xFFFF0000U;

    /* CMD7: SELECT_CARD */
    if (sunxi_mmc_send_cmd(
            dev, SD_CMD_SELECT_DESELECT, dev->rca,
            SMHC_CMD_RESP_EXPIRE | SMHC_CMD_CHK_RESP_CRC, resp) != 0) {
        return -7;
    }
    /* CMD16: SET_BLOCKLEN = 512 bytes (required for SDSC, safe for SDHC) */
    if (sunxi_mmc_send_cmd(
            dev, SD_CMD_SET_BLOCKLEN, SUNXI_MMC_BLOCK_SIZE,
            SMHC_CMD_RESP_EXPIRE | SMHC_CMD_CHK_RESP_CRC, resp) != 0) {
        return -8;
    }

    dev->initialized = 1;
    return 0;
}

int sunxi_mmc_read_blocks(
    struct sunxi_mmc_dev *dev,
    uint64_t lba,
    uint32_t block_count,
    void *dst_buf
) {
    if (!dev || !dev->initialized || !dst_buf || block_count == 0) {
        return -1;
    }
    uint8_t *cursor = (uint8_t *)dst_buf;
    for (uint32_t i = 0; i < block_count; i++) {
        uint64_t cur_lba = lba + i;
        uint32_t arg = dev->high_capacity ? (uint32_t)cur_lba : (uint32_t)(cur_lba * SUNXI_MMC_BLOCK_SIZE);

        mmc_writel(dev, SMHC_BLKSZ, SUNXI_MMC_BLOCK_SIZE);
        mmc_writel(dev, SMHC_BYTECNT, SUNXI_MMC_BLOCK_SIZE);

        uint32_t cmd = SMHC_CMD_START | SMHC_CMD_RESP_EXPIRE | SMHC_CMD_CHK_RESP_CRC |
                       SMHC_CMD_DATA_EXPIRE | SMHC_CMD_WAIT_PRE_OVER | SD_CMD_READ_SINGLE_BLOCK;
        mmc_writel(dev, SMHC_RINT, 0xFFFFFFFFU);
        mmc_writel(dev, SMHC_ARG, arg);
        mmc_writel(dev, SMHC_CMD, cmd);

        int rc = mmc_read_pio(dev, cursor, SUNXI_MMC_BLOCK_SIZE);
        if (rc != 0) {
            return rc;
        }
        cursor += SUNXI_MMC_BLOCK_SIZE;
    }
    return 0;
}
