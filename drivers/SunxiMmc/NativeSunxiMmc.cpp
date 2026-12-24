/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * UniXNU IOBlockStorageDevice wrapper for Allwinner A733 (sun60i-a733) SMHC0/SMHC2.
 *
 * Wraps the OS-independent PIO core (sunxi_mmc_core.c) so Apple's native
 * IOBlockStorageDriver + apfs.kext can discover and mount microSD partitions
 * directly on bare metal without Linux.
 *
 * IMPORTANT ABI NOTE (from UniXNU/scripts/build-sheng-source-storage.py):
 * When building for macOS 27.3 (UNIXNU_XNU_TARGET=macosx) on the iOS target triple,
 * compile with TARGET_OS_OSX=1 forced so IOBlockStorageDevice's vtable matches
 * Apple's macOS IOStorageFamily (doLockUnlockMedia / reportLockability / reportPollRequirements).
 */
#include <IOKit/IOLib.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/storage/IOBlockStorageDevice.h>
#include <IOKit/storage/IOStorageProtocolCharacteristics.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSString.h>

extern "C" {
#include "sunxi_mmc_regs.h"

struct sunxi_mmc_dev {
    volatile uint32_t *base;
    uint32_t rca;
    int high_capacity;
    int initialized;
    void (*udelay)(uint32_t us);
};

int sunxi_mmc_card_init(struct sunxi_mmc_dev *dev);
int sunxi_mmc_read_blocks(struct sunxi_mmc_dev *dev, uint64_t lba, uint32_t block_count, void *dst_buf);

static void xnu_mmc_udelay(uint32_t us) {
    IODelay(us);
}
}

class NativeSunxiMmc final : public IOBlockStorageDevice {
    OSDeclareDefaultStructors(NativeSunxiMmc);

private:
    IOMemoryMap *fRegisterMap = nullptr;
    struct sunxi_mmc_dev fMmc = {};
    uint64_t fBlockCount = 0;

public:
    bool init(OSDictionary *dictionary = nullptr) override;
    bool start(IOService *provider) override;
    void stop(IOService *provider) override;

    IOReturn doEjectMedia(void) override { return kIOReturnUnsupported; }
    IOReturn doFormatMedia(UInt64 byteCapacity) override { return kIOReturnUnsupported; }
    UInt32 doGetFormatCapacities(UInt64 *capacities, UInt32 capacitiesMaxCount) const override;
    IOReturn doLockUnlockMedia(bool doLock) override { return kIOReturnUnsupported; }
    IOReturn doSynchronize(UInt64 block, UInt64 nblks, IOStorageSynchronizeOptions options) override {
        return kIOReturnSuccess;
    }

    char *getVendorString(void) override { return const_cast<char *>("Allwinner"); }
    char *getProductString(void) override { return const_cast<char *>("A733 SMHC0 SD"); }
    char *getRevisionString(void) override { return const_cast<char *>("1.0"); }
    char *getAdditionalDeviceInfoString(void) override { return const_cast<char *>("UniXNU PIO"); }

    IOReturn reportBlockSize(UInt64 *blockSize) override;
    IOReturn reportEjectability(bool *isEjectable) override;
    IOReturn reportLockability(bool *isLockable) override;
    IOReturn reportMaxValidBlock(UInt64 *maxBlock) override;
    IOReturn reportMediaState(bool *mediaPresent, bool *changedState = nullptr) override;
    IOReturn reportPollRequirements(bool *pollRequired, bool *pollIsExpensive) override;
    IOReturn reportRemovability(bool *isRemovable) override;
    IOReturn reportWriteProtection(bool *isWriteProtected) override;

    IOReturn getWriteCacheState(bool *enabled) override;
    IOReturn setWriteCacheState(bool enabled) override { return kIOReturnUnsupported; }

    IOReturn doAsyncReadWrite(
        IOMemoryDescriptor *buffer,
        UInt64 block,
        UInt64 nblks,
        IOStorageAttributes *attributes,
        IOStorageCompletion *completion
    ) override;
};

#define super IOBlockStorageDevice
OSDefineMetaClassAndStructors(NativeSunxiMmc, IOBlockStorageDevice);

bool NativeSunxiMmc::init(OSDictionary *dictionary) {
    if (!super::init(dictionary)) {
        return false;
    }
    fMmc.udelay = xnu_mmc_udelay;
    return true;
}

bool NativeSunxiMmc::start(IOService *provider) {
    if (!super::start(provider)) {
        return false;
    }

    fRegisterMap = provider->mapDeviceMemoryWithIndex(0);
    if (!fRegisterMap) {
        IOLog("NativeSunxiMmc: failed to map SMHC0 MMIO registers\n");
        return false;
    }
    fMmc.base = reinterpret_cast<volatile uint32_t *>(fRegisterMap->getVirtualAddress());

    int rc = sunxi_mmc_card_init(&fMmc);
    if (rc != 0) {
        IOLog("NativeSunxiMmc: card init failed (rc=%d)\n", rc);
        fRegisterMap->release();
        fRegisterMap = nullptr;
        return false;
    }

    /* Stage 1 default capacity placeholder (64 GiB) until CMD9 CSD parsing is added. */
    fBlockCount = (64ULL * 1024ULL * 1024ULL * 1024ULL) / SUNXI_MMC_BLOCK_SIZE;

    setProperty(kIOPropertyProtocolCharacteristicsKey,
                OSDictionary::withCapacity(1));
    setProperty("Physical Interconnect", "SD");
    IOLog("NativeSunxiMmc: SMHC0 ready (hc=%d, rca=0x%x)\n", fMmc.high_capacity, fMmc.rca);

    registerService();
    return true;
}

void NativeSunxiMmc::stop(IOService *provider) {
    if (fRegisterMap) {
        fRegisterMap->release();
        fRegisterMap = nullptr;
    }
    fMmc.base = nullptr;
    fMmc.initialized = 0;
    super::stop(provider);
}

UInt32 NativeSunxiMmc::doGetFormatCapacities(UInt64 *capacities, UInt32 capacitiesMaxCount) const {
    if (capacities && capacitiesMaxCount >= 1) {
        capacities[0] = fBlockCount * SUNXI_MMC_BLOCK_SIZE;
    }
    return 1;
}

IOReturn NativeSunxiMmc::reportBlockSize(UInt64 *blockSize) {
    if (!blockSize) {
        return kIOReturnBadArgument;
    }
    *blockSize = SUNXI_MMC_BLOCK_SIZE;
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportEjectability(bool *isEjectable) {
    if (!isEjectable) {
        return kIOReturnBadArgument;
    }
    *isEjectable = false;
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportLockability(bool *isLockable) {
    if (!isLockable) {
        return kIOReturnBadArgument;
    }
    *isLockable = false;
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportMaxValidBlock(UInt64 *maxBlock) {
    if (!maxBlock || fBlockCount == 0) {
        return kIOReturnNoMedia;
    }
    *maxBlock = fBlockCount - 1;
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportMediaState(bool *mediaPresent, bool *changedState) {
    if (mediaPresent) {
        *mediaPresent = (fMmc.initialized != 0);
    }
    if (changedState) {
        *changedState = false;
    }
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportPollRequirements(bool *pollRequired, bool *pollIsExpensive) {
    if (pollRequired) {
        *pollRequired = false;
    }
    if (pollIsExpensive) {
        *pollIsExpensive = false;
    }
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportRemovability(bool *isRemovable) {
    if (!isRemovable) {
        return kIOReturnBadArgument;
    }
    *isRemovable = false;
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::reportWriteProtection(bool *isWriteProtected) {
    if (!isWriteProtected) {
        return kIOReturnBadArgument;
    }
    *isWriteProtected = true; /* Stage 1 PIO core is read-only for safety */
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::getWriteCacheState(bool *enabled) {
    if (!enabled) {
        return kIOReturnBadArgument;
    }
    *enabled = false;
    return kIOReturnSuccess;
}

IOReturn NativeSunxiMmc::doAsyncReadWrite(
    IOMemoryDescriptor *buffer,
    UInt64 block,
    UInt64 nblks,
    IOStorageAttributes *attributes,
    IOStorageCompletion *completion
) {
    (void)attributes;
    if (!buffer || !fMmc.initialized) {
        return kIOReturnNotReady;
    }
    if (buffer->getDirection() != kIODirectionIn) {
        return kIOReturnNotWritable;
    }
    if (block + nblks > fBlockCount) {
        return kIOReturnBadArgument;
    }

    const uint64_t totalBytes = nblks * SUNXI_MMC_BLOCK_SIZE;
    void *bounce = IOMallocData(static_cast<vm_size_t>(totalBytes));
    if (!bounce) {
        return kIOReturnNoMemory;
    }

    int rc = sunxi_mmc_read_blocks(&fMmc, block, static_cast<uint32_t>(nblks), bounce);
    IOReturn status = (rc == 0) ? kIOReturnSuccess : kIOReturnIOError;
    uint64_t actual = 0;

    if (status == kIOReturnSuccess) {
        actual = buffer->writeBytes(0, bounce, static_cast<IOByteCount>(totalBytes));
        if (actual != totalBytes) {
            status = kIOReturnUnderrun;
        }
    }
    IOFreeData(bounce, static_cast<vm_size_t>(totalBytes));

    if (completion && completion->action) {
        completion->action(completion->target, completion->parameter, status, actual);
    }
    return kIOReturnSuccess;
}
