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
	union {
		uint32_t other[8];
		float argument;
	};
	const char *text;
	uint8_t tool, from_script;
	uint8_t tail[2];
} Q5Command;

_Static_assert(offsetof(Q5Command, text) == 0x54, "command text offset");
_Static_assert(offsetof(Q5Command, argument) == 0x34, "extended parameter offset");
_Static_assert(offsetof(Q5Command, from_script) == 0x59, "script flag offset");
_Static_assert(sizeof(Q5Command) == 0x5c, "command slot size");

Q5Command *q5_peek_command(void);
void q5_m112_notify(void);
void q5_m112_callback(void);
void q5_ascii_command(const char *text);
void q5_dispatch_command(Q5Command *command);
void q5_print_command(const Q5Command *command);
void q5_echo_command(const Q5Command *command);
void q5_finish_command(const void *command);

#endif
