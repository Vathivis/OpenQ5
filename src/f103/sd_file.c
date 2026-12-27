#include "sd_file.h"

uint32_t q5_fat_timestamp(void) {
	return 0;
}

static void copy_bytes(uint8_t *out, const uint8_t *in, unsigned count) {
	while (count--)
		*out++ = *in++;
}

unsigned q5_file_read(Q5File *file, void *target, uint32_t count, uint32_t *done) {
	*done = 0;
	unsigned status = q5_file_validate(file);
	if (status)
		return status;
	if (file->flags & Q5_FILE_ERROR)
		return 2;
	if (!(file->flags & Q5_FILE_READ))
		return 7;

	Q5FatVolume *volume = file->volume;
	uint8_t *out = target;
	uint32_t remaining = file->size - file->position;
	if (count > remaining)
		count = remaining;
	while (count) {
		unsigned offset = file->position & 511;
		unsigned bytes = 512 - offset;
		if (bytes > count)
			bytes = count;
		if (!offset) {
			uint8_t index = (file->position >> 9) & (volume->cluster_size - 1);
			if (!index) {
				uint32_t cluster = file->position ? q5_fat_get(volume, file->cluster) : file->start;
				if (cluster < 2)
					return q5_file_fail(file, 2);
				if (cluster == UINT32_MAX)
					return q5_file_fail(file, 1);
				file->cluster = cluster;
			}
			uint32_t sector = q5_fat_sector(volume, file->cluster);
			if (!sector)
				return q5_file_fail(file, 2);
			sector += index;
			unsigned blocks = count >> 9;
			if (blocks) {
				// Stop at the cluster boundary even when the next cluster is contiguous.
				if (index + blocks > volume->cluster_size)
					blocks = volume->cluster_size - index;
				if (q5_disk_read(volume->drive, out, sector, (uint8_t)blocks))
					return q5_file_fail(file, 1);
				uint32_t pending = file->sector - sector;
				if ((file->flags & Q5_FILE_DIRTY) && pending < blocks)
					copy_bytes(out + pending * 512, file->buffer, 512);
				bytes = blocks * 512;
			} else if (file->sector != sector) {
				if (q5_file_flush(file) || q5_disk_read(volume->drive, file->buffer, sector, 1))
					return q5_file_fail(file, 1);
				file->sector = sector;
			}
		}
		if (offset || count < 512)
			copy_bytes(out, file->buffer + offset, bytes);
		file->position += bytes;
		out += bytes;
		*done += bytes;
		count -= bytes;
	}
	return 0;
}

unsigned q5_file_sync(Q5File *file) {
	unsigned status = q5_file_validate(file);
	if (status || !(file->flags & Q5_FILE_CHANGED))
		return status;
	if (q5_file_flush(file) || q5_fat_load(file->volume, file->dir_sector))
		return 1;
	uint8_t *entry = file->entry;
	entry[11] |= 0x20;
	q5_fat_put32(entry + 28, file->size);
	q5_fat_put16(entry + 26, file->start);
	q5_fat_put16(entry + 20, file->start >> 16);
	q5_fat_put32(entry + 22, q5_fat_timestamp());
	q5_fat_put16(entry + 18, 0);
	file->flags &= ~Q5_FILE_CHANGED;
	file->volume->dirty = 1;
	return q5_fat_sync(file->volume);
}

unsigned q5_file_close(Q5File *file) {
	unsigned status = q5_file_sync(file);
	if (status)
		return status;
	unsigned index = file->lock - 1;
	if (index >= 2)
		return 2;
	Q5FatLock *slot = &Q5_FAT_LOCKS[index];
	if (slot->holders == 0x100)
		slot->holders = 0;
	else if (slot->holders)
		--slot->holders;
	if (!slot->holders)
		slot->volume = NULL;
	file->volume = NULL;
	return 0;
}
