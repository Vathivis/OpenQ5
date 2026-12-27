#include "float_remainder.h"
#include "float_scale.h"
#include "numbers.h"

// Express a finite nonzero magnitude with an explicit 24-bit significand.
static uint32_t significand(uint32_t word, int *exponent) {
	*exponent = word >> 23;
	if (*exponent)
		return Q5_F_UNIT | (word & Q5_F_FRACTION);
	int shift = __builtin_clz(word) - 8;
	*exponent = 1 - shift;
	return word << shift;
}

// 0x5f828. Divide significands in groups of eight bits. Preserve the
// dividend sign on exact multiples and when the result is subnormal.
float q5_float_remainder(float dividend, float divisor) {
	uint32_t sign = float_bits(dividend) & Q5_F_SIGN;
	uint32_t x = float_bits(dividend) & ~Q5_F_SIGN;
	uint32_t y = float_bits(divisor) & ~Q5_F_SIGN;
	if (x >= Q5_F_INFINITY || y > Q5_F_INFINITY)
		return bits_float(0x7fffffff);
	if (!y) {
		q5_math_domain_error();
		return bits_float(0x7fffffff);
	}
	if (x < y)
		return dividend;
	if (x == y)
		return bits_float(sign);

	int ex, ey;
	uint32_t rem = significand(x, &ex);
	uint32_t den = significand(y, &ey);
	int shift = ex - ey;
	while (shift > 8) {
		rem = (rem % den) << 8;
		if (!rem)
			return bits_float(sign);
		shift -= 8;
	}
	rem = ((rem % den) << shift) % den;
	if (!rem)
		return bits_float(sign);

	int normalize = __builtin_clz(rem) - 8;
	rem <<= normalize;
	int result = ey - normalize;
	if (result > 0)
		return bits_float(sign | ((uint32_t)result << 23) | (rem & Q5_F_FRACTION));
	// Binary32 inputs make the finite remainder an exact multiple of 2^-149.
	return bits_float(sign | (rem >> (1 - result)));
}
