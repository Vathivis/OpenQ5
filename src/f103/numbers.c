/* Recover the input and saturation rules before using C conversions. */
#include "numbers.h"

static uint32_t bits_of(float value) {
	uint32_t bits;
	__builtin_memcpy(&bits, &value, sizeof(bits));
	return bits;
}

int q5_float_class(float value) {
	uint32_t bits = bits_of(value);
	uint32_t exponent = (bits >> 23) & 255;
	int fraction = (bits & 0x7fffff) != 0;
	if (exponent == 255)
		return fraction ? Q5_NAN : Q5_INFINITY;
	if (exponent == 0)
		return fraction ? Q5_SUBNORMAL : Q5_ZERO;
	return Q5_NORMAL;
}

// 0x1aaf0. The sign of an invalid product depends on the operand signs.
float q5_float_multiply(float a, float b) {
	uint32_t x = bits_of(a) & 0x7fffffffu;
	uint32_t y = bits_of(b) & 0x7fffffffu;
	if (x > 0x7f800000u || y > 0x7f800000u ||
			(x == 0x7f800000u && !y) || (y == 0x7f800000u && !x)) {
		uint32_t word = UINT32_MAX ^ ((bits_of(a) ^ bits_of(b)) & 0x80000000u);
		float result;
		__builtin_memcpy(&result, &word, sizeof(result));
		return result;
	}
	return a*b;
}

double q5_float_to_double(float value) {
	if (q5_float_class(value) != Q5_NAN)
		return (double)value;
	uint64_t word = UINT64_C(0xffffffff00000000);
	double result;
	__builtin_memcpy(&result, &word, sizeof(result));
	return result;
}

float q5_double_to_float(double value) {
	uint64_t bits;
	__builtin_memcpy(&bits, &value, sizeof(bits));
	uint32_t high = (bits >> 32) & 0x7fffffff;
	if (high < 0x7ff00000u)
		return (float)value;
	// Only the high 20 fraction bits distinguish NaN from infinity here.
	uint32_t word = high > 0x7ff00000u ? UINT32_MAX : 0x7f800000u | ((bits >> 32) & 0x80000000u);
	float result;
	__builtin_memcpy(&result, &word, sizeof(result));
	return result;
}

float q5_int_to_float(int32_t value) {
	return (float)value;
}

float q5_uint_to_float(uint32_t value) {
	return (float)value;
}

double q5_int_to_double(int32_t value) {
	return (double)value;
}

double q5_uint_to_double(uint32_t value) {
	return (double)value;
}

uint32_t q5_float_to_uint(float value) {
	uint32_t bits = bits_of(value);
	if (bits >> 31)
		return 0;
	if (bits >= 0x4f800000u)
		return UINT32_MAX;
	return (uint32_t)value;
}

int32_t q5_float_to_int(float value) {
	uint32_t bits = bits_of(value);
	if ((bits & 0x7fffffff) >= 0x4f000000u)
		return (bits >> 31) ? INT32_MIN : INT32_MAX;
	return (int32_t)value;
}

float q5_floor_float(float value) {
	uint32_t bits = bits_of(value);
	unsigned exponent = (bits >> 23) & 255;
	if (exponent >= 150 || (bits << 1) == 0)
		return value;
	if (exponent < 127)
		return bits >> 31 ? -1.0f : 0.0f;
	int32_t truncated = (int32_t)value;
	return (float)truncated > value ? (float)(truncated - 1) : (float)truncated;
}

double q5_floor_double(double value) {
	uint64_t bits;
	__builtin_memcpy(&bits, &value, sizeof(bits));
	unsigned exponent = (unsigned)(bits >> 52) & 2047;
	if (exponent >= 1075 || (bits << 1) == 0)
		return value;
	if (exponent < 1023)
		return bits >> 63 ? -1.0 : 0.0;
	uint64_t fraction = (UINT64_C(1) << (1075 - exponent)) - 1;
	if (bits >> 63)
		bits += fraction;
	bits &= ~fraction;
	__builtin_memcpy(&value, &bits, sizeof(bits));
	return value;
}

int32_t q5_double_to_int(double value) {
	uint64_t bits;
	__builtin_memcpy(&bits, &value, sizeof(bits));
	if ((bits & INT64_MAX) >= UINT64_C(0x41e0000000000000))
		return bits >> 63 ? INT32_MIN : INT32_MAX;
	return (int32_t)value;
}

volatile int32_t *q5_error_location(void) {
	return (volatile int32_t *)0x200028b0;
}

void q5_math_domain_error(void) {
	*q5_error_location() = 33;
}

// For negative inputs stock sets the math error and constructs a NaN
// with bits from the original exponent. Preserve both observable effects.
float q5_sqrt_single(float value) {
	uint32_t bits = bits_of(value);
	if (!(bits << 1))
		return 0;
	if ((bits >> 31) && bits <= 0xff800000u) {
		q5_math_domain_error();
		bits = ~(bits >> 23);
		__builtin_memcpy(&value, &bits, sizeof(bits));
		return value;
	}
	if ((bits & 0x7f800000u) == 0x7f800000u)
		return value;
	return __builtin_sqrtf(value);
}

double q5_sqrt_double(double value) {
	uint32_t words[2];
	__builtin_memcpy(words, &value, sizeof(words));
	if (!(words[1] << 1) && !words[0])
		return 0;
	if ((words[1] >> 31) && words[1] <= 0xfff00000u) {
		q5_math_domain_error();
		words[1] = ~(words[1] >> 20);
		__builtin_memcpy(&value, words, sizeof(words));
		return value;
	}
	if ((words[1] & 0x7ff00000u) == 0x7ff00000u)
		return value;
	return __builtin_sqrt(value);
}
