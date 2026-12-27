#ifndef OPENQ5_NUMERIC_SCALE_H
#define OPENQ5_NUMERIC_SCALE_H

#include <stdint.h>

int q5_double_normalize(double *value);
int q5_double_unpack(int16_t *power, double *value);
int q5_double_scale(double *value, int power);
int q5_double_equal(double a, double b);

#endif
