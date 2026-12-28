#include "display_compare.h"
#include <stdint.h>

int q5_abs_int(int value) {
	return value < 0 ? (int)(0u - (unsigned)value) : value;
}

// A four-byte mismatch returns only the sign. Prefix and tail bytes
// return their actual difference. Only the left pointer sets the alignment.
static uint32_t key(const uint8_t *p) {
	return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (unsigned)p[2] << 8 | p[3];
}

int q5_compare_bytes(const void *left, const void *right, unsigned length) {
	const uint8_t *a = left, *b = right;
	while (length && ((uintptr_t)a & 3)) {
		int diff = *a++ - *b++;
		if (diff)
			return diff;
		--length;
	}
	while (length >= 4) {
		uint32_t x = key(a), y = key(b);
		if (x != y)
			return x < y ? -1 : 1;
		a += 4;
		b += 4;
		length -= 4;
	}
	while (length--) {
		int diff = *a++ - *b++;
		if (diff)
			return diff;
	}
	return 0;
}
