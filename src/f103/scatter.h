#ifndef OPENQ5_SCATTER_H
#define OPENQ5_SCATTER_H

#include <stdint.h>

// The compiler describes each range with a start and a byte count.
// Input starts are relative to the pair itself. Output starts can use R9.
typedef struct {
	const uint32_t *next;
	const uint32_t *end;
	uintptr_t cursor;
	uintptr_t limit;
	uint8_t relative;
} Q5Scatter;

const uint32_t *q5_clear_regions(const uint32_t *record, uintptr_t base);
unsigned q5_initial_byte(Q5Scatter *input);
void q5_initial_store(Q5Scatter *output, unsigned value, uintptr_t base);
const uint32_t *q5_expand_regions(const uint32_t *record, uintptr_t base);
void q5_load_runtime(const uint8_t *initial_data);

#endif
