#include "numeric_convert.h"
#include "numeric_arithmetic.h"

// The common tail at 0x24e70 receives the top 31 fraction bits in R0
// and the high word shifted left one bit in R1.
uint32_t q5_scaled_to_uint(uint32_t top, uint32_t shifted_high) {
	int exponent = (int)(shifted_high >> 21) - 1023;
	if (exponent < 0)
		return 0;
	if (exponent > 31)
		return UINT32_MAX;
	return (top | 0x80000000u) >> (31 - exponent);
}

uint32_t q5_double_to_uint(double value) {
	uint64_t word = double_bits(value);
	if (word & Q5_D_SIGN)
		return 0;
	return q5_scaled_to_uint((uint32_t)(word >> 21), (uint32_t)(word >> 32) << 1);
}

// The two ARM comparison routines return NZCV in the condition register.
// Keep those four bits together so a C caller can use the original predicates.
static unsigned flags(uint32_t a, uint32_t b) {
	uint32_t difference = a - b;
	unsigned result = (difference >> 31) * Q5_FLAG_N;
	if (!difference)
		result |= Q5_FLAG_Z;
	if (a >= b)
		result |= Q5_FLAG_C;
	if (((a ^ b) & (a ^ difference)) >> 31)
		result |= Q5_FLAG_V;
	return result;
}

static unsigned compare(uint64_t a, uint64_t b) {
	if (((a & ~Q5_D_SIGN) >> 32) > 0x7ff00000u || ((b & ~Q5_D_SIGN) >> 32) > 0x7ff00000u)
		return Q5_FLAG_C;
	if (!((a | b) & ~Q5_D_SIGN))
		return Q5_FLAG_Z | Q5_FLAG_C;
	if ((a | b) & Q5_D_SIGN) {
		uint64_t temp = a;
		a = b;
		b = temp;
	}
	if ((a ^ b) >> 32)
		return flags(a >> 32, b >> 32);
	return flags((uint32_t)a, (uint32_t)b);
}

unsigned q5_double_compare(double a, double b) {
	return compare(double_bits(a), double_bits(b));
}

unsigned q5_double_reverse_compare(double a, double b) {
	return compare(double_bits(b), double_bits(a));
}

// ARM returns the remainder in R2:R3. The C interface uses an output
// pointer instead. The zero-divisor tail returns the input and zero.
uint64_t q5_uint64_divmod(uint64_t a, uint64_t b, uint64_t *remainder) {
	uint64_t quotient = b ? a / b : a;
	*remainder = b ? a - quotient * b : 0;
	return quotient;
}

// 0x58d06. Match SDIV with the divide-by-zero trap disabled.
void q5_int_divmod(int32_t out[2], int32_t value, int32_t divisor) {
	int32_t quotient = 0;
	if (divisor)
		quotient = value == INT32_MIN && divisor == -1 ? INT32_MIN : value / divisor;
	out[0] = quotient;
	out[1] = (int32_t)((uint32_t)value - (uint32_t)quotient * (uint32_t)divisor);
}
