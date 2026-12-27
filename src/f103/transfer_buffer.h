#ifndef OPENQ5_TRANSFER_BUFFER_H
#define OPENQ5_TRANSFER_BUFFER_H

#include "registers.h"
#include "serial.h"

enum {
	Q5_TRANSFER_BASE = 0x2000855c,
	Q5_TRANSFER_CAPACITY = 256,
	Q5_TRANSFER_PAYLOAD = Q5_TRANSFER_CAPACITY - 5
};

#define Q5_TRANSFER_PORT ((Q5Serial *)0x2000ba2c)
#define Q5_TRANSFER_FRAME ((uint8_t *)(Q5_TRANSFER_BASE + 0x60c))
#define Q5_TRANSFER_USED Q5_U32(Q5_TRANSFER_BASE + 0xb1c)

void q5_buffer_write(unsigned channel, const void *data, unsigned count);

#endif
