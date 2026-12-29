#ifndef OPENQ5_PANEL_IDENTIFIER_DRAW_H
#define OPENQ5_PANEL_IDENTIFIER_DRAW_H

#include "panel_identifier.h"

// Reserve this space after the page 23 window. Pass opening = 1 for
// every new window. A refresh can then skip an unchanged identifier.
typedef struct {
	uint8_t field[OPENQ5_IDENTIFIER_LENGTH];
} OpenQ5IdentifierCache;

int openq5_identifier_draw(OpenQ5IdentifierCache *cache,
	const uint8_t field[OPENQ5_IDENTIFIER_LENGTH], int opening);

#endif
