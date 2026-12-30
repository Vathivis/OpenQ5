#ifndef OPENQ5_NATIVE_PROFILE_NUMBER_H
#define OPENQ5_NATIVE_PROFILE_NUMBER_H

#include <stdint.h>

static unsigned word(const uint8_t *p) {
	return p[0] | p[1] << 8 | p[2] << 16 | (unsigned)p[3] << 24;
}

// Decode a stored little-endian binary32 into thousandths. Round ties
// away from zero. Reject non-finite and unreasonably large values.
static int milli(const uint8_t *p, int32_t *target) {
	unsigned raw = word(p);
	unsigned exponent = (raw >> 23) & 255;
	if (exponent > 141)
		return 0;
	if (exponent < 116) {
		*target = 0;
		return 1;
	}
	// 1000 = 125 * 2^3. Folding the factor of eight into the shift
	// keeps the 24-bit significand and the rounding term within 32 bits.
	unsigned shift = 147-exponent;
	unsigned mantissa = (raw & 0x7fffff) | 0x800000;
	int32_t value = (mantissa*125 + (1u << (shift-1))) >> shift;
	*target = raw >> 31 ? -value : value;
	return 1;
}

#endif
