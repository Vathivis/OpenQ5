#ifndef OPENQ5_NUMERIC_ARITHMETIC_H
#define OPENQ5_NUMERIC_ARITHMETIC_H

#include <stdint.h>

#define Q5_D_SIGN (UINT64_C(1) << 63)
#define Q5_D_UNIT (UINT64_C(1) << 52)
#define Q5_D_FRACTION (Q5_D_UNIT - 1)
#define Q5_D_INFINITY (UINT64_C(0x7ff) << 52)

static inline uint64_t double_bits(double value) {
	uint64_t word;
	__builtin_memcpy(&word, &value, sizeof(word));
	return word;
}

static inline double bits_double(uint64_t word) {
	double value;
	__builtin_memcpy(&value, &word, sizeof(value));
	return value;
}

double q5_double_multiply(double a, double b);
double q5_double_divide(double a, double b);

#endif
