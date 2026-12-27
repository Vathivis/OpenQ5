#ifndef OPENQ5_SD_MOUNT_H
#define OPENQ5_SD_MOUNT_H

#include "sd_allocate.h"

#define Q5_FAT_GENERATION (*(uint16_t *)0x2000b3c0)
#define Q5_FAT_LONG_NAME ((uint16_t *)0x2000b3cc)

static inline unsigned q5_fat_drive(const uint8_t **path) {
	const uint8_t *p = *path;
	if (*p < '0' || *p > '9' || p[1] != ':')
		return 0;
	*path += 2;
	return *p - '0';
}

static inline int q5_fat_signature(const uint8_t *p) {
	return (q5_fat_get32(p + 54) & 0xffffff) == 0x544146 ||
		(q5_fat_get32(p + 82) & 0xffffff) == 0x544146;
}

static inline void q5_fat_info(Q5FatVolume *volume) {
	uint8_t *p = volume->window;
	volume->info_dirty = 0;
	volume->info_sector = volume->volume_base + q5_fat_get16(p + 48);
	if (!q5_disk_read(volume->drive, p, volume->info_sector, 1) &&
			q5_fat_get16(p + 510) == 0xaa55 && q5_fat_get32(p) == 0x41615252 &&
			q5_fat_get32(p + 484) == 0x61417272) {
		volume->last_cluster = q5_fat_get32(p + 492);
		volume->free_clusters = q5_fat_get32(p + 488);
	}
}

static inline void q5_fat_mounted(Q5FatVolume *volume, unsigned type) {
	volume->type = type;
	volume->id = ++Q5_FAT_GENERATION;
	for (unsigned i = 0; i < 2; ++i)
		if (Q5_FAT_LOCKS[i].volume == volume)
			Q5_FAT_LOCKS[i].volume = NULL;
}

// The open path tries the whole card and then the first partition only.
static inline unsigned q5_fat_mount(unsigned drive, unsigned write, Q5FatVolume **out) {
	if (drive >= 2)
		return 11;
	Q5FatVolume *volume = Q5_FAT_VOLUMES[drive];
	if (!volume)
		return 12;
	*out = volume;
	if (volume->type) {
		unsigned status = q5_disk_status(volume->drive);
		if (!(status & 1))
			return write && (status & 4) ? 10 : 0;
	}
	volume->type = 0;
	volume->drive = drive;
	unsigned status = q5_disk_initialize(drive);
	if (status & 1)
		return 3;
	if (write && (status & 4))
		return 10;

	uint8_t *p = volume->window;
	uint32_t base = 0;
	if (q5_disk_read(drive, p, 0, 1))
		return 1;
	if (q5_fat_get16(p + 510) != 0xaa55)
		return 13;
	if (!q5_fat_signature(p)) {
		if (!p[450])
			return 13;
		base = q5_fat_get32(p + 454);
		if (q5_disk_read(drive, p, base, 1))
			return 1;
		if (q5_fat_get16(p + 510) != 0xaa55 || !q5_fat_signature(p))
			return 13;
	}
	if (q5_fat_get16(p + 11) != 512)
		return 13;
	uint32_t size = q5_fat_get16(p + 22);
	volume->fat_size = size ? size : q5_fat_get32(p + 36);
	volume->copies = p[16];
	if (volume->copies != 1 && volume->copies != 2)
		return 13;
	uint32_t tables = volume->fat_size * volume->copies;
	volume->cluster_size = p[13];
	if (!volume->cluster_size || (volume->cluster_size & (volume->cluster_size - 1)))
		return 13;
	volume->root_entries = q5_fat_get16(p + 17);
	if (volume->root_entries & 15)
		return 13;
	uint32_t total = q5_fat_get16(p + 19);
	if (!total)
		total = q5_fat_get32(p + 32);
	uint32_t reserved = q5_fat_get16(p + 14);
	uint32_t overhead = reserved + tables + (volume->root_entries >> 4);
	if (!reserved || total < overhead)
		return 13;
	uint32_t clusters = (total - overhead) / volume->cluster_size;
	if (!clusters)
		return 13;
	unsigned type = clusters >= 0xfff6 ? Q5_FAT32 : clusters >= 0xff6 ? Q5_FAT16 : Q5_FAT12;
	volume->entries = clusters + 2;
	volume->volume_base = base;
	volume->fat_base = base + reserved;
	volume->data_base = base + overhead;

	uint32_t bytes;
	if (type == Q5_FAT32) {
		if (volume->root_entries)
			return 13;
		volume->root = q5_fat_get32(p + 44);
		bytes = volume->entries * 4;
	} else {
		if (!volume->root_entries)
			return 13;
		volume->root = volume->fat_base + tables;
		bytes = type == Q5_FAT16 ? volume->entries * 2 :
			((volume->entries * 3) >> 1) + (volume->entries & 1);
	}
	if (volume->fat_size < ((bytes + 511) >> 9))
		return 13;
	volume->free_clusters = UINT32_MAX;
	volume->last_cluster = 0;
	if (type == Q5_FAT32)
		q5_fat_info(volume);
	q5_fat_mounted(volume, type);
	volume->sector = 0;
	volume->dirty = 0;
	return 0;
}

static inline unsigned q5_fat_release(Q5FatVolume *volume, uint32_t cluster) {
	if (cluster < 2 || cluster >= volume->entries)
		return 2;
	do {
		uint32_t next = q5_fat_get(volume, cluster);
		if (!next)
			break;
		if (next == 1)
			return 2;
		if (next == UINT32_MAX)
			return 1;
		unsigned status = q5_fat_put(volume, cluster, 0);
		if (status)
			return status;
		if (volume->free_clusters != UINT32_MAX) {
			++volume->free_clusters;
			volume->info_dirty = 1;
		}
		cluster = next;
	} while (cluster < volume->entries);
	return 0;
}

#endif
