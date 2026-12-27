#ifndef OPENQ5_FORMAT_OUTPUT_H
#define OPENQ5_FORMAT_OUTPUT_H

#include <stdint.h>

enum {
	Q5_FMT_SPACE = 1, Q5_FMT_PLUS = 2, Q5_FMT_LEFT = 4,
	Q5_FMT_ALT = 8, Q5_FMT_ZERO = 16, Q5_FMT_SIZE = 60
};

typedef void *(*Q5FormatWriter)(void *context, unsigned byte);

typedef struct {
	uint64_t value;
	void *context;
	uint8_t *body;
	uint8_t *buffer;
	int prefix_size;
	int body_size;
	int suffix_size;
	int leading_zeros;
	int middle_zeros;
	int trailing_zeros;
	unsigned written;
	int precision;
	int width;
	uint16_t flags;
	uint8_t length;
} Q5Format;

uint8_t *q5_string_first(const uint8_t *text, int ch);
void *q5_format_put(void *context, unsigned byte);
int q5_format_send(Q5FormatWriter writer, Q5Format *field, const uint8_t *text, unsigned count);
void q5_format_integer(Q5Format *field, int conversion);

#endif
