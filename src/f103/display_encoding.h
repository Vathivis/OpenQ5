#ifndef OPENQ5_DISPLAY_ENCODING_H
#define OPENQ5_DISPLAY_ENCODING_H

#include <stdint.h>

unsigned q5_utf8_decode(const uint8_t *text);
unsigned q5_utf8_size(const uint8_t *text);
unsigned q5_utf8_encoded_size(unsigned code);
unsigned q5_utf8_encode(uint8_t *out, unsigned code);
unsigned q5_byte_decode(const uint8_t *text);
unsigned q5_byte_size(const uint8_t *text);
unsigned q5_byte_encoded_size(unsigned code);
unsigned q5_byte_encode(uint8_t *out, unsigned code);
int q5_file_line_width(const uint8_t *text, int limit);
int q5_file_line_length(const uint8_t *text, int limit);
void q5_file_line_draw(const uint8_t *text, int count);

#endif
