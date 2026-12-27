/* F103 serial flash. SPI2 uses PB12 for chip select and DMA1 channels 4 and 5. */
#include "spi.h"
#include "clocks.h"
#include "dma.h"
#include "gpio.h"
#include "registers.h"

enum {
	GPIO_B = 0x40010c00, SELECT = 1u << 12, SPI2 = 0x40003800,
	RX = Q5_DMA1 + 0x44, TX = Q5_DMA1 + 0x58, RX_COMPLETE = 1u << 13,
	READ_ERROR = 0x20002884, DMA_MODE = 0x20002888, TX_BYTE = 0x2000288c
};

// 0x42bb4
void q5_spi_configure(uintptr_t spi, const Q5SpiConfig *config) {
	Q5_U16(spi) = (Q5_U16(spi) & 0x3040) | config->direction | config->mode |
		config->size | config->polarity | config->phase | config->select |
		config->prescaler | config->first_bit;
	Q5_U16(spi + 0x1c) &= ~0x800;
	Q5_U16(spi + 0x10) = config->polynomial;
}

void q5_spi_enable(uintptr_t spi, int enable) {
	uint16_t word = Q5_U16(spi);
	Q5_U16(spi) = enable ? word | 64 : word & ~64;
}

void q5_spi_dma_request(uintptr_t spi, uint16_t mask, int enable) {
	uint16_t word = Q5_U16(spi + 4);
	Q5_U16(spi + 4) = enable ? word | mask : word & ~mask;
}

void q5_spi_send(uintptr_t spi, uint16_t word) {
	Q5_U16(spi + 12) = word;
}

uint16_t q5_spi_receive(uintptr_t spi) {
	return Q5_U16(spi + 12);
}

int q5_spi_flag(uintptr_t spi, uint16_t mask) {
	return (Q5_U16(spi + 8) & mask) != 0;
}

// 0x58192. The touch and temperature readers allow 501 polls per flag.
static int ready(uint16_t flag) {
	for (unsigned i = 0; i < 501; ++i)
		if (q5_spi_flag(SPI2, flag))
			return 1;
	return 0;
}

uint8_t q5_spi2_exchange(uint8_t byte) {
	if (!ready(2))
		return 0;
	q5_spi_send(SPI2, byte);
	return ready(1) ? (uint8_t)q5_spi_receive(SPI2) : 0;
}

// 0x249ce
void q5_spi_dma_mode(unsigned mode) {
	if (Q5_U32(DMA_MODE) == mode)
		return;
	Q5_U32(DMA_MODE) = mode;
	if (mode == 1)
		q5_ahb_clock(1, 1);
	q5_dma_reset(RX);
	q5_dma_reset(TX);
	if (mode == 1) {
		Q5DmaConfig config = {
			.peripheral = SPI2 + 12, .memory = 0x200028b8, .count = 0x4000,
			.memory_increment = 0x80, .priority = 0x2000
		};
		q5_dma_configure(RX, &config);
		config.memory = TX_BYTE;
		config.direction = 0x10;
		config.memory_increment = 0;
		config.priority = 0x1000;
		q5_dma_configure(TX, &config);
	}
	q5_spi_dma_request(SPI2, 2, mode == 1);
	q5_spi_dma_request(SPI2, 1, mode == 1);
}

static uint8_t exchange(uint8_t byte) {
	while (!q5_spi_flag(SPI2, 2)) {}
	q5_spi_send(SPI2, byte);
	while (!q5_spi_flag(SPI2, 1)) {}
	return q5_spi_receive(SPI2);
}

static void dma_read(void *dest, unsigned count) {
	Q5_U32(TX) &= ~1u;
	Q5_U32(RX) &= ~1u;
	Q5_U32(TX + 12) = TX_BYTE;
	Q5_U32(RX + 12) = (uintptr_t)dest;
	Q5_U32(RX + 4) = 0;
	Q5_U32(RX + 4) = count;
	Q5_U32(TX + 4) = 0;
	Q5_U32(TX + 4) = count;
	Q5_U32(Q5_DMA1 + 4) = 0xf000;
	Q5_U32(Q5_DMA1 + 4) = 0xf0000;
	q5_spi_receive(SPI2);
	unsigned retries = 200000;
	while (!q5_spi_flag(SPI2, 2) && retries--) {}
	Q5_U32(TX) |= 1;
	Q5_U32(RX) |= 1;
	retries = 200000;
	while (!(Q5_U32(Q5_DMA1) & RX_COMPLETE) && retries--) {}
	Q5_U32(TX) &= ~1u;
	Q5_U32(RX) &= ~1u;
	if (Q5_U32(RX + 4))
		Q5_U8(READ_ERROR) = 1;
}

// 0x2483c. The caller supplies a 16-bit transfer length. The command
// carries the low 24 address bits, most significant byte first.
void q5_spi_read(void *dest, uint32_t address, uint32_t count) {
	q5_gpio_clear(GPIO_B, SELECT);
	exchange(3);
	exchange(address >> 16);
	exchange(address >> 8);
	exchange(address);
	if (count > 32 && Q5_U32(DMA_MODE)) {
		dma_read(dest, count);
	} else {
		uint8_t *out = dest;
		while (count--)
			*out++ = exchange(0xa5);
	}
	q5_gpio_set(GPIO_B, SELECT);
}
