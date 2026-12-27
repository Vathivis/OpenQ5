#include "sd_stream.h"
#include "sd_allocate.h"

unsigned q5_file_write(Q5File *file, const void *source, uint32_t count, uint32_t *done) {
	*done = 0;
	unsigned status = q5_file_validate(file);
	if (status)
		return status;
	if (file->flags & Q5_FILE_ERROR)
		return 2;
	if (!(file->flags & Q5_FILE_WRITE))
		return 7;

	Q5FatVolume *volume = file->volume;
	const uint8_t *in = source;
	// Stock checks the sum with the current size even for an overwrite.
	if (count > UINT32_MAX - file->size)
		count = 0;
	while (count) {
		unsigned offset = file->position & 511;
		unsigned bytes = 512 - offset;
		if (bytes > count)
			bytes = count;
		if (!offset) {
			uint8_t index = (file->position >> 9) & (volume->cluster_size - 1);
			if (!index) {
				uint32_t cluster;
				if (file->position) {
					cluster = q5_fat_allocate(volume, file->cluster);
				} else {
					if (!file->start)
						file->start = q5_fat_allocate(volume, 0);
					cluster = file->start;
				}
				if (!cluster)
					break;
				if (cluster == 1)
					return q5_file_fail(file, 2);
				if (cluster == UINT32_MAX)
					return q5_file_fail(file, 1);
				file->cluster = cluster;
			}
			if (q5_file_flush(file))
				return q5_file_fail(file, 1);
			uint32_t sector = q5_fat_sector(volume, file->cluster);
			if (!sector)
				return q5_file_fail(file, 2);
			sector += index;
			unsigned blocks = count >> 9;
			if (blocks) {
				if (blocks + index > volume->cluster_size)
					blocks = volume->cluster_size - index;
				if (q5_disk_write(volume->drive, in, sector, (uint8_t)blocks))
					return q5_file_fail(file, 1);
				uint32_t cached = file->sector - sector;
				if (cached < blocks) {
					for (unsigned i = 0; i < 512; ++i)
						file->buffer[i] = in[cached * 512 + i];
					file->flags &= ~Q5_FILE_DIRTY;
				}
				bytes = blocks * 512;
			} else {
				if (file->sector != sector && file->position < file->size &&
						q5_disk_read(volume->drive, file->buffer, sector, 1))
					return q5_file_fail(file, 1);
				file->sector = sector;
			}
		}
		if (offset || count < 512) {
			for (unsigned i = 0; i < bytes; ++i)
				file->buffer[offset + i] = in[i];
			file->flags |= Q5_FILE_DIRTY;
		}
		in += bytes;
		count -= bytes;
		file->position += bytes;
		*done += bytes;
	}
	if (file->position > file->size)
		file->size = file->position;
	file->flags |= Q5_FILE_CHANGED;
	return 0;
}

unsigned q5_file_seek(Q5File *file, uint32_t target) {
	unsigned status = q5_file_validate(file);
	if (status)
		return status;
	if (file->flags & Q5_FILE_ERROR)
		return 2;
	int writable = file->flags & Q5_FILE_WRITE;
	if (!writable && target > file->size)
		target = file->size;
	uint32_t old = file->position;
	file->position = 0;
	if (!target)
		return 0;

	Q5FatVolume *volume = file->volume;
	unsigned stride = volume->cluster_size * 512;
	// At an exact boundary the cursor still refers to the previous cluster.
	if (old && (target - 1) / stride >= (old - 1) / stride) {
		file->position = (old - 1) & ~(stride - 1);
		target -= file->position;
	} else {
		if (!file->start) {
			uint32_t first = q5_fat_allocate(volume, 0);
			if (first == 1)
				return q5_file_fail(file, 2);
			if (first == UINT32_MAX)
				return q5_file_fail(file, 1);
			file->start = first;
		}
		file->cluster = file->start;
	}
	if (!file->cluster)
		return 0;
	while (target > stride) {
		uint32_t next = writable ? q5_fat_allocate(volume, file->cluster) : q5_fat_get(volume, file->cluster);
		if (writable && !next) {
			target = stride;
			break;
		}
		if (next == UINT32_MAX)
			return q5_file_fail(file, 1);
		if (next < 2 || next >= volume->entries)
			return q5_file_fail(file, 2);
		file->cluster = next;
		file->position += stride;
		target -= stride;
	}
	file->position += target;
	if (target & 511) {
		uint32_t sector = q5_fat_sector(volume, file->cluster);
		if (!sector)
			return q5_file_fail(file, 2);
		sector += target >> 9;
		if (file->sector != sector) {
			if (q5_file_flush(file) || q5_disk_read(volume->drive, file->buffer, sector, 1))
				return q5_file_fail(file, 1);
			file->sector = sector;
		}
	}
	if (file->position > file->size) {
		file->size = file->position;
		file->flags |= Q5_FILE_CHANGED;
	}
	return 0;
}
