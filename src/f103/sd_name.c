#include "sd_directory.h"
#include "sd_name_io.h"

uint16_t q5_fat_convert(uint16_t code, unsigned to_unicode) {
	if (code < 128)
		return code;
#ifdef OPENQ5_INSPECTION_PANEL
	// No character conversion table is provided by the independent
	// test chip. Reject unsupported path input before computing an index.
	return 0;
#endif
	uint32_t size = *(volatile uint32_t *)0x2000a640;
	uint32_t base = 0x601000 + (to_unicode ? size / 2 : 0);
	uint32_t low = 0, high = (size >> 3) - 1;
	// Stock keeps the midpoint as a bound and stops after 16 probes.
	for (unsigned attempt = 0; attempt < 16; ++attempt) {
		uint32_t mid = low + ((high - low) >> 1);
		uint16_t record[2];
		q5_spi_read(record, base + 4 * mid, 4);
		if (record[0] == code)
			return record[1];
		if (record[0] < code)
			low = mid;
		else
			high = mid;
	}
	return 0;
}

// These are the observed character ranges, including the stock punctuation
// and currency conversions. Other UTF-16 code units pass through unchanged.
uint16_t q5_fat_upper(uint16_t code) {
	if ((code >= 'a' && code <= 'z') || (code >= 0xe0 && code <= 0xfe && code != 0xf7) ||
			(code >= 0x3b1 && code <= 0x3ca && code != 0x3c2) ||
			(code >= 0x430 && code <= 0x44f) || (code >= 0xff41 && code <= 0xff5a))
		return code - 32;
	if (code >= 0x451 && code <= 0x45f && code != 0x45d)
		return code - 80;
	if (code >= 0x2170 && code <= 0x217f)
		return code - 16;
	if (code & 1) {
		if ((code >= 0x101 && code <= 0x137) || (code >= 0x14b && code <= 0x177))
			return code - 1;
	} else if ((code >= 0x13a && code <= 0x148) || (code >= 0x17a && code <= 0x17e) || code == 0x192)
		return code - 1;
	switch (code) {
	case 0xa1: return '!';
	case 0xa2: return 0xffe0;
	case 0xa3: return 0xffe1;
	case 0xa5: return 0xffe5;
	case 0xac: return 0xffe2;
	case 0xaf: return 0xffe3;
	case 0xff: return 0x178;
	default: return code;
	}
}

static int separator(uint8_t c) {
	return c == '/' || c == '\\';
}

static int contains(const char *text, uint16_t c) {
	while (*text)
		if ((uint8_t)*text++ == c)
			return 1;
	return 0;
}

static void short_alias(uint8_t *alias, const uint16_t *name, unsigned end, unsigned flags) {
	for (unsigned j = 0; j < 11; ++j)
		alias[j] = ' ';
	unsigned i = 0;
	while (name[i] == ' ' || name[i] == '.')
		++i;
	if (i)
		flags |= Q5_NAME_LOSS | Q5_NAME_LONG;
	while (end && name[end-1] != '.')
		--end;
	unsigned used = 0, limit = 8, casing = 0;
	while (name[i]) {
		uint16_t c = name[i++];
		if (c == ' ' || (c == '.' && i != end)) {
			flags |= Q5_NAME_LOSS | Q5_NAME_LONG;
			continue;
		}
		if (used >= limit || i == end) {
			if (limit == 11 || i != end)
				flags |= Q5_NAME_LOSS | Q5_NAME_LONG;
			if (limit == 11 || i > end)
				break;
			i = end;
			used = 8;
			limit = 11;
			casing <<= 2;
			continue;
		}
		if (c >= 128) {
			c = q5_fat_convert(q5_fat_upper(c), 0);
			flags |= Q5_NAME_LONG;
		}
		if (c > 255) {
			if (used + 1 >= limit) {
				flags |= Q5_NAME_LOSS | Q5_NAME_LONG;
				used = limit;
				continue;
			}
			alias[used++] = c >> 8;
		} else if (!c || contains("+,;=[]", c)) {
			flags |= Q5_NAME_LOSS | Q5_NAME_LONG;
			c = '_';
		} else if (c >= 'A' && c <= 'Z') {
			casing |= 2;
		} else if (c >= 'a' && c <= 'z') {
			casing |= 1;
			c -= 32;
		}
		alias[used++] = c;
	}
	if (alias[0] == 0xe5)
		alias[0] = 5;
	if (limit == 8)
		casing <<= 2;
	if ((casing & 12) == 12 || (casing & 3) == 3)
		flags |= Q5_NAME_LONG;
	if (!(flags & Q5_NAME_LONG)) {
		if ((casing & 3) == 1)
			flags |= Q5_NAME_LOWER_EXT;
		if ((casing & 12) == 4)
			flags |= Q5_NAME_LOWER_BASE;
	}
	alias[11] = flags;
}

unsigned q5_fat_component(Q5FatDirectory *dir, const uint8_t **path) {
	const uint8_t *p = *path;
	while (separator(*p))
		++p;
	unsigned length = 0;
	uint16_t *name = dir->long_name;
	while (*p >= 32 && !separator(*p)) {
		if (length >= 255)
			return 6;
		uint16_t c = *p++;
		if (c >= 0x81 && c <= 0xfe) {
			uint8_t trail = *p++;
			if (trail < 0x40 || trail == 0x7f || trail == 0xff)
				return 6;
			c = (c << 8) | trail;
		}
		c = q5_fat_convert(c, 1);
		if (!c || (c < 128 && contains("\"*:<>?|\x7f", c)))
			return 6;
		name[length++] = c;
	}
	*path = p + 1;
	while (length && (name[length-1] == '.' || name[length-1] == ' '))
		--length;
	if (!length)
		return 6;
	name[length] = 0;
	short_alias(dir->short_name, name, length, *p < 32 ? Q5_NAME_LAST : 0);
	return 0;
}
