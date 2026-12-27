#include "sd_sdio.h"

static void decode_cid(Q5SdCid *id, uint8_t type) {
	const uint32_t *raw = Q5_SD_STATE->cid;
	id->manufacturer = raw[0] >> 24;
	id->oem = raw[0] >> 8;
	id->product = (raw[0] << 24) | (raw[1] >> 8);
	if (type <= Q5_SD_HC) {
		id->product_end = raw[1];
		id->revision = raw[2] >> 24;
		id->serial = (raw[2] << 8) | (raw[3] >> 24);
		id->reserved |= (raw[3] >> 20) & 15;
		id->date = (raw[3] >> 8) & 0xfff;
	} else {
		id->product_end = raw[2] >> 24;
		id->revision = raw[2] >> 16;
		id->serial = (raw[2] << 16) | (raw[3] >> 16);
		id->date = ((raw[3] >> 12) & 15) | ((raw[3] >> 4) & 0xf0);
	}
	id->crc = (raw[3] >> 1) & 127;
	id->end = 1;
}

unsigned q5_sd_decode_info(Q5SdCardInfo *info) {
	const uint32_t *raw = Q5_SD_STATE->csd;
	Q5SdCsd *csd = &info->csd;
	uint8_t type = Q5_SD_STATE->type;
	info->type = type;
	info->rca = Q5_SD_STATE->rca;
	csd->structure = raw[0] >> 30;
	csd->version = (raw[0] >> 26) & 15;
	csd->reserved = (raw[0] >> 24) & 3;
	csd->access_time = raw[0] >> 16;
	csd->clock_cycles = raw[0] >> 8;
	csd->transfer_speed = raw[0];
	csd->command_classes = raw[1] >> 20;
	csd->read_length = (raw[1] >> 16) & 15;
	csd->partial_read = (raw[1] >> 15) & 1;
	csd->write_misaligned = (raw[1] >> 14) & 1;
	csd->read_misaligned = (raw[1] >> 13) & 1;
	csd->dsr = (raw[1] >> 12) & 1;
	csd->reserved2 = 0;

	// Unrecognized types retain the earlier CSD byte for two erase fields.
	uint8_t erase = raw[1] >> 8;
	if (type == Q5_SD_HC) {
		csd->device_size = ((raw[1] & 63) << 16) | (raw[2] >> 16);
		info->capacity = (uint64_t)(csd->device_size + 1) << 19;
		info->block_size = 512;
		erase = raw[2] >> 8;
	} else if (type <= Q5_SD_MMC || type == Q5_SD_MMC_HC) {
		csd->device_size = ((raw[1] & 0x3ff) << 2) | (raw[2] >> 30);
		csd->min_read = (raw[2] >> 27) & 7;
		csd->max_read = (raw[2] >> 24) & 7;
		csd->min_write = (raw[2] >> 21) & 7;
		csd->max_write = (raw[2] >> 18) & 7;
		csd->multiplier = (raw[2] >> 15) & 7;
		erase = raw[2] >> 8;
		if (type == Q5_SD_MMC_HC) {
			info->capacity = Q5_SD_STATE->info.capacity;
			info->block_size = Q5_SD_STATE->info.block_size;
		} else {
			info->block_size = 1u << csd->read_length;
			info->capacity = (uint64_t)(csd->device_size + 1) << (csd->multiplier + 2 + csd->read_length);
		}
	}
	csd->erase_single = (erase >> 6) & 1;
	csd->erase_size = ((erase & 63) << 1) | ((raw[2] >> 7) & 1);
	csd->protect_group_size = raw[2] & 127;
	csd->protect_enabled = raw[3] >> 31;
	csd->ecc = (raw[3] >> 29) & 3;
	csd->write_factor = (raw[3] >> 26) & 7;
	csd->write_length = (raw[3] >> 22) & 15;
	csd->partial_write = (raw[3] >> 21) & 1;
	csd->reserved3 = 0;
	csd->content_protection = (raw[3] >> 16) & 1;
	csd->format_group = (raw[3] >> 15) & 1;
	csd->copy = (raw[3] >> 14) & 1;
	csd->permanent_protect = (raw[3] >> 13) & 1;
	csd->temporary_protect = (raw[3] >> 12) & 1;
	csd->format = (raw[3] >> 10) & 3;
	csd->ecc_code = (raw[3] >> 8) & 3;
	csd->crc = (raw[3] >> 1) & 127;
	csd->end = 1;
	if (type <= Q5_SD_MMC || type == Q5_SD_MMC_HC)
		decode_cid(&info->cid, type);
	return 0;
}

static unsigned stop_transfer(void) {
	q5_sd_command(0, 12, 0x40);
	uint32_t status = q5_sd_wait_command();
	if (status & Q5_SD_CMD_TIMEOUT) {
		Q5_SDIO->clear = Q5_SD_CMD_TIMEOUT;
		return 3;
	}
	if (status & Q5_SD_CMD_CRC) {
		Q5_SDIO->clear = Q5_SD_CMD_CRC;
		return 1;
	}
	if (Q5_SDIO->response_command != 12)
		return 16;
	Q5_SDIO->clear = Q5_SD_STATIC;
	return Q5_SDIO->response[0] & 8;
}

static void clear_transfer(unsigned flag) {
	Q5_SDIO->clear |= flag;
	Q5_SDIO->mask &= ~Q5_SD_TRANSFER_MASK;
}

void q5_sdio_irq(void) {
	Q5SdState *state = Q5_SD_STATE;
	if (Q5_SDIO->status & Q5_SD_DATA_END) {
		state->error = state->stop == 1 ? stop_transfer() : 0;
		clear_transfer(Q5_SD_DATA_END);
		state->complete = 1;
		(void)state->error;
		return;
	}
	static const uint16_t flags[] = {
		Q5_SD_DATA_CRC, Q5_SD_DATA_TIMEOUT, Q5_SD_RX_OVERRUN,
		Q5_SD_TX_UNDERRUN, Q5_SD_START_ERROR
	};
	static const uint8_t errors[] = {2, 4, 6, 5, 7};
	for (unsigned i = 0; i < sizeof(errors); ++i) {
		if (Q5_SDIO->status & flags[i]) {
			clear_transfer(flags[i]);
			state->error = errors[i];
			break;
		}
	}
}
