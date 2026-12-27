#include "numeric_arithmetic.h"

// 0x223cc. The special branch examines only the high word for NaN and
// retains the low word of the first input if it propagates a payload.
double q5_double_multiply(double a, double b) {
	uint64_t x = double_bits(a), y = double_bits(b);
	uint64_t ax = x & ~Q5_D_SIGN, ay = y & ~Q5_D_SIGN;
	if (ax >= Q5_D_INFINITY || ay >= Q5_D_INFINITY) {
		uint32_t high = !ax || !ay ? UINT32_MAX : (uint32_t)(x >> 32);
		if ((ay >> 32) > 0x7ff00000u)
			high = (uint32_t)(y >> 32);
		if ((high & 0x7fffffffu) > 0x7ff00000u)
			return bits_double(((uint64_t)high << 32) | (uint32_t)x);
		return bits_double(((x ^ y) & Q5_D_SIGN) | Q5_D_INFINITY);
	}
	return a * b;
}

// Return the biased exponent while moving the leading bit to bit 52.
static int normalize(uint64_t *word) {
	int exponent = *word >> 52;
	if (exponent) {
		*word = (*word & Q5_D_FRACTION) | Q5_D_UNIT;
		return exponent;
	}
	int shift = __builtin_clzll(*word) - 11;
	*word <<= shift;
	return 1 - shift;
}

// 0x318ec. Division returns a fixed invalid result for both indeterminate
// quotients and for a NaN visible in the high word.
double q5_double_divide(double a, double b) {
	uint64_t x = double_bits(a), y = double_bits(b);
	uint64_t ax = x & ~Q5_D_SIGN, ay = y & ~Q5_D_SIGN;
	uint64_t sign = (x ^ y) & Q5_D_SIGN;
	if (ax >= Q5_D_INFINITY || ay >= Q5_D_INFINITY) {
		if ((ax >> 32) > 0x7ff00000u || (ay >> 32) > 0x7ff00000u ||
				(ax >= Q5_D_INFINITY && ay >= Q5_D_INFINITY))
			return bits_double(UINT64_C(0xffffffff00000000));
		return bits_double(ay >= Q5_D_INFINITY ? sign : sign | Q5_D_INFINITY);
	}
	if (!ay)
		return bits_double(ax ? sign | Q5_D_INFINITY : UINT64_C(0xffffffff00000000));
	if (!ax)
		return bits_double(sign);

	int exponent = normalize(&ax) - normalize(&ay) + 1023;
	if (ax < ay) {
		ax <<= 1;
		--exponent;
	}
	if (exponent >= 2047)
		return bits_double(sign | Q5_D_INFINITY);
	// The stock quotient drops all 53 bits once the shift exceeds 52.
	if (exponent < -51)
		return bits_double(sign);
	int bits = exponent > 0 ? 52 : 51 + exponent;
	uint64_t quotient = 1;
	uint64_t remainder = ax - ay;
	for (int i = 0; i < bits; ++i) {
		remainder <<= 1;
		quotient <<= 1;
		if (remainder >= ay) {
			remainder -= ay;
			++quotient;
		}
	}
	if (2 * remainder > ay || (2 * remainder == ay && (quotient & 1)))
		++quotient;
	if (exponent > 0)
		quotient += (uint64_t)(exponent - 1) << 52;
	return bits_double(sign | quotient);
}
