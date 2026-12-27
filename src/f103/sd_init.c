#include "sd_block_io.h"
#include "interrupts.h"
#include "sd_setup.h"

#define SD_AHB_CLOCK (*(volatile uint32_t *)0x40021014)
#define SD_APB2_CLOCK (*(volatile uint32_t *)0x40021018)
#define SD_PC_HIGH (*(volatile uint32_t *)0x40011004)
#define SD_PD_LOW (*(volatile uint32_t *)0x40011400)

static void configure_sdio(void) {
	SD_APB2_CLOCK |= 0x10;
	SD_APB2_CLOCK |= 0x20;
	SD_AHB_CLOCK |= 0x400;
	SD_AHB_CLOCK |= 2;
	SD_PC_HIGH &= ~0xfffffu;
	SD_PC_HIGH |= 0xbbbbb;
	SD_PD_LOW &= ~0xf00u;
	SD_PD_LOW |= 0xb00;

	Q5_SDIO->power = 0;
	Q5_SDIO->clock = 0;
	Q5_SDIO->argument = 0;
	Q5_SDIO->command = 0;
	Q5_SDIO->data_timer = 0;
	Q5_SDIO->data_length = 0;
	Q5_SDIO->data_control = 0;
	Q5_SDIO->clear = 0xc007ff;
	Q5_SDIO->mask = 0;
	const uint8_t config[] = {49, 1, 1, 1};
	q5_nvic_init(config);
}

static unsigned long_response(unsigned command, uint32_t argument, uint32_t *words) {
	q5_sd_command(argument, command, 0xc0);
	uint32_t status;
	unsigned left = 10000;
	do {
		status = Q5_SDIO->status;
		--left;
		if (status & (Q5_SD_CMD_TIMEOUT | Q5_SD_CMD_CRC | Q5_SD_RESPONSE)) {
			if (!left || (status & Q5_SD_CMD_TIMEOUT)) {
				Q5_SDIO->clear |= Q5_SD_CMD_TIMEOUT;
				return 3;
			}
			break;
		}
	} while (left);
	if (status & Q5_SD_CMD_CRC)
		Q5_SDIO->clear |= Q5_SD_CMD_CRC;
	Q5_SDIO->clear = Q5_SD_STATIC;
	if (status & Q5_SD_CMD_CRC)
		return 1;
	for (unsigned i = 0; i < 4; ++i)
		words[i] = Q5_SDIO->response[i];
	return 0;
}

static unsigned identify(void) {
	if (!(Q5_SDIO->power & 3))
		return 37;
	Q5SdState *state = Q5_SD_STATE;
	if (state->type == Q5_SD_IO)
		return 0;
	unsigned status = long_response(2, 0, state->cid);
	if (status)
		return status;
	uint32_t rca = 1;
	if (state->type <= Q5_SD_MMC_HC) {
		q5_sd_command(0, 3, 0x40);
		uint32_t flags = q5_sd_wait_command();
		if (flags & Q5_SD_CMD_TIMEOUT) {
			Q5_SDIO->clear |= Q5_SD_CMD_TIMEOUT;
			return 3;
		}
		if (flags & Q5_SD_CMD_CRC) {
			Q5_SDIO->clear |= Q5_SD_CMD_CRC;
			return 1;
		}
		if (Q5_SDIO->response_command != 3)
			return 16;
		Q5_SDIO->clear = Q5_SD_STATIC;
		uint32_t reply = Q5_SDIO->response[0];
		if (reply & 0x2000)
			return 19;
		if (reply & 0x4000)
			return 16;
		if (reply & 0x8000)
			return 15;
		rca = reply >> 16;
	}
	state->rca = rca;
	return long_response(9, rca << 16, state->csd);
}

static unsigned wide_bus(void) {
	if (Q5_SDIO->response[0] & (1u << 25))
		return 14;
	uint32_t address = Q5_SD_STATE->rca << 16;
	unsigned status = q5_sd_short_command(16, 8);
	if (!status)
		status = q5_sd_short_command(55, address);
	if (status)
		return status;
	q5_sd_data_setup(8, 3, 1);
	status = q5_sd_short_command(51, 0);
	if (status)
		return status;

	uint32_t scr[2] = {0, 0};
	unsigned words = 0;
	while (words < 2 && !(Q5_SDIO->status & 0x62a)) {
		if (Q5_SDIO->status & (1u << 21))
			scr[words++] = Q5_SDIO->fifo;
	}
	status = q5_sd_receive_error();
	if (status)
		return status;
	Q5_SDIO->clear = Q5_SD_STATIC;
	if (!(scr[0] & 0x400))
		return 37;
	status = q5_sd_short_command(55, address);
	if (!status)
		status = q5_sd_short_command(6, 2);
	if (!status) {
		Q5_SDIO->clock &= ~0x1800u;
		Q5_SDIO->clock |= 0x800;
		Q5_SDIO->clock |= 0;
	}
	return status;
}

uint32_t q5_sd_init(void) {
	configure_sdio();
	Q5SdState *state = Q5_SD_STATE;
	unsigned status = q5_sd_power_on();
	if (!status)
		status = identify();
	if (!status)
		status = q5_sd_decode_info(&state->info);
	if (!status)
		status = q5_sd_short_command(7, (uint32_t)state->info.rca << 16);
	if (!status) {
		unsigned type = state->type;
		if (type <= Q5_SD_HC || ((type == Q5_SD_MMC || type == 5 || type == Q5_SD_MMC_HC) &&
				state->info.csd.version >= 4))
			status = wide_bus();
	}
	// The type 3 path continues with the narrow bus even after errors.
	if (status && state->type != Q5_SD_MMC)
		return status;
	Q5_SDIO->clock &= ~255u;
	Q5_SDIO->clock |= 4;
	state->mode = 1;
	return 0;
}
