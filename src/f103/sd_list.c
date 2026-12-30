#include "sd_list.h"
#include "sd_mount.h"

// Thumb Clang sets the frame pointer to the saved R7, directly below LR.
#define INCOMING_SP ((uintptr_t)__builtin_frame_address(0) + 2 * sizeof(uint32_t))

static uint8_t name_byte(uint8_t c, unsigned lower) {
	return lower && c >= 'A' && c <= 'Z' ? c + 32 : c;
}

void q5_fat_file_info(const Q5FatDirectory *dir, Q5FileInfo *info) {
	uint8_t *out = info->name;
	if (dir->sector) {
		const uint8_t *entry = dir->entry;
		unsigned flags = entry[12];
		for (unsigned i = 0; i < 8 && entry[i] != ' '; ++i) {
			uint8_t c = entry[i] == 5 ? 0xe5 : entry[i];
			*out++ = name_byte(c, flags & Q5_NAME_LOWER_BASE);
		}
		if (entry[8] != ' ') {
			*out++ = '.';
			for (unsigned i = 8; i < 11 && entry[i] != ' '; ++i)
				*out++ = name_byte(entry[i], flags & Q5_NAME_LOWER_EXT);
		}
		info->attributes = entry[11];
		info->size = q5_fat_get32(entry + 28);
		info->date = q5_fat_get16(entry + 24);
		info->time = q5_fat_get16(entry + 22);
	}
	*out = 0;

	out = info->long_name;
	if (!out || !info->capacity)
		return;
	unsigned used = 0;
	if (dir->sector && dir->long_index != UINT16_MAX) {
		for (const uint16_t *p = dir->long_name; *p; ++p) {
			uint16_t code = q5_fat_convert(*p, 0);
			if (code > 255)
				out[used++] = code >> 8;
			if (!code || used >= info->capacity - 1) {
				used = 0;
				break;
			}
			out[used++] = code;
		}
	}
	out[used] = 0;
}

unsigned q5_directory_open(Q5FatDirectory *dir, const char *path) {
	if (!dir)
		return 9;
	const uint8_t *p = (const uint8_t *)path;
	unsigned drive = q5_fat_drive(&p);
	dir->volume = NULL;
	unsigned status = q5_fat_mount(drive, 0, &dir->volume);
	if (!status) {
		uint8_t alias[12];
		dir->short_name = alias;
		dir->long_name = Q5_FAT_LONG_NAME;
		status = q5_fat_walk(dir, p);
		// Stock leaves the address of its expired alias buffer in the object.
		// Preserve that value relative to the incoming SP. Never read through it.
		dir->short_name = (uint8_t *)(INCOMING_SP - 48);
		if (status == 4)
			status = 5;
		if (!status && dir->entry) {
			if (dir->entry[11] & 16)
				dir->start = q5_fat_entry_cluster(dir->volume, dir->entry);
			else
				status = 5;
		}
		if (!status) {
			dir->id = dir->volume->id;
			status = q5_fat_dir_seek(dir, 0);
		}
	}
	if (status)
		dir->volume = NULL;
	return status;
}

static int copy_part(Q5FatDirectory *dir) {
	const uint8_t *entry = dir->entry;
	unsigned index = ((entry[0] & 63u) - 1) * 13;
	uint16_t code = 1;
	for (unsigned j = 0; j < 13; ++j) {
		uint16_t next = q5_fat_get16(entry + q5_fat_char_offset(j));
		if (code) {
			if (index >= 255)
				return 0;
			dir->long_name[index++] = code = next;
		} else if (next != UINT16_MAX) {
			return 0;
		}
	}
	if (entry[0] & 64) {
		if (index >= 255)
			return 0;
		dir->long_name[index] = 0;
	}
	return 1;
}

#ifdef OPENQ5_FILE_PANEL
// The independent panel has only printable ASCII. Check the original
// directory data before a conversion can substitute a short alias.
static int panel_name(const Q5FatDirectory *dir) {
	if (dir->long_index != UINT16_MAX) {
		for (const uint16_t *p = dir->long_name; *p; ++p)
			if (*p < 32 || *p > 126)
				return 0;
	}
	for (unsigned i = 0; i < 11; ++i)
		if (dir->entry[i] < 32 || dir->entry[i] > 126)
			return 0;
	return 1;
}
#endif

static unsigned scan_entry(Q5FatDirectory *dir) {
	uint8_t ordinal = 255, check = 255;
	unsigned status = 4;
	while (dir->sector) {
		if (q5_fat_load(dir->volume, dir->sector))
			return 1;
		const uint8_t *entry = dir->entry;
		uint8_t first = entry[0], attr = entry[11] & 63;
		if (!first)
			return 4;
		if (first == 0xe5 || first == '.' || attr == 8) {
			ordinal = 255;
		} else if (attr == 15) {
			if (first & 64) {
				check = entry[13];
				dir->long_index = dir->index;
				ordinal = first &= ~64;
			}
			if (first == ordinal && check == entry[13] && copy_part(dir))
				--ordinal;
			else
				ordinal = 255;
		} else {
			if (ordinal || check != q5_fat_name_sum(entry))
				dir->long_index = UINT16_MAX;
#if defined(OPENQ5_NATIVE) && OPENQ5_REVISION >= 14
			openq5_check_update_name(dir);
#endif
#ifdef OPENQ5_FILE_PANEL
			if (panel_name(dir))
				return 0;
			ordinal = 255;
#else
			return 0;
#endif
		}
		status = q5_fat_dir_next(dir);
		if (status)
			break;
	}
	return status;
}

unsigned q5_directory_read(Q5FatDirectory *dir, Q5FileInfo *info) {
	if (!dir || !dir->volume || !dir->volume->type || dir->id != dir->volume->id)
		return 9;
	if (q5_disk_status(dir->volume->drive) & 1)
		return 3;
	if (!info)
		return q5_fat_dir_seek(dir, 0);

	// This call also replaces the unused alias address, with a larger frame.
	dir->short_name = (uint8_t *)(INCOMING_SP - 56);
	dir->long_name = Q5_FAT_LONG_NAME;
	unsigned status = scan_entry(dir);
	if (status) {
		dir->sector = 0;
		if (status != 4)
			return status;
	}
	q5_fat_file_info(dir, info);
	status = q5_fat_dir_next(dir);
	if (status == 4) {
		dir->sector = 0;
		return 0;
	}
	return status;
}

#ifdef OPENQ5_NATIVE
// Caller owns the long-name buffer on the physical board. Capture the
// cluster while this entry is still in the sector window.
unsigned openq5_next_entry(Q5FatDirectory *dir, Q5FileInfo *info, uint32_t *cluster) {
	if (!dir->sector)
		return 4;
	unsigned status = scan_entry(dir);
	if (status)
		return status;
	q5_fat_file_info(dir, info);
	*cluster = q5_fat_entry_cluster(dir->volume, dir->entry);
	status = q5_fat_dir_next(dir);
	if (status == 4) {
		dir->sector = 0;
		return 0;
	}
	return status;
}
#endif
