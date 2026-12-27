#include "numeric_scale.h"
#include "numeric_arithmetic.h"
#include "numbers.h"

// 0x58c4c. Normalize an exponent-zero input. The output contains only
// the sign and fractional bits. A zero fraction returns 1.
int q5_double_normalize(double *value) {
	uint64_t word = double_bits(*value);
	uint64_t fraction = word & Q5_D_FRACTION;
	int shift = fraction ? __builtin_clzll(fraction) - 11 : 0;
	*value = bits_double((word & Q5_D_SIGN) | ((fraction << shift) & Q5_D_FRACTION));
	return 1 - shift;
}

// 0x58cb0. Replace a finite nonzero value by a fraction in [0.5, 1)
// with the original sign, and store the separate power of two.
int q5_double_unpack(int16_t *power, double *value) {
	uint64_t word = double_bits(*value);
	int exponent = (word >> 52) & 2047;
	if (exponent == 2047) {
		*power = 0;
		return word & Q5_D_FRACTION ? Q5_NAN : Q5_INFINITY;
	}
	if (!exponent) {
		exponent = q5_double_normalize(value);
		if (exponent == 1) {
			*power = 0;
			return Q5_ZERO;
		}
		word = double_bits(*value);
	}
	*value = bits_double((word & ~Q5_D_INFINITY) | (1022 * Q5_D_UNIT));
	*power = exponent - 1022;
	return Q5_NORMAL;
}

// 0x43578. Even a nonzero subnormal result has the return code -1.
int q5_double_scale(double *value, int power) {
	uint64_t word = double_bits(*value);
	int exponent = (word >> 52) & 2047;
	if (exponent == 2047)
		return word & Q5_D_FRACTION ? Q5_NAN : Q5_INFINITY;
	if (!exponent) {
		exponent = q5_double_normalize(value);
		if (exponent == 1)
			return Q5_ZERO;
		word = double_bits(*value);
	}
	uint64_t sign = word & Q5_D_SIGN;
	if (power >= 2047 - exponent) {
		*value = bits_double(sign | Q5_D_INFINITY);
		return Q5_INFINITY;
	}
	if (power > -exponent) {
		*value = bits_double((word & ~Q5_D_INFINITY) | ((uint64_t)(exponent + power) << 52));
		return Q5_NORMAL;
	}
	if (power < -exponent - 52) {
		*value = bits_double(sign);
		return Q5_ZERO;
	}
	unsigned shift = 1 - exponent - power;
	uint64_t full = (word & Q5_D_FRACTION) | Q5_D_UNIT;
	uint64_t half = UINT64_C(1) << (shift - 1);
	uint64_t lost = full & (2 * half - 1);
	uint64_t result = full >> shift;
	if (lost > half || (lost == half && (result & 1)))
		++result;
	*value = bits_double(sign | result);
	return result ? Q5_NORMAL : Q5_ZERO;
}

// 0x58c90 returns equality in APSR.Z. The C interface returns that bit.
// Only a NaN payload in the high word suppresses bitwise equality.
int q5_double_equal(double a, double b) {
	uint64_t x = double_bits(a), y = double_bits(b);
	if (!((x | y) & ~Q5_D_SIGN))
		return 1;
	return x == y && ((x & ~Q5_D_SIGN) >> 32) <= 0x7ff00000u;
}
