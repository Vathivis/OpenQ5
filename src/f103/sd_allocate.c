#include "sd_allocate.h"

uint32_t q5_fat_allocate(Q5FatVolume *volume, uint32_t previous) {
	uint32_t start = previous;
	if (previous) {
		uint32_t next = q5_fat_get(volume, previous);
		if (next < 2)
			return 1;
		if (next < volume->entries)
			return next;
	} else {
		start = volume->last_cluster;
		if (!start || start >= volume->entries)
			start = 1;
	}

	uint32_t cluster = start;
	for (;;) {
		if (++cluster >= volume->entries) {
			cluster = 2;
			if (start < 2)
				return 0;
		}
		uint32_t link = q5_fat_get(volume, cluster);
		if (!link)
			break;
		if (link == 1 || link == UINT32_MAX)
			return link;
		if (cluster == start)
			return 0;
	}

	unsigned status = q5_fat_put(volume, cluster, 0x0fffffff);
	if (!status && previous)
		status = q5_fat_put(volume, previous, cluster);
	if (status)
		return status == 1 ? UINT32_MAX : 1;
	volume->last_cluster = cluster;
	if (volume->free_clusters != UINT32_MAX) {
		--volume->free_clusters;
		volume->info_dirty = 1;
	}
	return cluster;
}

static void numbered_alias(uint8_t *alias, const uint16_t *name, uint16_t attempt) {
	uint16_t value = attempt;
	if (attempt >= 6) {
		while (*name) {
			value = (value >> 1) + (value << 15) + *name;
			++name;
		}
	}
	uint8_t suffix[8];
	unsigned start = 8;
	do {
		unsigned digit = value & 15;
		suffix[--start] = digit < 10 ? '0' + digit : 'A' + digit - 10;
		value >>= 4;
	} while (value);
	suffix[--start] = '~';

	unsigned i = 0;
	while (i < start && alias[i] != ' ') {
		if (alias[i] >= 0x81 && alias[i] <= 0xfe) {
			if (i + 1 == start)
				break;
			++i;
		}
		++i;
	}
	while (i < 8)
		alias[i++] = start < 8 ? suffix[start++] : ' ';
}

static unsigned unique_alias(Q5FatDirectory *dir) {
	uint8_t *alias = dir->short_name;
	uint16_t *name = dir->long_name;
	uint8_t saved[12];
	for (unsigned i = 0; i < 12; ++i)
		saved[i] = alias[i];
	alias[11] = 0;
	dir->long_name = NULL;
	for (unsigned attempt = 1; attempt < 100; ++attempt) {
		for (unsigned i = 0; i < 11; ++i)
			alias[i] = saved[i];
		numbered_alias(alias, name, attempt);
		unsigned status = q5_fat_find(dir);
		if (status == 4) {
			alias[11] = saved[11];
			dir->long_name = name;
			return 0;
		}
		if (status)
			return status;
	}
	return 7;
}

static unsigned grow_directory(Q5FatDirectory *dir) {
	uint16_t next = dir->index + 1;
	int can_grow = next && dir->sector && dir->cluster;
	unsigned status = q5_fat_dir_next(dir);
	if (status != 4 || !can_grow)
		return status;

	Q5FatVolume *volume = dir->volume;
	uint32_t cluster = q5_fat_allocate(volume, dir->cluster);
	if (!cluster)
		return 7;
	if (cluster == 1)
		return 2;
	if (cluster == UINT32_MAX || q5_fat_flush(volume))
		return 1;
	for (unsigned i = 0; i < Q5_SECTOR_SIZE; ++i)
		volume->window[i] = 0;
	volume->sector = q5_fat_sector(volume, cluster);
	for (unsigned i = 0; i < volume->cluster_size; ++i) {
		volume->dirty = 1;
		if (q5_fat_flush(volume))
			return 1;
		++volume->sector;
	}
	volume->sector -= volume->cluster_size;
	dir->cluster = cluster;
	dir->sector = volume->sector;
	dir->index = next;
	dir->entry = volume->window;
	return 0;
}

static void store_long(Q5FatDirectory *dir, unsigned ordinal, uint8_t sum) {
	const uint16_t *name = dir->long_name + 13 * (ordinal - 1);
	uint8_t *entry = dir->entry;
	entry[11] = 15;
	entry[12] = 0;
	entry[13] = sum;
	q5_fat_put16(entry + 26, 0);
	uint16_t c = 0;
	for (unsigned i = 0; i < 13; ++i) {
		if (c != 0xffff)
			c = *name++;
		q5_fat_put16(entry + q5_fat_char_offset(i), c);
		if (!c)
			c = 0xffff;
	}
	if (c == 0xffff || !*name)
		ordinal |= 0x40;
	entry[0] = ordinal;
	dir->volume->dirty = 1;
}

unsigned q5_fat_create_entry(Q5FatDirectory *dir) {
	uint8_t *alias = dir->short_name;
	unsigned flags = alias[11];
	if (flags & Q5_NAME_LOSS) {
		unsigned status = unique_alias(dir);
		if (status)
			return status;
	}
	unsigned needed = 1;
	if (flags & Q5_NAME_LONG) {
		unsigned length = 0;
		while (dir->long_name[length])
			++length;
		needed += (length + 12) / 13;
	}

	unsigned status = q5_fat_dir_seek(dir, 0);
	unsigned free_entries = 0;
	while (!status) {
		if (q5_fat_load(dir->volume, dir->sector))
			return 1;
		uint8_t first = dir->entry[0];
		free_entries = first == 0 || first == 0xe5 ? free_entries + 1 : 0;
		if (free_entries == needed)
			break;
		status = grow_directory(dir);
	}
	if (status)
		return status;
	if (needed > 1) {
		status = q5_fat_dir_seek(dir, dir->index - (needed - 1));
		uint8_t sum = q5_fat_name_sum(alias);
		while (!status && --needed) {
			if (q5_fat_load(dir->volume, dir->sector))
				return 1;
			store_long(dir, needed, sum);
			status = q5_fat_dir_next(dir);
		}
		if (status)
			return status;
	}
	if (q5_fat_load(dir->volume, dir->sector))
		return 1;
	for (unsigned i = 0; i < 32; ++i)
		dir->entry[i] = i < 11 ? alias[i] : 0;
	dir->entry[12] = flags & (Q5_NAME_LOWER_BASE | Q5_NAME_LOWER_EXT);
	dir->volume->dirty = 1;
	return 0;
}
