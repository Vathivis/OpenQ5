#include "sd_rename.h"
#include "sd_mkdir.h"
#include "sd_remove.h"
#include "sd_mount.h"

static unsigned change_parent(Q5FatDirectory *target) {
	Q5FatVolume *volume = target->volume;
	uint32_t cluster = q5_fat_entry_cluster(volume, target->entry);
	uint32_t sector = q5_fat_sector(volume, cluster);
	if (!sector)
		return 2;
	if (q5_fat_load(volume, sector))
		return 1;
	uint8_t *parent = volume->window + 32;
	if (parent[1] == '.') {
		uint32_t start = target->start;
		if (volume->type == Q5_FAT32 && start == volume->root)
			start = 0;
		q5_fat_store_cluster(parent, start);
		volume->dirty = 1;
	}
	return 0;
}

unsigned q5_fat_rename(const char *old_path, const char *new_path) {
	const uint8_t *p = (const uint8_t *)old_path;
	unsigned drive = q5_fat_drive(&p);
	Q5FatDirectory source, target;
	unsigned status = q5_fat_mount(drive, 1, &source.volume);
	if (status)
		return status;
	uint8_t alias[12];
	source.short_name = alias;
	source.long_name = Q5_FAT_LONG_NAME;
	status = q5_fat_walk(&source, p);
	if (status)
		return status;
	status = q5_fat_check_lock(&source, 2);
	if (status)
		return status;
	if (!source.entry)
		return 4;

	// Walking the destination can replace the source sector in the window.
	uint8_t attributes = source.entry[11];
	uint8_t metadata[19];
	for (unsigned i = 0; i < sizeof(metadata); ++i)
		metadata[i] = source.entry[13 + i];
	target.volume = source.volume;
	target.short_name = alias;
	target.long_name = Q5_FAT_LONG_NAME;
	status = q5_fat_walk(&target, (const uint8_t *)new_path);
	if (status != 4)
		return status ? status : 8;
	status = q5_fat_create_entry(&target);
	if (status)
		return status;
	for (unsigned i = 0; i < sizeof(metadata); ++i)
		target.entry[13 + i] = metadata[i];
	target.entry[11] = attributes | 32;
	source.volume->dirty = 1;
	if (source.start != target.start && (attributes & 16)) {
		status = change_parent(&target);
		if (status)
			return status;
	}
	status = q5_fat_erase_entry(&source);
	return status ? status : q5_fat_sync(source.volume);
}
