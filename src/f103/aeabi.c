/* ARM runtime support for the soft-float build. This is a compiler helper,
 * separate from the functions recovered from the Q5 application. */
#include <stdint.h>

int __aeabi_fcmpgt(float left, float right);

static uint32_t bits(float value) {
	uint32_t word;
	__builtin_memcpy(&word, &value, sizeof(word));
	return word;
}

int __aeabi_fcmpgt(float left, float right) {
	// Test the bit patterns directly so the compiler cannot call this helper
	// recursively. Comparisons with NaN are unordered. Both zeros are equal.
	uint32_t a = bits(left), b = bits(right);
	uint32_t x = a & 0x7fffffffu, y = b & 0x7fffffffu;
	if (x > 0x7f800000u || y > 0x7f800000u || !(x | y))
		return 0;
	if ((a ^ b) >> 31)
		return !(a >> 31);
	return a >> 31 ? x < y : x > y;
}
