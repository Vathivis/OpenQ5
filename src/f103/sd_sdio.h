#ifndef OPENQ5_SD_SDIO_H
#define OPENQ5_SD_SDIO_H

#include "sd_card.h"

typedef struct {
	uint32_t power, clock, argument, command, response_command, response[4];
	uint32_t data_timer, data_length, data_control, data_count;
	uint32_t status, clear, mask, reserved[2], fifo_count, reserved2[13], fifo;
} Q5Sdio;

_Static_assert(offsetof(Q5Sdio, status) == 0x34, "F103 SDIO status");
_Static_assert(offsetof(Q5Sdio, fifo) == 0x80, "F103 SDIO FIFO");

#define Q5_SDIO ((volatile Q5Sdio *)0x40018000)

enum {
	Q5_SD_CMD_CRC = 1, Q5_SD_DATA_CRC = 2, Q5_SD_CMD_TIMEOUT = 4,
	Q5_SD_DATA_TIMEOUT = 8, Q5_SD_TX_UNDERRUN = 16, Q5_SD_RX_OVERRUN = 32,
	Q5_SD_RESPONSE = 64, Q5_SD_SENT = 128, Q5_SD_DATA_END = 256,
	Q5_SD_START_ERROR = 512, Q5_SD_BLOCK_END = 1024,
	Q5_SD_STATIC = 0x5ff, Q5_SD_TRANSFER_MASK = 0xc33a
};

// Each step is a separate peripheral read and write, including the wait field.
static inline void q5_sd_command(uint32_t arg, unsigned index, unsigned response) {
	Q5_SDIO->argument = arg;
	Q5_SDIO->command &= ~0x7ffu;
	Q5_SDIO->command |= index;
	Q5_SDIO->command |= response;
	Q5_SDIO->command |= 0;
	Q5_SDIO->command |= 0x400;
}

static inline uint32_t q5_sd_wait_command(void) {
	uint32_t status;
	do {
		status = Q5_SDIO->status;
	} while (!(status & (Q5_SD_CMD_CRC | Q5_SD_CMD_TIMEOUT | Q5_SD_RESPONSE)));
	return status;
}

#endif
