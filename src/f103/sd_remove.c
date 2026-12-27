#include "sd_remove.h"
#include "sd_mount.h"

// Unlink has a different mount path. Save all four candidates before the
// next sector read replaces the partition table in the window.
static unsigned boot_sector(Q5FatVolume *volume, uint32_t *base) {
	uint8_t *p = volume->window;
	*base = 0;
	if (q5_disk_read(volume->drive, p, 0, 1))
		return 1;
	if (q5_fat_get16(p + 510) != 0xaa55)
		return 13;
	if (q5_fat_signature(p))
		return 0;

	uint32_t partitions[4];
	for (unsigned i = 0; i < 4; ++i) {
		const uint8_t *record = p + 446 + 16 * i;
		partitions[i] = record[4] ? q5_fat_get32(record + 8) : 0;
	}
	unsigned status = 13;
	for (unsigned i = 0; i < 4; ++i) {
		status = 13;
		if (!partitions[i])
			continue;
		if (q5_disk_read(volume->drive, p, partitions[i], 1)) {
			status = 1;
			continue;
		}
		if (q5_fat_get16(p + 510) == 0xaa55 && q5_fat_signature(p)) {
			*base = partitions[i];
			return 0;
		}
	}
	return status;
}

static unsigned mount_for_removal(Q5FatVolume *volume, unsigned drive) {
	if (volume->type) {
		unsigned status = q5_disk_status(volume->drive);
		if (!(status & 1))
			return (status & 4) ? 10 : 0;
	}
	volume->type = 0;
	volume->drive = drive;
	unsigned status = q5_disk_initialize(drive);
	if (status & 1)
		return 3;
	if (status & 4)
		return 10;
	uint32_t base;
	status = boot_sector(volume, &base);
	if (status)
		return status;

	const uint8_t *p = volume->window;
	if (q5_fat_get16(p + 11) != Q5_SECTOR_SIZE)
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
	volume->last_cluster = UINT32_MAX;
	volume->info_dirty = 0x80;
	if (type == Q5_FAT32 && q5_fat_get16(p + 48) == 1 && !q5_fat_load(volume, base + 1)) {
		volume->info_dirty = 0;
		if (q5_fat_get16(p + 510) == 0xaa55 && q5_fat_get32(p) == 0x41615252 &&
				q5_fat_get32(p + 484) == 0x61417272) {
			volume->free_clusters = q5_fat_get32(p + 488);
			volume->last_cluster = q5_fat_get32(p + 492);
		}
	}
	q5_fat_mounted(volume, type);
	return 0;
}

// A scan for children still writes the shared VFAT name buffer.
static int copy_fragment(const uint8_t *entry) {
	unsigned index = ((entry[0] & 63u) - 1) * 13;
	uint16_t code = 1;
	for (unsigned i = 0; i < 13; ++i) {
		uint16_t next = q5_fat_get16(entry + q5_fat_char_offset(i));
		if (code) {
			if (index >= 255)
				return 0;
			Q5_FAT_LONG_NAME[index++] = code = next;
		} else if (next != UINT16_MAX) {
			return 0;
		}
	}
	if (entry[0] & 64) {
		if (index >= 255)
			return 0;
		Q5_FAT_LONG_NAME[index] = 0;
	}
	return 1;
}

static unsigned check_empty(Q5FatVolume *volume, uint32_t start) {
	Q5FatDirectory child;
	child.volume = volume;
	child.start = start;
	unsigned status = q5_fat_dir_seek(&child, 2);
	if (status)
		return status;
	uint8_t ordinal = 255, check = 255;
	while (child.sector) {
		if (q5_fat_load(volume, child.sector))
			return 1;
		const uint8_t *entry = child.entry;
		uint8_t first = entry[0], attr = entry[11] & 63;
		if (!first)
			return 0;
		if (first == 0xe5 || first == '.' || attr == 8) {
			ordinal = 255;
		} else if (attr == 15) {
			if (first & 64) {
				check = entry[13];
				ordinal = first &= ~64;
			}
			if (first == ordinal && check == entry[13] && copy_fragment(entry))
				--ordinal;
			else
				ordinal = 255;
		} else {
			return 7;
		}
		status = q5_fat_dir_next(&child);
		if (status)
			return status == 4 ? 0 : status;
	}
	return 0;
}

unsigned q5_fat_unlink(const char *path) {
	if (!path)
		return 11;
	const uint8_t *p = (const uint8_t *)path;
	const uint8_t *end = p;
	while (*end >= 32 && *end != ':')
		++end;
	unsigned drive = 0;
	if (*end == ':') {
		if (end != p + 1 || *p < '0' || *p > '1')
			return 11;
		drive = *p - '0';
		p += 2;
	}
	Q5FatVolume *volume = Q5_FAT_VOLUMES[drive];
	if (!volume)
		return 12;
	unsigned status = mount_for_removal(volume, drive);
	if (status)
		return status;

	Q5FatDirectory dir;
	uint8_t alias[12];
	dir.volume = volume;
	dir.short_name = alias;
	dir.long_name = Q5_FAT_LONG_NAME;
	status = q5_fat_walk(&dir, p);
	if (status)
		return status;
	status = q5_fat_check_lock(&dir, 2);
	if (status)
		return status;
	if (!dir.entry)
		return 6;
	if (dir.entry[11] & 1)
		return 7;
	uint32_t cluster = q5_fat_entry_cluster(volume, dir.entry);
	if (cluster && (dir.entry[11] & 16)) {
		status = check_empty(volume, cluster);
		if (status)
			return status;
	}
	status = q5_fat_erase_entry(&dir);
	if (!status && cluster)
		status = q5_fat_release(volume, cluster);
	return status ? status : q5_fat_sync(volume);
}
