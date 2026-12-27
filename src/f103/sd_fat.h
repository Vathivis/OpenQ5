#ifndef OPENQ5_SD_FAT_H
#define OPENQ5_SD_FAT_H

#include <stddef.h>
#include "sd_disk.h"

enum { Q5_FAT12 = 1, Q5_FAT16, Q5_FAT32, Q5_SECTOR_SIZE = 512 };

typedef struct {
	uint8_t type, drive, cluster_size, copies;
	uint8_t dirty, info_dirty;
	uint16_t id, root_entries;
	uint32_t last_cluster, free_clusters, info_sector;
	uint32_t entries, fat_size, volume_base, fat_base, root, data_base;
	uint32_t sector;
	uint8_t window[Q5_SECTOR_SIZE];
} Q5FatVolume;

typedef struct {
	Q5FatVolume *volume;
	uint16_t id, index;
	uint32_t start, cluster, sector;
	uint8_t *entry, *short_name;
	uint16_t *long_name;
	uint16_t long_index;
} Q5FatDirectory;

typedef struct {
	Q5FatVolume *volume;
	uint32_t start;
	uint16_t index, holders;
} Q5FatLock;

_Static_assert(offsetof(Q5FatVolume, window) == 0x34, "F103 FAT window");
_Static_assert(offsetof(Q5FatDirectory, long_index) == 0x20, "F103 directory layout");
_Static_assert(sizeof(Q5FatLock) == 12, "F103 lock stride");

#define Q5_FAT_LOCKS ((Q5FatLock *)0x2000b3a8)
#define Q5_FAT_VOLUMES ((Q5FatVolume **)0x2000b3c4)

unsigned q5_volume_register(int drive, Q5FatVolume *volume);
unsigned q5_fat_check_lock(const Q5FatDirectory *dir, unsigned access);
unsigned q5_fat_take_lock(const Q5FatDirectory *dir, unsigned write);
unsigned q5_fat_flush(Q5FatVolume *volume);
unsigned q5_fat_sync(Q5FatVolume *volume);
uint32_t q5_fat_get(Q5FatVolume *volume, uint32_t cluster);

static inline uint16_t q5_fat_get16(const uint8_t *p) {
	return p[0] | p[1] << 8;
}

static inline uint32_t q5_fat_get32(const uint8_t *p) {
	return q5_fat_get16(p) | (uint32_t)q5_fat_get16(p + 2) << 16;
}

static inline void q5_fat_put16(uint8_t *p, uint16_t value) {
	p[0] = value;
	p[1] = value >> 8;
}

static inline void q5_fat_put32(uint8_t *p, uint32_t value) {
	q5_fat_put16(p, value);
	q5_fat_put16(p + 2, value >> 16);
}

static inline unsigned q5_fat_load(Q5FatVolume *volume, uint32_t sector) {
	if (sector != volume->sector) {
		if (q5_fat_flush(volume) || q5_disk_read(volume->drive, volume->window, sector, 1))
			return 1;
		volume->sector = sector;
	}
	return 0;
}

static inline uint32_t q5_fat_sector(const Q5FatVolume *volume, uint32_t cluster) {
	if (cluster - 2 >= volume->entries - 2)
		return 0;
	return volume->data_base + (cluster - 2) * volume->cluster_size;
}

#endif
