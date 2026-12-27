#ifndef OPENQ5_NUMERIC_DIGITS_H
#define OPENQ5_NUMERIC_DIGITS_H

#include <stdint.h>

enum { Q5_DECIMAL = 1, Q5_HEX = 2, Q5_INF_TOKEN = 3, Q5_NAN_TOKEN = 4, Q5_NEGATIVE = 8 };

int q5_double_prefix(const char **cursor, const char **end);
int q5_decimal_chunks(const char *text, const char *digits, const char **end, int32_t *parts, int capacity);
int q5_hex_chunks(const char *text, const char *digits, const char **end, int32_t *parts, int capacity);

#endif
