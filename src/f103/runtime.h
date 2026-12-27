#ifndef OPENQ5_RUNTIME_H
#define OPENQ5_RUNTIME_H

#include <stdint.h>

void q5_fill_pattern(void *dest, unsigned count, uint32_t pattern);
void q5_fill_bytes(void *dest, unsigned count, unsigned byte);
void q5_clear_bytes(void *dest, unsigned count);
void q5_fill_backward(void *dest, unsigned count, unsigned byte);
void q5_pattern_backward(void *dest, unsigned count, uint32_t pattern);
void q5_clear_backward(void *dest, unsigned count);
void q5_copy_bytes(void *dest, const void *src, unsigned count);
void q5_copy_aligned(void *dest, const void *src, unsigned count);

#endif
