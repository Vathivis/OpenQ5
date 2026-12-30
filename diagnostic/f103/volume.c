// Read a FAT32 root and a small sample of a named test file. No G-code,
// long-name decoding, file execution or configuration changes.
#include "diagnostic.h"

static uint32_t le16(const uint8_t *p) {
	return p[0] | ((uint32_t)p[1] << 8);
}

static uint32_t le32(const uint8_t *p) {
	return le16(p) | (le16(p+2) << 16);
}

static int match(const uint8_t *entry, const char *name) {
	for (unsigned i = 0; i < 11; ++i)
		if (entry[i] != (uint8_t)name[i])
			return 0;
	return 1;
}

static int valid_cluster(uint32_t n, uint32_t count) {
	return n >= 2 && n-2 < count;
}

const char *diag_volume(DiagCard *result, uint32_t *buffer) {
	const uint8_t *b = (const uint8_t *)buffer;
	uint32_t start = 0, length = UINT32_MAX;
	if (le16(b+510) != 0xaa55)
		return "SD NO SIGNATURE";
	// Either a volume at LBA 0 or the first FAT32 primary partition.
	if (le16(b+11) != 512 || (b[0] != 0xeb && b[0] != 0xe9)) {
		const uint8_t *part = b+446;
		unsigned i = 0;
		while (i < 4 && part[4] != 0x0b && part[4] != 0x0c) {
			part += 16;
			++i;
		}
		if (i == 4)
			return "SD NEED FAT32";
		start = le32(part+8);
		length = le32(part+12);
		if (!start || !length || length-1 > UINT32_MAX-start)
			return "SD BAD PARTITION";
		const char *error = diag_sector(start, buffer);
		if (error)
			return error;
	}
	unsigned spc = b[13], reserved = le16(b+14), copies = b[16];
	uint32_t total = le32(b+32), size = le32(b+36), root = le32(b+44);
	if (le16(b+510) != 0xaa55 || le16(b+11) != 512 || le16(b+17) ||
			le16(b+19) || le16(b+22) || le16(b+42) || !spc || spc > 128 ||
			(spc & (spc-1)) || !reserved || !copies || copies > 2 || !size ||
			total > length || total <= reserved || size > (total-reserved)/copies)
		return "SD BAD FAT32";
	uint32_t first = reserved+copies*size;
	uint32_t count = (total-first)/spc;
	if (count < 65525 || count > 0x0fffffee || size <= (count+1)/128)
		return "SD BAD CAPACITY";
	unsigned flags = le16(b+40);
	unsigned active = flags & 0x80 ? flags & 15 : 0;
	if (active >= copies)
		return "SD BAD FAT INDEX";
	uint32_t fat = start+reserved+active*size;
	uint32_t file = 0, bytes = 0;
	unsigned files = 0, found = 0, limit = 64;
	const char *error;
	for (;;) {
		if (!valid_cluster(root, count))
			return "SD BAD ROOT CHAIN";
		uint32_t base = start+first+(root-2)*spc;
		for (unsigned i = 0; i < spc; ++i) {
			if (!limit--)
				return "SD ROOT SCAN LIMIT";
			error = diag_sector(base+i, buffer);
			if (error)
				return error;
			for (unsigned offset = 0; offset < 512; offset += 32) {
				const uint8_t *e = b+offset;
				if (!e[0])
					goto done;
				if (e[0] == 0xe5 || (e[11] & 0x18))
					continue;
				++files;
				unsigned kind = match(e, "Q5      CFG") ? 2 : match(e, "Q5TEST  TXT");
				if (kind > found) {
					found = kind;
					file = (le16(e+20) << 16) | le16(e+26);
					bytes = le32(e+28);
				}
			}
		}
		error = diag_sector(fat+root/128, buffer);
		if (error)
			return error;
		root = le32(b+(root%128)*4) & 0x0fffffff;
		if (root >= 0x0ffffff8)
			break;
	}
done:
	number(append(result->root, "FAT32 ROOT FILES "), files);
	if (found != 2)
		append(result->file, "Q5.CFG ABSENT");
	else
		append(number(append(result->file, "Q5.CFG "), bytes), " BYTES");
	if (!found)
		return "SD ROOT OK";
	const char *name = found == 2 ? "Q5.CFG " : "Q5TEST.TXT ";
	if (!bytes) {
		append(append(result->sample, name), "EMPTY");
		return "SD ROOT OK";
	}
	if (!valid_cluster(file, count))
		return "SD BAD FILE CLUSTER";
	error = diag_sector(start+first+(file-2)*spc, buffer);
	if (error)
		return error;
	// Only the first block. Return counts, never echo configuration text.
	unsigned n = bytes < 512 ? bytes : 512, lines = 0;
	for (unsigned i = 0; i < n; ++i)
		lines += b[i] == '\n';
	char *p = number(append(result->sample, name), n);
	number(append(p, " B  LF "), lines);
	return "SD SAMPLE OK";
}
