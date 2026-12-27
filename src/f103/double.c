/* Arithmetic compatibility for the F103 software floating-point library. */
#include "numbers.h"

#define SIGN (UINT64_C(1) << 63)
#define HIDDEN (UINT64_C(1) << 52)
#define FRACTION (HIDDEN - 1)

static double value(uint64_t word) {
	double x;
	__builtin_memcpy(&x, &word, sizeof(x));
	return x;
}

// At 0x3171a, a gap beyond 32 places folds the two halves of the low
// word together. A subtraction across a power of two then has a different
// rounding bit from normal double arithmetic. Retain the original rule.
static double subtract_small(uint64_t large, uint64_t small, unsigned gap) {
	uint32_t hi = (small & FRACTION) >> 32;
	if (small & ~(SIGN | FRACTION))
		hi |= 1u << 20;
	uint32_t lo = small;
	unsigned shift = gap - 32;
	uint32_t tail = (hi << (32 - shift)) | ((lo | (lo << 16)) >> 16);
	uint64_t mantissa = ((large & FRACTION) | HIDDEN) - (hi >> shift) - (tail != 0);
	uint64_t exponent = large & ~FRACTION;
	uint32_t extra = 0u - tail;
	if (mantissa < HIDDEN) {
		exponent -= HIDDEN;
		mantissa = (mantissa << 1) | (extra >> 31);
		extra <<= 1;
	}
	uint64_t result = exponent | (mantissa & FRACTION);
	if (extra > 0x80000000u || (extra == 0x80000000u && (result & 1)))
		++result;
	return value(result);
}

// 0x31560
double q5_double_add(double a, double b) {
	uint64_t x, y;
	__builtin_memcpy(&x, &a, sizeof(x));
	__builtin_memcpy(&y, &b, sizeof(y));
	if ((x & ~SIGN) < (y & ~SIGN)) {
		uint64_t t = x;
		x = y;
		y = t;
	}
	unsigned exp = (x & ~SIGN) >> 52;
	unsigned other = (y & ~SIGN) >> 52;
	int opposite = ((x ^ y) & SIGN) != 0;
	if (exp == 2047) {
		if (opposite && (other == 2047 || (x & FRACTION) >> 32))
			x |= UINT64_C(0xffffffff00000000);
		return value(x);
	}
	if (exp && !other) {
		// In the subnormal path the original exponent comparison includes
		// the sign of the larger input. The first binade subtracts directly.
		if (!(y & FRACTION) || exp > 53 || ((x & SIGN) && !(opposite && exp == 1)))
			return value(x);
		other = 1;
	}
	if (opposite && exp-other > 32 && exp-other <= 54)
		return subtract_small(x, y, exp-other);
	return a+b;
}

// 0x31648
double q5_double_subtract(double a, double b) {
	return q5_double_add(a, -b);
}
