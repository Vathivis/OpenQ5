#include "runtime.h"
#include "sd_block_io.h"
#include "sd_dma.h"
#include "sd_setup.h"

static unsigned receive_fifo(uint32_t *buffer, unsigned multiple, unsigned type) {
	unsigned end = multiple ? 0x32a : 0x62a;
	while (!(Q5_SDIO->status & end)) {
		if (Q5_SDIO->status & (1u << 15))
			for (unsigned i = 0; i < 8; ++i)
				*buffer++ = Q5_SDIO->fifo;
	}
	unsigned error = q5_sd_receive_error();
	if (error)
		return error;
	while (Q5_SDIO->status & (1u << 21))
		*buffer++ = Q5_SDIO->fifo;
	if (multiple && (Q5_SDIO->status & Q5_SD_DATA_END) && type <= Q5_SD_HC) {
		error = q5_sd_short_command(12, 0);
		if (error)
			return error;
	}
	Q5_SDIO->clear = Q5_SD_STATIC;
	return 0;
}

static unsigned receive_dma(uint32_t *buffer, uint32_t count) {
	Q5SdState *state = Q5_SD_STATE;
	state->error = 0;
	state->stop = count > 1;
	state->complete = 0;
	Q5_SDIO->mask |= 0x32a;
	Q5_SDIO->data_control |= 8;
	q5_sd_start_dma(buffer, count, 0);

	unsigned left = Q5_SD_DMA_WAIT;
	while (!(Q5_SD_DMA->status & Q5_SD_DMA_DONE)) {
		if (count == 1 && (state->complete || state->error))
			break;
		if (!left)
			return 4;
		--left;
	}
	if (!left)
		return 4;
	// A multiple-block read waits for both DMA and the SDIO interrupt.
	if (count > 1)
		while (!state->complete && !state->error) {}
	return state->error ? state->error : 0;
}

static unsigned read_transfer(uint32_t *buffer, uint32_t sector, uint32_t count) {
	if (count == 1 && !buffer)
		return 38;
	Q5_SDIO->data_control = 0;
	unsigned type = Q5_SD_STATE->type;
	uint32_t argument = type == Q5_SD_HC ? sector : sector << 9;
	q5_sd_data_setup(0, 0, 0);
	if (Q5_SDIO->response[0] & (1u << 25))
		return 14;
	unsigned error = q5_sd_short_command(16, 512);
	if (error || !count)
		return error;

	uint32_t length = count << 9;
	if (length >= 0x2000000)
		return 38;
	q5_sd_data_setup(length, 9, 1);
	error = q5_sd_short_command(count == 1 ? 17 : 18, argument);
	if (error)
		return error;
	switch (Q5_SD_STATE->mode) {
	case 0:
		return receive_fifo(buffer, count > 1, type);
	case 1:
		return receive_dma(buffer, count);
	default:
		return 0;
	}
}

uint8_t q5_sd_read_blocks(void *buffer, uint32_t sector, uint32_t count) {
	if (!((uintptr_t)buffer & 3))
		return read_transfer(buffer, sector, count);

	// Stock repeats the original sector, copies even after an error and
	// returns only the status from the last single-block request.
	uint8_t *dest = buffer;
	const uint8_t *scratch = (const uint8_t *)Q5_SD_SCRATCH;
	unsigned error = 0;
	while (count--) {
		error = read_transfer(Q5_SD_SCRATCH, sector, 1);
		q5_copy_bytes(dest, scratch, 512);
		dest += 512;
	}
	return error;
}
