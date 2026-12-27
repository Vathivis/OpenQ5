#ifndef OPENQ5_NUMBERS_H
#define OPENQ5_NUMBERS_H

#include <stdint.h>

enum { Q5_SUBNORMAL = -2, Q5_NORMAL, Q5_ZERO, Q5_INFINITY, Q5_NAN };

int q5_float_class(float value);
float q5_float_multiply(float a, float b);
double q5_float_to_double(float value);
float q5_double_to_float(double value);
float q5_int_to_float(int32_t value);
float q5_uint_to_float(uint32_t value);
double q5_int_to_double(int32_t value);
double q5_uint_to_double(uint32_t value);
double q5_double_add(double a, double b);
double q5_double_subtract(double a, double b);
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
