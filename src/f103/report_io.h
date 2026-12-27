#ifndef OPENQ5_REPORT_IO_H
#define OPENQ5_REPORT_IO_H

#include "registers.h"
#include "serial.h"
#include "services.h"

#define BUFFERED Q5_U8(0x2000a22b)

static inline void q5_newline(void) {
	if (BUFFERED) {
		q5_buffer_write(2, "\n", 1);
	} else {
		q5_serial_byte(Q5_CONSOLE, '\r');
		q5_serial_byte(Q5_CONSOLE, '\n');
	}
}

#endif
