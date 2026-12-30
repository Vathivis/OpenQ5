#ifndef OPENQ5_SD_DIRECTORY_H
#define OPENQ5_SD_DIRECTORY_H

#include "sd_fat.h"

enum {
	Q5_NAME_LOSS = 1, Q5_NAME_LONG = 2, Q5_NAME_LAST = 4,
	Q5_NAME_LOWER_BASE = 8, Q5_NAME_LOWER_EXT = 16
};

uint16_t q5_fat_convert(uint16_t code, unsigned to_unicode);
uint16_t q5_fat_upper(uint16_t code);
unsigned q5_fat_component(Q5FatDirectory *dir, const uint8_t **path);
unsigned q5_fat_find(Q5FatDirectory *dir);
unsigned q5_fat_walk(Q5FatDirectory *dir, const uint8_t *path);

static inline uint32_t q5_fat_entry_cluster(const Q5FatVolume *volume, const uint8_t *entry) {
	uint32_t n = q5_fat_get16(entry + 26);
	if (volume->type == Q5_FAT32)
		n |= (uint32_t)q5_fat_get16(entry + 20) << 16;
	return n;
}

static inline uint8_t q5_fat_name_sum(const uint8_t *name) {
	uint8_t sum = 0;
	for (unsigned i = 0; i < 11; ++i)
		sum = ((sum >> 1) | (sum << 7)) + name[i];
	return sum;
}

// A long directory entry has three separate UTF-16 fields.
static inline unsigned q5_fat_char_offset(unsigned i) {
	return 2 * i + (i < 5 ? 1 : i < 11 ? 4 : 6);
}

static inline unsigned q5_fat_dir_seek(Q5FatDirectory *dir, uint16_t index) {
	Q5FatVolume *volume = dir->volume;
	uint32_t cluster = dir->start;
	dir->index = index;
	if (cluster == 1 || cluster >= volume->entries)
		return 2;
	if (!cluster && volume->type == Q5_FAT32)
		cluster = volume->root;
	if (cluster) {
		unsigned stride = volume->cluster_size * 16;
		while (index >= stride) {
			cluster = q5_fat_get(volume, cluster);
			if (cluster == UINT32_MAX)
				return 1;
			if (cluster < 2 || cluster >= volume->entries)
				return 2;
			index -= stride;
		}
		dir->cluster = cluster;
		dir->sector = q5_fat_sector(volume, cluster) + (index >> 4);
	} else {
		dir->cluster = 0;
		if (index >= volume->root_entries)
			return 2;
		dir->sector = volume->root + (index >> 4);
	}
	dir->entry = volume->window + (index & 15) * 32;
	return 0;
}

static inline unsigned q5_fat_dir_next(Q5FatDirectory *dir) {
	Q5FatVolume *volume = dir->volume;
	uint16_t next = dir->index + 1;
	if (!next || !dir->sector)
		return 4;
	if (!(next & 15)) {
		++dir->sector;
		if (!dir->cluster) {
			if (next >= volume->root_entries)
				return 4;
		} else if (!((next >> 4) & (volume->cluster_size - 1))) {
			uint32_t cluster = q5_fat_get(volume, dir->cluster);
			if (cluster < 2)
				return 2;
			if (cluster == UINT32_MAX)
				return 1;
#if defined(OPENQ5_NATIVE) && OPENQ5_REVISION >= 14
			// A partial root scan cannot confirm that no update is pending.
			if (volume->type == Q5_FAT32 && cluster >= volume->entries && cluster < 0x0ffffff8)
				return 2;
#endif
			if (cluster >= volume->entries)
				return 4;
			dir->cluster = cluster;
			dir->sector = q5_fat_sector(volume, cluster);
		}
	}
	dir->index = next;
	dir->entry = volume->window + (next & 15) * 32;
	return 0;
}

#endif
