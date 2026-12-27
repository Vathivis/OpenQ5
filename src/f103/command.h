#ifndef OPENQ5_COMMAND_H
#define OPENQ5_COMMAND_H

#include <stdint.h>
#include <stddef.h>

typedef struct {
	uint16_t fields, extra;
	uint16_t line, m, g, reserved;
	float x, y, z, e, f;
	int32_t s, p;
	float i, j, r;
	uint32_t other[8];
	const char *text;
	uint8_t tool;
	uint8_t tail[3];
} Q5Command;

_Static_assert(offsetof(Q5Command, text) == 0x54, "command text offset");
_Static_assert(sizeof(Q5Command) == 0x5c, "command slot size");

Q5Command *q5_peek_command(void);
void q5_print_command(const Q5Command *command);
void q5_echo_command(const Q5Command *command);
void q5_finish_command(const void *command);

#endif
