#ifndef OPENQ5_TRANSFER_HELPERS_H
#define OPENQ5_TRANSFER_HELPERS_H

#include <stdint.h>

uint8_t *q5_string_find(const uint8_t *text, const uint8_t *needle);
uint8_t *q5_string_copy_padded(uint8_t *dest, const uint8_t *src, unsigned count);
int q5_string_compare_n(const uint8_t *a, const uint8_t *b, unsigned count);
int64_t q5_int64_divmod(int64_t a, int64_t b, int64_t *remainder);

#endif
