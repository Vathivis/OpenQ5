#include "sd_fat.h"

unsigned q5_volume_register(int drive, Q5FatVolume *volume) {
	if (drive >= 2)
		return 11;
	Q5FatVolume *old = Q5_FAT_VOLUMES[drive];
	if (old) {
		for (unsigned i = 0; i < 2; ++i)
			if (Q5_FAT_LOCKS[i].volume == old)
				Q5_FAT_LOCKS[i].volume = NULL;
		old->type = 0;
	}
	if (volume)
		volume->type = 0;
	Q5_FAT_VOLUMES[drive] = volume;
	return 0;
}

static int matches(const Q5FatLock *slot, const Q5FatDirectory *dir) {
	return slot->volume == dir->volume && slot->start == dir->start && slot->index == dir->index;
}

unsigned q5_fat_check_lock(const Q5FatDirectory *dir, unsigned access) {
	unsigned available = 0;
	for (unsigned i = 0; i < 2; ++i) {
		Q5FatLock *slot = &Q5_FAT_LOCKS[i];
		if (!slot->volume)
			++available;
		else if (matches(slot, dir))
			return access || slot->holders == 0x100 ? 16 : 0;
	}
	return available || access == 2 ? 0 : 18;
}

unsigned q5_fat_take_lock(const Q5FatDirectory *dir, unsigned write) {
	unsigned i = 0;
	while (i < 2 && !matches(&Q5_FAT_LOCKS[i], dir))
		++i;
	if (i == 2) {
		i = Q5_FAT_LOCKS[0].volume != NULL;
		if (Q5_FAT_LOCKS[i].volume)
			return 0;
		Q5_FAT_LOCKS[i] = (Q5FatLock){dir->volume, dir->start, dir->index, 0};
	}
	Q5FatLock *slot = &Q5_FAT_LOCKS[i];
	if (write && slot->holders)
		return 0;
	slot->holders = write ? 0x100 : slot->holders + 1;
	return i + 1;
}

unsigned q5_fat_flush(Q5FatVolume *volume) {
	if (!volume->dirty)
		return 0;
	uint32_t sector = volume->sector;
	if (q5_disk_write(volume->drive, volume->window, sector, 1))
		return 1;
	volume->dirty = 0;
	// Only the primary write decides the result. Stock ignores mirror failures.
	if (sector >= volume->fat_base && sector < volume->fat_base + volume->fat_size) {
		for (unsigned i = 1; i < volume->copies; ++i) {
			sector += volume->fat_size;
			q5_disk_write(volume->drive, volume->window, sector, 1);
		}
	}
	return 0;
}

unsigned q5_fat_sync(Q5FatVolume *volume) {
	if (q5_fat_flush(volume))
		return 1;
	if (volume->type == Q5_FAT32 && volume->info_dirty) {
		volume->sector = 0;
		uint8_t *info = volume->window;
		for (unsigned i = 0; i < Q5_SECTOR_SIZE; ++i)
			info[i] = 0;
		q5_fat_put32(info, 0x41615252);
		q5_fat_put32(info + 484, 0x61417272);
		q5_fat_put32(info + 488, volume->free_clusters);
		q5_fat_put32(info + 492, volume->last_cluster);
		q5_fat_put16(info + 510, 0xaa55);
		q5_disk_write(volume->drive, info, volume->info_sector, 1);
		volume->info_dirty = 0;
	}
	return q5_disk_control(volume->drive, 0, NULL) != 0;
}

uint32_t q5_fat_get(Q5FatVolume *volume, uint32_t cluster) {
	if (cluster < 2 || cluster >= volume->entries)
		return 1;
	uint8_t *window = volume->window;
	switch (volume->type) {
	case Q5_FAT12: {
		// One packed entry can span two sectors.
		uint32_t byte = cluster + (cluster >> 1);
		if (q5_fat_load(volume, volume->fat_base + (byte >> 9)))
			return UINT32_MAX;
		unsigned value = window[byte & 511];
		++byte;
		if (q5_fat_load(volume, volume->fat_base + (byte >> 9)))
			return UINT32_MAX;
		value |= window[byte & 511] << 8;
		return cluster & 1 ? value >> 4 : value & 0xfff;
	}
	case Q5_FAT16:
		if (q5_fat_load(volume, volume->fat_base + (cluster >> 8)))
			return UINT32_MAX;
		return q5_fat_get16(window + 2 * (cluster & 255));
	case Q5_FAT32:
		if (q5_fat_load(volume, volume->fat_base + (cluster >> 7)))
			return UINT32_MAX;
		return q5_fat_get32(window + 4 * (cluster & 127)) & 0x0fffffff;
	default:
		return UINT32_MAX;
	}
}
