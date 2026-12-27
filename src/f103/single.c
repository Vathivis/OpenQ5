/* Single-precision arithmetic from the F103 software runtime. */
#include <stdint.h>
#include "single.h"

#define SIGN 0x80000000u
#define INFINITY_BITS 0x7f800000u
#define UNIT 0x00800000u
#define FRACTION (UNIT - 1)

static float value(uint32_t bits) {
	float x;
	__builtin_memcpy(&x, &bits, sizeof(x));
	return x;
}

// The runtime retains the low bits from the alignment shift for rounding.
static uint32_t round_up(uint32_t retained, uint32_t discarded) {
	return discarded > SIGN || (discarded == SIGN && (retained & 1));
}

// 0x1abd8. Inputs have the same sign and x has the larger magnitude.
static uint32_t add_magnitudes(uint32_t x, uint32_t y) {
	unsigned high = (x & ~SIGN) >> 23, low = (y & ~SIGN) >> 23;
	unsigned gap = high - low;
	uint32_t small, tail;
	if (!low) {
		if (!high || !(y & FRACTION))
			return x + (y & FRACTION);
		if (gap > 23)
			return x;
		// Stock keeps two more low bits in the subnormal alignment mask.
		small = y << 9;
		tail = small & ((1u << (gap + 8)) - 1);
	} else {
		if (gap >= 25)
			return x;
		small = SIGN | (y << 8);
		tail = small & ((1u << (gap + 6)) - 1);
	}
	uint32_t large = SIGN | (x << 8);
	uint32_t sum = large + (small >> gap);
	sum = sum < large ? SIGN | (sum >> 1) : sum & ~SIGN;
	uint32_t word = (x & ~FRACTION) + (sum >> 8);
	word += round_up(word, tail | (sum << 24));
	return (word & ~SIGN) >= INFINITY_BITS ? word & ~FRACTION : word;
}

// Cancellation of two close values can expose any bit of the fraction.
static uint32_t normalize(uint32_t x, uint32_t fraction) {
	if (!fraction)
		return 0;
	unsigned exponent = (x & ~SIGN) >> 23;
	unsigned shift = __builtin_clz(fraction) + 1;
	uint32_t scaled = (fraction << shift) >> 9;
	// At 0x22f62 the sign is still in the low bit of the exponent
	// comparison. A negative result at exponent zero takes this branch.
	if (exponent > shift || (exponent == shift && (x & SIGN)))
		return (x & SIGN) | ((exponent - shift) << 23) | scaled;
	return (x & SIGN) | ((UNIT | scaled) >> (1 + shift - exponent));
}

// 0x22f0c. Subtract the smaller magnitude. Keep the larger operand's sign.
static uint32_t subtract_magnitudes(uint32_t x, uint32_t y) {
	uint32_t smaller = y & ~SIGN;
	unsigned exp = (x & ~SIGN) >> 23;
	unsigned gap = exp - (smaller >> 23);
	uint32_t small;
	if (smaller <= UNIT) {
		// The smallest normal value also follows the subnormal path.
		if (!smaller || gap < 2)
			return (x & ~SIGN) == smaller ? 0 : x - smaller;
		if (gap > 23)
			return x;
		small = smaller << 9;
	} else {
		if (!gap)
			return normalize(x, (x - smaller) << 9);
		small = SIGN | (smaller << 8);
		--gap;
		if (!gap) {
			uint32_t difference = (x << 9) - small;
			if ((x << 9) < small)
				return normalize(x, difference);
			uint32_t word = (x & ~FRACTION) + (difference >> 9);
			return word + round_up(word, difference << 23);
		}
		if (gap > 24)
			return x;
	}
	uint32_t aligned = small >> gap;
	if ((aligned << gap) != small)
		aligned |= 1;
	uint32_t difference = (x << 9) - aligned;
	if ((x << 9) < aligned) {
		--exp;
		difference <<= 1;
	}
	uint32_t word = (x & SIGN) | (exp << 23) | (difference >> 9);
	return word + round_up(word, difference << 23);
}

// 0x1abc8 and 0x22f0c share the subtraction path for unequal signs.
float q5_float_add(float a, float b) {
	uint32_t x, y;
	__builtin_memcpy(&x, &a, sizeof(x));
	__builtin_memcpy(&y, &b, sizeof(y));
	if ((x & ~SIGN) < (y & ~SIGN)) {
		uint32_t swap = x;
		x = y;
		y = swap;
	}
	// The larger payload survives. Opposite infinities or NaNs return
	// all ones. The sign matters when a controller converts to int.
	if ((x & ~SIGN) >= INFINITY_BITS) {
		if (((x ^ y) & SIGN) && (y & ~SIGN) >= INFINITY_BITS)
			return value(UINT32_MAX);
		return value(x);
	}
	return value(((x ^ y) & SIGN) ? subtract_magnitudes(x, y) : add_magnitudes(x, y));
}

// 0x22efc. The stock add and subtract entries share both magnitude paths.
float q5_float_subtract(float a, float b) {
	return q5_float_add(a, -b);
}
