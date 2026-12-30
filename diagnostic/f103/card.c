// On-demand SD v2 reader. Only CMD17 can transfer a data block.
#include "diagnostic.h"

#define SD 0x40018000u
#define POWER REG32(SD)
#define CLKCR REG32(SD + 4)
#define ARG REG32(SD + 8)
#define CMD REG32(SD + 0x0c)
#define RESPCMD REG32(SD + 0x10)
#define RESP1 REG32(SD + 0x14)
#define DTIMER REG32(SD + 0x24)
#define DLEN REG32(SD + 0x28)
#define DCTRL REG32(SD + 0x2c)
#define STA REG32(SD + 0x34)
#define ICR REG32(SD + 0x38)
#define MASK REG32(SD + 0x3c)
#define FIFO REG32(SD + 0x80)

enum {
	CMD_CRC = BIT(0), CMD_TIMEOUT = BIT(2), RESPONSE = BIT(6), SENT = BIT(7),
	DATA_ERROR = BIT(1) | BIT(3) | BIT(5) | BIT(9),
	DATA_END = BIT(8), BLOCK_END = BIT(10), AVAILABLE = BIT(21),
	SHORT = BIT(6), LONG = 3u << 6, START = BIT(10)
};

static int command(unsigned index, uint32_t argument, uint32_t *reply) {
	unsigned mode = !index ? 0 : (index == 2 || index == 9) ? LONG : SHORT;
	ICR = CMD_CRC | CMD_TIMEOUT | RESPONSE | SENT;
	ARG = argument;
	CMD = START | mode | index;
	for (unsigned i = 0; i < 10000; ++i) {
		uint32_t flags = STA;
		if (flags & CMD_TIMEOUT)
			return 0;
		// ACMD41 returns an R3 response without a CRC.
		if ((flags & CMD_CRC) && index != 41)
			return 0;
		if (!index && (flags & SENT))
			return 1;
		if (!(flags & (RESPONSE | CMD_CRC)))
			continue;
		if (mode == SHORT && index != 41 && RESPCMD != index)
			return 0;
		*reply = RESP1;
		if (index == 3)
			return !(*reply & 0xe000u);
		if (index == 8 || index == 41 || mode == LONG)
			return 1;
		return !(*reply & 0xfdffe008u);
	}
	return 0;
}

static int high_capacity;
static uint32_t buffer[128];

const char *diag_sector(uint32_t lba, uint32_t *out) {
	if (!high_capacity && lba > UINT32_MAX/512)
		return "SD ADDRESS ERROR";
	DCTRL = 0;
	uint32_t reply;
	ICR = 0x7ff;
	DTIMER = 100000;
	DLEN = 512;
	DCTRL = (9u << 4) | BIT(1) | BIT(0);  // 512 bytes, card to controller
	if (!command(17, high_capacity ? lba : lba*512, &reply))
		return "SD READ COMMAND ERROR";
	unsigned words = 0;
	for (unsigned i = 0; i < 200000; ++i) {
		uint32_t flags = STA;
		if (flags & DATA_ERROR)
			return "SD READ ERROR";
		if (flags & AVAILABLE) {
			if (words == 128)
				return "SD EXTRA DATA";
			out[words++] = FIFO;
		} else if ((flags & (DATA_END | BLOCK_END)) == (DATA_END | BLOCK_END)) {
			if (words != 128)
				return "SD SHORT READ";
			return 0;
		}
	}
	return "SD READ TIMEOUT";
}

static const char *probe(DiagCard *files) {
	uint32_t reply;
	if (!command(0, 0, &reply) || !command(8, 0x1aa, &reply))
		return "SD NO V2 RESPONSE";
	if ((reply & 0xfff) != 0x1aa)
		return "SD VOLTAGE ERROR";
	unsigned tries = 120;
	do {
		if (!command(55, 0, &reply) || !(reply & BIT(5)) ||
				!command(41, 0x40ff8000u, &reply))
			return "SD INIT ERROR";
		if (reply & BIT(31))
			break;
		if (!--tries)
			return "SD NOT READY";
		diag_delay_us(9000);
	} while (1);
	if (!(reply & 0x00ff8000u))
		return "SD VOLTAGE ERROR";
	high_capacity = !!(reply & BIT(30));
	if (!command(2, 0, &reply) || !command(3, 0, &reply))
		return "SD ID ERROR";
	uint32_t rca = reply & 0xffff0000u;
	if (!rca || !command(9, rca, &reply) || !command(7, rca, &reply))
		return "SD SELECT ERROR";
	for (unsigned i = 0; i < 100; ++i) {
		if (!command(13, rca, &reply))
			return "SD STATUS ERROR";
		if ((reply & 0x1f00) == 0x0900) {  // ready, transfer state
			if (!high_capacity && !command(16, 512, &reply))
				return "SD BLOCK SIZE ERROR";
			const char *error = diag_sector(0, buffer);
			if (error)
				return error;
			if (files)
				return diag_volume(files, buffer);
			if (buffer[127] >> 16 == 0xaa55)
				return high_capacity ? "SDHC LBA0 OK 55AA" : "SDSC LBA0 OK 55AA";
			return high_capacity ? "SDHC LBA0 OK RAW" : "SDSC LBA0 OK RAW";
		}
		diag_delay_us(1000);
	}
	return "SD BUSY";
}

const char *diag_sd_read(DiagCard *files) {
	AHB |= BIT(10);
	(void)AHB;
	MASK = 0;
	DCTRL = 0;
	CMD = 0;
	CLKCR = 0;
	POWER = 0;
	ICR = 0x7ff;
	// Narrow bus. Leave the unused data lines pulled up.
	BSRR(GPIOC) = BIT(9) | BIT(10) | BIT(11);
	for (unsigned pin = 9; pin <= 11; ++pin)
		pin_mode(GPIOC, pin, 8);
	pin_mode(GPIOC, 8, 11);
	pin_mode(GPIOC, 12, 11);
	pin_mode(GPIOD, 2, 11);
	POWER = 3;
	diag_delay_us(1000);
	CLKCR = BIT(8) | 38u;
	diag_delay_us(2000);
	const char *result = probe(files);
	DCTRL = 0;
	CMD = 0;
	ICR = 0x7ff;
	CLKCR = 0;
	POWER = 0;
	pin_mode(GPIOC, 8, 4);
	pin_mode(GPIOC, 12, 4);
	pin_mode(GPIOD, 2, 4);
	AHB &= ~BIT(10);
	return result;
}
