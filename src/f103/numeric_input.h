#ifndef OPENQ5_NUMERIC_INPUT_H
#define OPENQ5_NUMERIC_INPUT_H

#include <stdint.h>

uint32_t q5_parse_uint_checked(const char *text, const char **end, int base, int *error);
uint32_t q5_parse_uint(const char *text, const char **end, int base);
int32_t q5_parse_int(const char *text, const char **end, int base, int *error);
double q5_parse_double_checked(const char *text, const char **end, int exponent, int *error);
double q5_parse_double(const char *text, const char **end, int exponent);

#endif
