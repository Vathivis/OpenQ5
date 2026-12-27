#ifndef OPENQ5_SINGLE_RUNTIME_H
#define OPENQ5_SINGLE_RUNTIME_H

#include <stdint.h>

float q5_float_divide(float a, float b);
int q5_float_equal(float a, float b);
uint32_t q5_float_compare_flags(float a, float b);
uint32_t q5_float_reverse_flags(float a, float b);

#endif
