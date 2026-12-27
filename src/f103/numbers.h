#ifndef OPENQ5_NUMBERS_H
#define OPENQ5_NUMBERS_H

#include <stdint.h>

enum { Q5_SUBNORMAL = -2, Q5_NORMAL, Q5_ZERO, Q5_INFINITY, Q5_NAN };

int q5_float_class(float value);
uint32_t q5_float_to_uint(float value);
int32_t q5_float_to_int(float value);
float q5_floor_float(float value);
double q5_floor_double(double value);
int32_t q5_double_to_int(double value);
volatile int32_t *q5_error_location(void);
void q5_math_domain_error(void);
float q5_sqrt_single(float value);
double q5_sqrt_double(double value);

#endif
