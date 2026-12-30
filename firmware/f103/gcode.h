#ifndef OPENQ5_NATIVE_GCODE_H
#define OPENQ5_NATIVE_GCODE_H

#include <stdint.h>

// Portable, bounded input for the native application. The original slot
// layout is preserved separately in src/f103/command.h.
enum { Q5_LINE_BYTES = 160, Q5_SCALE = 10000 };
#define Q5_ARG(letter) (1u << ((letter)-'A'))

typedef struct {
	uint32_t number, code, present;
	int32_t argument[26];
	char group;
	char text[Q5_LINE_BYTES];
} Q5GCode;

typedef struct {
	Q5GCode command;
	uint32_t last, used;
	uint8_t overflow, comment;
	char buffer[Q5_LINE_BYTES];
} Q5Reader;

enum Q5Input {
	Q5_PENDING, Q5_COMMAND, Q5_COMMENT, Q5_DUPLICATE, Q5_RESEND, Q5_INVALID, Q5_HALT
};

// Pass one byte at a time, or -1 to finish an unterminated final line.
// Consume the result before the next line. Only COMMAND or HALT publishes
// a command. No action, motor or heater is connected to this parser.
enum Q5Input q5_read_code(Q5Reader *reader, int byte);

#endif
