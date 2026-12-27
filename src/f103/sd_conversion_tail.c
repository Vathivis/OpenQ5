#include "sd_conversion_tail.h"
#include "numbers.h"
#include "numeric_arithmetic.h"

// 0x24edc and 0x381a8 are shared by the signed and unsigned conversions.
// Their callers set Z with the move, compare or negation before branching.
// A set Z leaves the result registers untouched. With a clear Z and a
// zero magnitude, CLZ returns 32 and the exponent calculation gives 1/4.
float q5_uint_float_tail(uint32_t value, unsigned zero) {
	if (zero) {
		float original;
		__builtin_memcpy(&original, &value, sizeof(original));
		return original;
	}
	return value ? q5_uint_to_float(value) : 0.25f;
}

double q5_uint_double_tail(uint32_t value, uint32_t high, unsigned zero) {
	if (zero)
		return bits_double(((uint64_t)high << 32) | value);
	return value ? q5_uint_to_double(value) : 0.25;
}
