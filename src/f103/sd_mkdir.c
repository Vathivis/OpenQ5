#include "sd_mkdir.h"
#include "sd_file.h"
#include "sd_mount.h"

static void directory_record(uint8_t *entry, uint32_t cluster, uint32_t stamp) {
	entry[11] = 16;
	q5_fat_put32(entry + 22, stamp);
	q5_fat_store_cluster(entry, cluster);
}

static void clear_window(uint8_t *p) {
	for (unsigned i = 0; i < Q5_SECTOR_SIZE; ++i)
		p[i] = 0;
}

static unsigned initialize_child(Q5FatDirectory *dir, uint32_t cluster, uint32_t stamp) {
	Q5FatVolume *volume = dir->volume;
	if (q5_fat_flush(volume))
		return 1;
	uint32_t sector = q5_fat_sector(volume, cluster);
	uint8_t *p = volume->window;
	clear_window(p);
	p[0] = '.';
	for (unsigned i = 1; i < 11; ++i)
		p[i] = ' ';
	directory_record(p, cluster, stamp);
	for (unsigned i = 0; i < 32; ++i)
		p[i + 32] = p[i];
	p[33] = '.';
	uint32_t parent = dir->start;
	if (volume->type == Q5_FAT32 && parent == volume->root)
		parent = 0;
	q5_fat_store_cluster(p + 32, parent);

	for (unsigned i = 0; i < volume->cluster_size; ++i) {
		volume->sector = sector++;
		volume->dirty = 1;
		if (q5_fat_flush(volume))
			return 1;
		clear_window(p);
	}
	return q5_fat_create_entry(dir);
}

unsigned q5_fat_mkdir(const char *path) {
	uint32_t stamp = q5_fat_timestamp();
	const uint8_t *p = (const uint8_t *)path;
	unsigned drive = q5_fat_drive(&p);
	Q5FatDirectory dir;
	unsigned status = q5_fat_mount(drive, 1, &dir.volume);
	if (status)
		return status;
	uint8_t alias[12];
	dir.short_name = alias;
	dir.long_name = Q5_FAT_LONG_NAME;
	status = q5_fat_walk(&dir, p);
	if (status != 4)
		return status ? status : 8;

	uint32_t cluster = q5_fat_allocate(dir.volume, 0);
	if (!cluster)
		return 7;
	if (cluster == 1)
		return 2;
	if (cluster == UINT32_MAX)
		return 1;

	status = initialize_child(&dir, cluster, stamp);
	if (status) {
		// Stock keeps the original error even if releasing the new chain fails.
		q5_fat_release(dir.volume, cluster);
		return status;
	}
	directory_record(dir.entry, cluster, stamp);
	dir.volume->dirty = 1;
	return q5_fat_sync(dir.volume);
}
