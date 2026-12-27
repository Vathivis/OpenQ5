/* F103 single-precision division and condition flags. */
#include "single_runtime.h"

#define SIGN 0x80000000u
#define EXPONENT 0x7f800000u
#define UNIT 0x00800000u
#define FRACTION (UNIT - 1)
#define CARRY 0x20000000u
#define ZERO 0x40000000u

static uint32_t bits(float number) {
	uint32_t word;
	__builtin_memcpy(&word, &number, sizeof(word));
	return word;
}

static float value(uint32_t word) {
	float x;
	__builtin_memcpy(&x, &word, sizeof(x));
	return x;
}

// Return a 24-bit significand and the adjusted biased exponent.
static uint32_t normalize(uint32_t magnitude, int *exponent) {
	if (*exponent)
		return UNIT | (magnitude & FRACTION);
	unsigned shift = __builtin_clz(magnitude) - 8;
	*exponent = 1 - (int)shift;
	return magnitude << shift;
}

// 0x31440. Retain the early overflow at biased exponent 254.
float q5_float_divide(float a, float b) {
	uint32_t x = bits(a), y = bits(b), sign = (x ^ y) & SIGN;
	uint32_t left = x & ~SIGN, right = y & ~SIGN;
	int ea = left >> 23, eb = right >> 23;
	if (ea == 255)
		return value(eb == 255 ? UINT32_MAX : x ^ (y & SIGN));
	if (eb == 255)
		return value(right > EXPONENT ? y : sign);
	if (!left)
		return value(right ? sign : UINT32_MAX);
	if (!right)
		return value(sign | EXPONENT);

	uint32_t numerator = normalize(left, &ea);
	uint32_t denominator = normalize(right, &eb);
	int exponent = ea - eb + 127;
	if (numerator < denominator) {
		numerator <<= 1;
		--exponent;
	}
	if (exponent >= 254)
		return value(sign | EXPONENT);
	if (exponent < -23)
		return value(sign);

	// Generate three bytes of fractional bits with 32-bit division.
	uint32_t quotient = 0, remainder = numerator - denominator;
	for (int i = 0; i < 3; ++i) {
		remainder <<= 8;
		quotient = (quotient << 8) | (remainder / denominator);
		remainder %= denominator;
	}
	if (exponent > 0) {
		uint32_t result = sign | ((uint32_t)exponent << 23) | (quotient >> 1);
		return value(result + (quotient & 1));
	}
	unsigned shift = 2 - exponent;
	quotient |= 1u << 24;
	uint32_t kept = quotient >> shift;
	uint32_t tail = (quotient << (32 - shift)) | remainder;
	if (tail > SIGN || (tail == SIGN && (kept & 1)))
		++kept;
	return value(sign | kept);
}

// 0x2eadc. Callers test Z. The two signed zeros compare equal.
int q5_float_equal(float a, float b) {
	uint32_t x = bits(a), y = bits(b);
	if (!((x | y) & ~SIGN))
		return 1;
	return x == y && (x & ~SIGN) <= EXPONENT;
}

// Stock leaves its two arguments in R0 and R1. The C interface returns
// the four ARM flags as a word. Keep the integer CMP overflow flag too.
static uint32_t compare(uint32_t a, uint32_t b, int reverse) {
	if ((a & ~SIGN) > EXPONENT || (b & ~SIGN) > EXPONENT)
		return CARRY;
	if (!((a | b) & ~SIGN))
		return ZERO | CARRY;
	if ((int)((a | b) >> 31) != reverse) {
		uint32_t t = a;
		a = b;
		b = t;
	}
	uint32_t difference = a - b;
	uint32_t flags = difference & SIGN;
	if (a == b)
		flags |= ZERO;
	if (a >= b)
		flags |= CARRY;
	flags |= ((a ^ b) & (a ^ difference) & SIGN) >> 3;
	return flags;
}

// 0x3153c
uint32_t q5_float_compare_flags(float a, float b) {
	return compare(bits(a), bits(b), 0);
}

// 0x29d04
uint32_t q5_float_reverse_flags(float a, float b) {
	return compare(bits(a), bits(b), 1);
}
