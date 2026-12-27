#include "sd_power.h"

enum { COMMAND_POLLS = 10000, POWER_TRIALS = 65535 };

static void settle(void) {
	volatile int delay = 5000;
	while (delay > 0)
		--delay;
}

// Stock retries only when SENT first appears on the final poll.
// A full set of empty polls falls through to the next command.
static unsigned reset_card(uint32_t argument) {
	q5_sd_command(argument, 0, 0);
	for (unsigned i = 0; i < COMMAND_POLLS; ++i) {
		if (Q5_SDIO->status & Q5_SD_SENT) {
			if (i + 1 == COMMAND_POLLS)
				return 3;
			break;
		}
	}
	Q5_SDIO->clear = Q5_SD_STATIC;
	return 0;
}

static int interface_condition(void) {
	q5_sd_command(0x1aa, 8, 0x40);
	uint32_t status = 0;
	for (unsigned i = 0; i < COMMAND_POLLS; ++i) {
		status = Q5_SDIO->status;
		if (status & (Q5_SD_RESPONSE | Q5_SD_CMD_CRC | Q5_SD_CMD_TIMEOUT)) {
			if (i + 1 == COMMAND_POLLS)
				return 0;
			break;
		}
	}
	if (status & Q5_SD_CMD_TIMEOUT)
		return 0;
	if (status & Q5_SD_RESPONSE)
		Q5_SDIO->clear |= Q5_SD_RESPONSE;
	return 1;
}

static unsigned read_ocr(unsigned command, uint32_t request, uint32_t *reply) {
	q5_sd_command(request, command, 0x40);
	if (q5_sd_wait_command() & Q5_SD_CMD_TIMEOUT) {
		Q5_SDIO->clear |= Q5_SD_CMD_TIMEOUT;
		return 3;
	}
	Q5_SDIO->clear = Q5_SD_STATIC;
	*reply = Q5_SDIO->response[0];
	return 0;
}

static unsigned sd_ready(uint32_t capacity_bit) {
	for (unsigned attempt = 1; attempt <= POWER_TRIALS; ++attempt) {
		unsigned status = q5_sd_short_command(55, 0);
		if (status)
			return status;
		uint32_t ocr;
		if (read_ocr(41, 0x91100000 | capacity_bit, &ocr))
			return 3;
		if (ocr & 0x80000000u) {
			if (attempt == POWER_TRIALS)
				break;
			if (ocr & 0x40000000)
				Q5_SD_STATE->type = Q5_SD_HC;
			else if (!capacity_bit)
				Q5_SD_STATE->type = Q5_SD_V1;
			return 0;
		}
	}
	return 27;
}

static unsigned mmc_ready(void) {
	if (reset_card(0xf0f0f0f0) || reset_card(0))
		return 3;
	for (unsigned pass = 0; pass < 2; ++pass) {
		uint32_t request = pass ? 0x80ff8000 : 0xc0ff8000;
		for (unsigned attempt = 1; attempt <= POWER_TRIALS; ++attempt) {
			uint32_t ocr;
			if (read_ocr(1, request, &ocr))
				return 3;
			settle();
			if (ocr & 0x80000000u) {
				if (attempt == POWER_TRIALS)
					break;
				Q5_SD_STATE->type = (ocr & 0x60000000) == 0x40000000 ? Q5_SD_MMC_HC : Q5_SD_MMC;
				return 0;
			}
		}
	}
	return 27;
}

unsigned q5_sd_power_on(void) {
	Q5_SDIO->clock = 0;
	for (unsigned i = 0; i < 5; ++i)
		Q5_SDIO->clock |= 0;
	Q5_SDIO->clock &= ~255u;
	Q5_SDIO->clock |= 0x66;
	Q5_SDIO->power = 3;
	Q5_SDIO->clock |= 0x100;
	settle();

	unsigned resets = 0;
	while (reset_card(0))
		if (++resets == 74)
			return 3;

	uint32_t capacity_bit = 0;
	if (interface_condition()) {
		Q5_SD_STATE->type = Q5_SD_V2;
		capacity_bit = 0x40000000;
	} else {
		Q5_SDIO->clear |= Q5_SD_CMD_TIMEOUT;
		if (reset_card(0))
			return 3;
	}
	if (q5_sd_short_command(55, 0))
		return mmc_ready();
	return sd_ready(capacity_bit);
}
