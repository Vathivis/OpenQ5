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
