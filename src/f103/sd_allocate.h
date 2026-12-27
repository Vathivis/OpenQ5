#ifndef OPENQ5_SD_ALLOCATE_H
#define OPENQ5_SD_ALLOCATE_H

#include "sd_directory.h"

uint32_t q5_fat_allocate(Q5FatVolume *volume, uint32_t previous);
unsigned q5_fat_create_entry(Q5FatDirectory *dir);

// Stock inlines the entry update for allocation, truncation and removal.
// Preserve the other half of a packed byte and the four reserved FAT32 bits.
static inline unsigned q5_fat_put(Q5FatVolume *volume, uint32_t cluster, uint32_t value) {
	if (cluster < 2 || cluster >= volume->entries)
		return 2;
	unsigned status = 0;
	uint8_t *window = volume->window;
	switch (volume->type) {
	case Q5_FAT12: {
		uint32_t byte = cluster + (cluster >> 1);
		status = q5_fat_load(volume, volume->fat_base + (byte >> 9));
		if (status)
			break;
		uint8_t *p = window + (byte & 511);
		*p = cluster & 1 ? (*p & 15) | (value << 4) : value;
		volume->dirty = 1;
		++byte;
		status = q5_fat_load(volume, volume->fat_base + (byte >> 9));
		if (!status) {
			p = window + (byte & 511);
			*p = cluster & 1 ? value >> 4 : (*p & 0xf0) | ((value >> 8) & 15);
		}
		break;
	}
	case Q5_FAT16:
		status = q5_fat_load(volume, volume->fat_base + (cluster >> 8));
		if (!status)
			q5_fat_put16(window + 2 * (cluster & 255), value);
		break;
	case Q5_FAT32:
		status = q5_fat_load(volume, volume->fat_base + (cluster >> 7));
		if (!status) {
			uint8_t *p = window + 4 * (cluster & 127);
			q5_fat_put32(p, value | (q5_fat_get32(p) & 0xf0000000));
		}
		break;
	default:
		status = 2;
	}
	// The error paths at 0xa0a6 and 0xa232 also set this bit.
	volume->dirty = 1;
	return status;
}

#endif
