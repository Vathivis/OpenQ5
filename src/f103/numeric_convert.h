#ifndef OPENQ5_NUMERIC_CONVERT_H
#define OPENQ5_NUMERIC_CONVERT_H

#include <stdint.h>

enum { Q5_FLAG_V = 1, Q5_FLAG_C = 2, Q5_FLAG_Z = 4, Q5_FLAG_N = 8 };

uint32_t q5_double_to_uint(double value);
uint32_t q5_scaled_to_uint(uint32_t top, uint32_t shifted_high);
unsigned q5_double_compare(double a, double b);
unsigned q5_double_reverse_compare(double a, double b);
uint64_t q5_uint64_divmod(uint64_t a, uint64_t b, uint64_t *remainder);
void q5_int_divmod(int32_t out[2], int32_t value, int32_t divisor);

#endif
