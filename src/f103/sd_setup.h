#ifndef OPENQ5_SD_SETUP_H
#define OPENQ5_SD_SETUP_H

#include "sd_power.h"

static inline void q5_sd_data_setup(unsigned length, unsigned block, unsigned read) {
	Q5_SDIO->data_timer = 0xfffff;
	Q5_SDIO->data_length = length;
	Q5_SDIO->data_control &= ~0xf7u;
	Q5_SDIO->data_control |= block << 4;
	Q5_SDIO->data_control |= 0;
	Q5_SDIO->data_control |= read ? 2 : 0;
	Q5_SDIO->data_control |= 1;
}

// The status register is read again for each error class.
static inline unsigned q5_sd_receive_error(void) {
	if (Q5_SDIO->status & Q5_SD_DATA_TIMEOUT) {
		Q5_SDIO->clear |= Q5_SD_DATA_TIMEOUT;
		return 4;
	}
	if (Q5_SDIO->status & Q5_SD_DATA_CRC) {
		Q5_SDIO->clear |= Q5_SD_DATA_CRC;
		return 2;
	}
	if (Q5_SDIO->status & Q5_SD_RX_OVERRUN) {
		Q5_SDIO->clear |= Q5_SD_RX_OVERRUN;
		return 6;
	}
	if (Q5_SDIO->status & Q5_SD_START_ERROR) {
		Q5_SDIO->clear |= Q5_SD_START_ERROR;
		return 7;
	}
	return 0;
}

#endif
