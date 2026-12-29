#ifndef OPENQ5_PANEL_IDENTIFIER_H
#define OPENQ5_PANEL_IDENTIFIER_H

#include <stdint.h>

enum { OPENQ5_IDENTIFIER_LENGTH = 20, OPENQ5_IDENTIFIER_SIDE = 25 };

typedef struct {
	uint8_t side;
	uint8_t modules[(OPENQ5_IDENTIFIER_SIDE * OPENQ5_IDENTIFIER_SIDE + 7) / 8];
} OpenQ5Identifier;

// The input is one fixed-width status field. It need not have a terminator.
// The first NUL ends the identifier. Return 0 for blank, 21 or 25 otherwise.
// Input and output must be separate. No startup or display state is needed.
unsigned openq5_identifier_encode(OpenQ5Identifier *out, const uint8_t field[OPENQ5_IDENTIFIER_LENGTH]);

// Both coordinates must be less than side. Bits run left to right, then down.
static inline int openq5_identifier_dark(const OpenQ5Identifier *out, unsigned x, unsigned y) {
	unsigned i = y * out->side + x;
	return (out->modules[i >> 3] >> (i & 7)) & 1;
}

#endif
