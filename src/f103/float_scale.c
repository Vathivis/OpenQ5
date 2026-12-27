#include "float_scale.h"
#include "numbers.h"
#include "numeric_arithmetic.h"

// 0x31b32. This classifier tests both words of a NaN payload.
int q5_double_class(double value) {
	uint64_t word = double_bits(value);
	unsigned exponent = (word >> 52) & 2047;
	if (exponent == 2047)
		return word & Q5_D_FRACTION ? Q5_NAN : Q5_INFINITY;
	if (!exponent)
		return word & Q5_D_FRACTION ? Q5_SUBNORMAL : Q5_ZERO;
	return Q5_NORMAL;
}

// 0x5f540. Remove the exponent and shift until the leading one becomes
// implicit. A fraction of zero returns 1 and leaves only the sign.
int q5_float_normalize(float *value) {
	uint32_t word = float_bits(*value);
	uint32_t fraction = word & Q5_F_FRACTION;
	int shift = fraction ? __builtin_clz(fraction) - 8 : 0;
	*(volatile float *)value = bits_float((word & Q5_F_SIGN) | ((fraction << shift) & Q5_F_FRACTION));
	return 1 - shift;
}

// 0x5f566
int q5_float_unpack(int16_t *power, float *value) {
	volatile int16_t *out = power;
	uint32_t word = float_bits(*value);
	int exponent = (word >> 23) & 255;
	if (exponent == 255) {
		*out = 0;
		return word & Q5_F_FRACTION ? Q5_NAN : Q5_INFINITY;
	}
	if (!exponent) {
		exponent = q5_float_normalize(value);
		if (exponent == 1) {
			*out = 0;
			return Q5_ZERO;
		}
		word = float_bits(*value);
	}
	*(volatile float *)value = bits_float((word & ~Q5_F_INFINITY) | (126u << 23));
	*out = exponent - 126;
	return Q5_NORMAL;
}

// 0x586cc. A nonzero subnormal result also returns -1. Keep the
// intermediate mantissa stores and round a halfway result to even.
int q5_float_scale(float *value, int power) {
	volatile float *out = value;
	uint32_t word = float_bits(*value);
	int exponent = (word >> 23) & 255;
	if (exponent == 255)
		return word & Q5_F_FRACTION ? Q5_NAN : Q5_INFINITY;
	if (!exponent) {
		exponent = q5_float_normalize(value);
		if (exponent == 1)
			return Q5_ZERO;
		word = float_bits(*value);
	}
	uint32_t sign = word & Q5_F_SIGN;
	if (power >= 255 - exponent) {
		*out = bits_float(sign | Q5_F_INFINITY);
		return Q5_INFINITY;
	}
	if (power > -exponent) {
		*out = bits_float((word & ~Q5_F_INFINITY) | ((uint32_t)(exponent + power) << 23));
		return Q5_NORMAL;
	}
	uint32_t full = (word & Q5_F_FRACTION) | Q5_F_UNIT;
	*out = bits_float(full);
	if (power < -exponent - 23) {
		*out = bits_float(sign);
		return Q5_ZERO;
	}
	unsigned shift = 1 - exponent - power;
	uint32_t half = 1u << (shift - 1);
	uint32_t lost = full & (2*half - 1);
	uint32_t result = full >> shift;
	*out = bits_float(result);
	*out = bits_float(sign | result);
	if (lost > half || (lost == half && (result & 1)))
		*out = bits_float(sign | ++result);
	return result ? Q5_NORMAL : Q5_ZERO;
}

// 0x5f7d8. Clear fractional bits at the requested binary position.
// Zero means the finite value was exact. A discarded fraction returns -1.
int q5_float_truncate(float *value, int power) {
	uint32_t word = float_bits(*value);
	unsigned exponent = (word >> 23) & 255;
	if (exponent == 255)
		return word & Q5_F_FRACTION ? Q5_NAN : Q5_INFINITY;
	int drop = (int32_t)(150u - exponent - power);
	if (!(word << 1) || drop < 1)
		return Q5_ZERO;
	if (drop >= 24) {
		*value = bits_float(word & Q5_F_SIGN);
		return Q5_NORMAL;
	}
	uint32_t mask = (1u << drop) - 1;
	*(volatile float *)value = bits_float(word & ~mask);
	return word & mask ? Q5_NORMAL : Q5_ZERO;
}
