#ifndef OPENQ5_SD_REMOVE_H
#define OPENQ5_SD_REMOVE_H

#include "sd_directory.h"

unsigned q5_fat_unlink(const char *path);

// Erase the full group of long entries and its final short entry.
static inline unsigned q5_fat_erase_entry(Q5FatDirectory *dir) {
	uint16_t last = dir->index;
	uint16_t first = dir->long_index == UINT16_MAX ? last : dir->long_index;
	unsigned status = q5_fat_dir_seek(dir, first);
	while (!status) {
		status = q5_fat_load(dir->volume, dir->sector);
		if (status)
			break;
		dir->entry[0] = 0xe5;
		dir->volume->dirty = 1;
		if (dir->index >= last)
			break;
		status = q5_fat_dir_next(dir);
	}
	return status == 4 ? 2 : status;
}

#endif
