#include "sd_directory.h"

static int match_long(const uint8_t *entry, const uint16_t *name) {
	unsigned index = ((entry[0] & ~0x40u) - 1) * 13;
	uint16_t c = 1;
	for (unsigned j = 0; j < 13; ++j) {
		uint16_t next = q5_fat_get16(entry + q5_fat_char_offset(j));
		if (c) {
			c = q5_fat_upper(next);
			if (index >= 255 || c != q5_fat_upper(name[index++]))
				return 0;
		} else if (next != 0xffff)
			return 0;
	}
	return !(entry[0] & 0x40) || !c || !name[index];
}

static int match_short(const uint8_t *entry, const uint8_t *alias) {
	if (alias[11] & Q5_NAME_LOSS)
		return 0;
	for (unsigned i = 0; i < 11; ++i)
		if (alias[i] != entry[i])
			return 0;
	return 1;
}

unsigned q5_fat_find(Q5FatDirectory *dir) {
	unsigned status = q5_fat_dir_seek(dir, 0);
	uint8_t ordinal = 255, checksum = 255;
	while (!status) {
		if (q5_fat_load(dir->volume, dir->sector))
			return 1;
		const uint8_t *entry = dir->entry;
		uint8_t first = entry[0], attr = entry[11] & 0x3f;
		if (!first)
			return 4;
		if (first == 0xe5 || ((attr & 8) && attr != 15)) {
			ordinal = 255;
		} else if (attr == 15) {
			if (dir->long_name) {
				if (first & 0x40) {
					first &= ~0x40;
					ordinal = first;
					checksum = entry[13];
					dir->long_index = dir->index;
				}
				if (first == ordinal && entry[13] == checksum && match_long(entry, dir->long_name))
					--ordinal;
				else
					ordinal = 255;
			}
		} else {
			if (!ordinal && q5_fat_name_sum(entry) == checksum)
				return 0;
			dir->long_index = UINT16_MAX;
			ordinal = 255;
			if (match_short(entry, dir->short_name))
				return 0;
		}
		status = q5_fat_dir_next(dir);
	}
	return status;
}

unsigned q5_fat_walk(Q5FatDirectory *dir, const uint8_t *path) {
	if (*path == '/' || *path == '\\')
		++path;
	dir->start = 0;
	if (*path < 32) {
		unsigned status = q5_fat_dir_seek(dir, 0);
		dir->entry = NULL;
		return status;
	}
	for (;;) {
		unsigned status = q5_fat_component(dir, &path);
		if (status)
			return status;
		status = q5_fat_find(dir);
		if (dir->short_name[11] & Q5_NAME_LAST)
			return status;
		if (status)
			return status == 4 ? 5 : status;
		if (!(dir->entry[11] & 16))
			return 5;
		dir->start = q5_fat_entry_cluster(dir->volume, dir->entry);
	}
}
