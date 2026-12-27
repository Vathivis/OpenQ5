#ifndef OPENQ5_SD_POWER_H
#define OPENQ5_SD_POWER_H

#include "sd_sdio.h"

unsigned q5_sd_power_on(void);

// A short response is only consumed after checking the returned command.
static inline unsigned q5_sd_short_response(unsigned index) {
	uint32_t status = q5_sd_wait_command();
	if (status & Q5_SD_CMD_TIMEOUT) {
		Q5_SDIO->clear = Q5_SD_CMD_TIMEOUT;
		return 3;
	}
	if (status & Q5_SD_CMD_CRC) {
		Q5_SDIO->clear = Q5_SD_CMD_CRC;
		return 1;
	}
	if (Q5_SDIO->response_command != index)
		return 16;
	Q5_SDIO->clear = Q5_SD_STATIC;
	return Q5_SDIO->response[0] & 8;
}

static inline unsigned q5_sd_short_command(unsigned index, uint32_t argument) {
	q5_sd_command(argument, index, 0x40);
	return q5_sd_short_response(index);
}

#endif
