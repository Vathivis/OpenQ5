#ifndef OPENQ5_SD_CARD_H
#define OPENQ5_SD_CARD_H

#include <stddef.h>
#include <stdint.h>

enum {
	Q5_SD_V1 = 0, Q5_SD_V2 = 1, Q5_SD_HC = 2,
	Q5_SD_MMC = 3, Q5_SD_IO = 4, Q5_SD_MMC_HC = 7
};

typedef struct {
	uint8_t structure, version, reserved, access_time, clock_cycles, transfer_speed;
	uint16_t command_classes;
	uint8_t read_length, partial_read, write_misaligned, read_misaligned, dsr, reserved2;
	uint32_t device_size;
	uint8_t min_read, max_read, min_write, max_write, multiplier;
	uint8_t erase_single, erase_size, protect_group_size, protect_enabled;
	uint8_t ecc, write_factor, write_length, partial_write, reserved3, content_protection;
	uint8_t format_group, copy, permanent_protect, temporary_protect, format, ecc_code, crc, end;
} Q5SdCsd;

typedef struct {
	uint8_t manufacturer;
	uint16_t oem;
	uint32_t product;
	uint8_t product_end, revision;
	uint32_t serial;
	uint8_t reserved;
	uint16_t date;
	uint8_t crc, end;
} Q5SdCid;

typedef struct {
	Q5SdCsd csd;
	Q5SdCid cid;
	uint64_t capacity;
	uint32_t block_size;
	uint16_t rca;
	uint8_t type;
} Q5SdCardInfo;

typedef struct {
	Q5SdCardInfo info;
	uint32_t csd[4], cid[4];
	uint8_t type, mode;
	volatile uint8_t stop;
	volatile int8_t error;
	volatile uint8_t complete;
	uint32_t rca;
} Q5SdState;

_Static_assert(offsetof(Q5SdCardInfo, cid) == 0x2c, "F103 decoded CID");
_Static_assert(offsetof(Q5SdCardInfo, capacity) == 0x48, "F103 capacity");
_Static_assert(offsetof(Q5SdState, csd) == 0x58, "F103 CSD response");
_Static_assert(offsetof(Q5SdState, stop) == 0x7a, "F103 transfer flags");
_Static_assert(offsetof(Q5SdState, rca) == 0x80, "F103 relative address");

#define Q5_SD_STATE ((Q5SdState *)0x20001a48)

unsigned q5_sd_decode_info(Q5SdCardInfo *info);
void q5_sdio_irq(void);

#endif
