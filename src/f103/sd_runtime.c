#include "sd_runtime.h"
#include "numeric_arithmetic.h"
#include "numbers.h"

static uint64_t significand(uint64_t magnitude, int *exponent) {
	*exponent = magnitude >> 52;
	if (*exponent)
		return Q5_D_UNIT | (magnitude & Q5_D_FRACTION);
	int shift = __builtin_clzll(magnitude) - 11;
	*exponent = 1 - shift;
	return magnitude << shift;
}

// The normalized divisor has 21 significant bits in the high word.
// For a quotient of at most 12 bits the estimate is at most one too high.
static uint64_t reduce(uint64_t numerator, uint64_t divisor) {
	uint32_t quotient = (uint32_t)(numerator >> 32) / (uint32_t)(divisor >> 32);
	uint64_t difference = numerator - quotient*divisor;
	return difference & Q5_D_SIGN ? difference + divisor : difference;
}

// 0x5f630. Truncate the quotient towards zero. Only the high fraction
// bits distinguish a NaN divisor from infinity on the exceptional path.
double q5_double_remainder(double dividend, double divisor) {
	uint64_t x = double_bits(dividend), y = double_bits(divisor) & ~Q5_D_SIGN;
	uint64_t sign = x & Q5_D_SIGN;
	x &= ~Q5_D_SIGN;
	if (x >= Q5_D_INFINITY || !y || (y >> 32) > (Q5_D_INFINITY >> 32)) {
		if (!y && x < Q5_D_INFINITY)
			q5_math_domain_error();
		return bits_double(UINT64_C(0x7fffffff00000000) | (uint32_t)x);
	}
	if (x < y)
		return dividend;
	if (x == y)
		return bits_double(sign);

	int ex, ey;
	uint64_t rem = significand(x, &ex);
	uint64_t den = significand(y, &ey);
	int shift = ex - ey;
	while (shift > 11) {
		rem = reduce(rem << 11, den);
		if (!rem)
			return bits_double(sign);
		shift -= 11;
	}
	rem = reduce(rem << shift, den);
	if (!rem)
		return bits_double(sign);

	int normalize = __builtin_clzll(rem) - 11;
	rem <<= normalize;
	int power = ey - normalize;
	if (power > 0)
		return bits_double(sign | ((uint64_t)power << 52) | (rem & Q5_D_FRACTION));
	// Finite input values are exact multiples of the smallest subnormal.
	return bits_double(sign | (rem >> (1 - power)));
}

// 0x5f9c0. Only the unaligned ends truncate the argument to a byte.
// Aligned words use the full unsigned product. R0 advances to the end.
void *q5_fill_forward(void *dest, unsigned value, unsigned count) {
	volatile uint8_t *out = dest;
	while (count && ((uintptr_t)out & 3)) {
		*out++ = (uint8_t)value;
		--count;
	}
	uint32_t pattern = value * 0x01010101u;
	while (count >= 4) {
		*(volatile uint32_t *)out = pattern;
		out += 4;
		count -= 4;
	}
	while (count--)
		*out++ = (uint8_t)value;
	return (void *)out;
}
