#include "sd_open.h"
#include "sd_mount.h"

static unsigned truncate_entry(Q5FatDirectory *dir) {
	Q5FatVolume *volume = dir->volume;
	uint8_t *entry = dir->entry;
	q5_fat_put32(entry + 14, q5_fat_timestamp());
	entry[11] = 0;
	q5_fat_put32(entry + 28, 0);
	uint32_t cluster = q5_fat_entry_cluster(volume, entry);
	q5_fat_put16(entry + 26, 0);
	q5_fat_put16(entry + 20, 0);
	volume->dirty = 1;
	if (!cluster)
		return 0;
	uint32_t sector = volume->sector;
	unsigned status = q5_fat_release(volume, cluster);
	if (status)
		return status;
	volume->last_cluster = cluster - 1;
	return q5_fat_load(volume, sector);
}

unsigned q5_file_open(Q5File *file, const char *path, unsigned mode) {
	if (!file)
		return 9;
	file->volume = NULL;
	mode &= 31;
	unsigned write = (mode & ~Q5_FILE_READ) != 0;
	const uint8_t *p = (const uint8_t *)path;
	unsigned drive = q5_fat_drive(&p);
	Q5FatDirectory dir;
	unsigned status = q5_fat_mount(drive, write, &dir.volume);
	if (status)
		return status;

	uint8_t alias[12];
	dir.short_name = alias;
	dir.long_name = Q5_FAT_LONG_NAME;
	status = q5_fat_walk(&dir, p);
	if (!status)
		status = dir.entry ? q5_fat_check_lock(&dir, write) : 6;
	if (mode & (Q5_CREATE_NEW | Q5_CREATE_ALWAYS | Q5_OPEN_ALWAYS)) {
		if (status == 4) {
			if (Q5_FAT_LOCKS[0].volume && Q5_FAT_LOCKS[1].volume)
				return 18;
			status = q5_fat_create_entry(&dir);
			if (status)
				return status;
			mode |= Q5_CREATE_ALWAYS;
		} else if (status) {
			return status;
		} else if (dir.entry[11] & 0x11) {
			return 7;
		} else if (mode & Q5_CREATE_NEW) {
			return 8;
		}
		if (mode & Q5_CREATE_ALWAYS) {
			status = truncate_entry(&dir);
			if (status)
				return status;
			mode |= Q5_FILE_CHANGED;
		}
	} else {
		if (status)
			return status;
		if (dir.entry[11] & 16)
			return 4;
		if ((mode & Q5_FILE_WRITE) && (dir.entry[11] & 1))
			return 7;
	}

	file->dir_sector = dir.volume->sector;
	file->entry = dir.entry;
	file->lock = q5_fat_take_lock(&dir, write);
	if (!file->lock)
		return 2;
	file->flags = mode;
	file->start = q5_fat_entry_cluster(dir.volume, dir.entry);
	file->size = q5_fat_get32(dir.entry + 28);
	file->position = 0;
	file->sector = 0;
	file->volume = dir.volume;
	file->id = dir.volume->id;
	return 0;
}
