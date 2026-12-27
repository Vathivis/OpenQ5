#ifndef OPENQ5_SD_FILE_H
#define OPENQ5_SD_FILE_H

#include "sd_fat.h"

enum {
	Q5_FILE_READ = 1, Q5_FILE_WRITE = 2,
	Q5_FILE_CHANGED = 0x20, Q5_FILE_DIRTY = 0x40, Q5_FILE_ERROR = 0x80
};

typedef struct {
	Q5FatVolume *volume;
	uint16_t id;
	uint8_t flags;
	uint32_t position, size, start, cluster, sector;
	uint32_t dir_sector;
	uint8_t *entry;
	uint32_t lock;
	uint8_t buffer[Q5_SECTOR_SIZE];
} Q5File;

_Static_assert(offsetof(Q5File, buffer) == 0x28, "F103 private sector buffer");
_Static_assert(sizeof(Q5File) == 0x228, "F103 file object");

uint32_t q5_fat_timestamp(void);
unsigned q5_file_read(Q5File *file, void *target, uint32_t count, uint32_t *done);
unsigned q5_file_sync(Q5File *file);
unsigned q5_file_close(Q5File *file);

static inline unsigned q5_file_validate(const Q5File *file) {
	if (!file || !file->volume || !file->volume->type || file->volume->id != file->id)
		return 9;
	return q5_disk_status(file->volume->drive) & 1 ? 3 : 0;
}

static inline unsigned q5_file_fail(Q5File *file, unsigned code) {
	file->flags |= Q5_FILE_ERROR;
	return code;
}

static inline unsigned q5_file_flush(Q5File *file) {
	if (file->flags & Q5_FILE_DIRTY) {
		if (q5_disk_write(file->volume->drive, file->buffer, file->sector, 1))
			return 1;
		file->flags &= ~Q5_FILE_DIRTY;
	}
	return 0;
}

#endif
