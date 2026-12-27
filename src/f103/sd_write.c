#include "runtime.h"
#include "sd_block_io.h"
#include "sd_dma.h"
#include "sd_setup.h"

// Single-block writes poll READY_FOR_DATA before sending CMD24.
static unsigned wait_ready(uint32_t address) {
	unsigned left = 0xfffff;
	for (;;) {
		unsigned error = q5_sd_short_command(13, address);
		if (error)
			return error;
		if (Q5_SDIO->response[0] & 0x100)
			return left ? 0 : 41;
		if (!left)
			return 41;
		--left;
	}
}

// After a write, CMD13 tests the card state. Here CRC takes priority over
// timeout and each error is cleared with a read followed by a write.
static unsigned wait_programmed(uint32_t address) {
	for (;;) {
		q5_sd_command(address, 13, 0x40);
		uint32_t flags = q5_sd_wait_command();
		if (flags & Q5_SD_CMD_CRC) {
			Q5_SDIO->clear |= Q5_SD_CMD_CRC;
			return 1;
		}
		if (flags & Q5_SD_CMD_TIMEOUT) {
			Q5_SDIO->clear |= Q5_SD_CMD_TIMEOUT;
			return 3;
		}
		if (Q5_SDIO->response_command != 13)
			return 16;
		Q5_SDIO->clear = Q5_SD_STATIC;
		unsigned state = (Q5_SDIO->response[0] >> 9) & 15;
		if (state != 6 && state != 7)
			return 0;
	}
}

static unsigned send_fifo(const uint32_t *buffer, uint32_t length, unsigned multiple, unsigned type) {
	unsigned end = multiple ? 0x31a : 0x61a;
	while (!(Q5_SDIO->status & end)) {
		// All valid lengths are multiples of one eight-word burst.
		if ((Q5_SDIO->status & (1u << 14)) && length) {
			for (unsigned i = 0; i < 8; ++i)
				Q5_SDIO->fifo = *buffer++;
			length -= 32;
		}
	}
	if (Q5_SDIO->status & Q5_SD_DATA_TIMEOUT) {
		Q5_SDIO->clear |= Q5_SD_DATA_TIMEOUT;
		return 4;
	}
	if (Q5_SDIO->status & Q5_SD_DATA_CRC) {
		Q5_SDIO->clear |= Q5_SD_DATA_CRC;
		return 2;
	}
	if (Q5_SDIO->status & Q5_SD_TX_UNDERRUN) {
		Q5_SDIO->clear |= Q5_SD_TX_UNDERRUN;
		return 5;
	}
	if (Q5_SDIO->status & Q5_SD_START_ERROR) {
		Q5_SDIO->clear |= Q5_SD_START_ERROR;
		return 7;
	}
	if (multiple && (Q5_SDIO->status & Q5_SD_DATA_END) && type <= Q5_SD_HC) {
		unsigned error = q5_sd_short_command(12, 0);
		if (error)
			return error;
	}
	Q5_SDIO->clear = Q5_SD_STATIC;
	return 0;
}

static unsigned send_dma(const uint32_t *buffer, uint32_t count) {
	Q5SdState *state = Q5_SD_STATE;
	state->error = 0;
	if (count > 1)
		state->stop = 1;
	state->complete = 0;
	Q5_SDIO->mask |= 0x31a;
	q5_sd_start_dma(buffer, count, 1);
	Q5_SDIO->data_control |= 8;

	unsigned left = Q5_SD_DMA_WAIT;
	while (!(Q5_SD_DMA->status & Q5_SD_DMA_DONE) && left)
		--left;
	if (!left) {
		// The stock routine inlines the card setup, then reports timeout.
		q5_sd_init();
		return 4;
	}
	left = Q5_SD_DMA_WAIT;
	while (!state->complete && !state->error && left)
		--left;
	if (!left)
		return 4;
	return state->error ? state->error : 0;
}

static unsigned write_transfer(const uint32_t *buffer, uint32_t sector, uint32_t count) {
	if (!buffer)
		return 38;
	Q5_SDIO->data_control = 0;
	q5_sd_data_setup(0, 0, 0);
	if (Q5_SDIO->response[0] & (1u << 25))
		return 14;
	unsigned type = Q5_SD_STATE->type;
	uint32_t argument = type == Q5_SD_HC ? sector : sector << 9;
	unsigned error = q5_sd_short_command(16, 512);
	if (error)
		return error;

	uint32_t address = Q5_SD_STATE->rca << 16;
	uint32_t length = count << 9;
	if (count == 1) {
		error = wait_ready(address);
		if (!error)
			error = q5_sd_short_command(24, argument);
		if (error)
			return error;
		Q5_SD_STATE->stop = 0;
	} else if (count) {
		if (length >= 0x2000000)
			return 38;
		if (type <= Q5_SD_HC) {
			error = q5_sd_short_command(55, address);
			if (!error)
				error = q5_sd_short_command(23, count);
			if (error)
				return error;
		}
		error = q5_sd_short_command(25, argument);
		if (error)
			return error;
	}
	if (count) {
		q5_sd_data_setup(length, 9, 0);
		switch (Q5_SD_STATE->mode) {
		case 0:
			error = send_fifo(buffer, length, count > 1, type);
			break;
		case 1:
			error = send_dma(buffer, count);
			break;
		}
		if (error)
			return error;
	}
	Q5_SDIO->clear = Q5_SD_STATIC;
	return wait_programmed(count == 1 ? address : Q5_SD_STATE->rca << 16);
}

uint8_t q5_sd_write_blocks(const void *buffer, uint32_t sector, uint32_t count) {
	if (!((uintptr_t)buffer & 3))
		return write_transfer(buffer, sector, count);

	// Each new source block is sent to the same sector in stock 2.5.
	const uint8_t *source = buffer;
	unsigned error = 0;
	while (count--) {
		q5_copy_bytes(Q5_SD_SCRATCH, source, 512);
		source += 512;
		error = write_transfer(Q5_SD_SCRATCH, sector, 1);
	}
	return error;
}
