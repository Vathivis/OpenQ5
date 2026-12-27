#ifndef OPENQ5_COMMAND_QUEUE_H
#define OPENQ5_COMMAND_QUEUE_H

#include "command.h"

// The F103 has space for a single pending command. The reader and the
// consumer keep separate indices, even though each index wraps to zero.
typedef struct {
	volatile uint8_t head, tail, length, comment;
	uint8_t reserved;
	volatile uint8_t text_in_use;
	volatile int8_t resends;
	volatile uint8_t pending, errors, waits;
	uint8_t padding[2];
	char line[96];
	volatile uint32_t last_line, line_number, last_data;
	const char *volatile fatal;
	Q5Command slots[];
} Q5CommandQueue;

_Static_assert(offsetof(Q5CommandQueue, line) == 0x0c, "input text offset");
_Static_assert(offsetof(Q5CommandQueue, last_line) == 0x6c, "last line number");
_Static_assert(offsetof(Q5CommandQueue, slots) == 0x7c, "pending command offset");

#define Q5_COMMAND_QUEUE ((Q5CommandQueue *)0x20002440)

#endif
