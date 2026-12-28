#include "sd_spi_setup.h"
#include "clocks.h"
#include "dma.h"
#include "gpio.h"
#include "spi.h"

enum {
	GPIO_A = 0x40010800, GPIO_B = 0x40010c00, SELECT = 1u << 12,
	SPI2 = 0x40003800, RX = Q5_DMA1 + 0x44, TX = Q5_DMA1 + 0x58, PAGE = 256
};

// Serial flash exchanges wait for each TX and RX flag without a timeout.
static uint8_t exchange(uint8_t value) {
	while (!q5_spi_flag(SPI2, 2)) {}
	q5_spi_send(SPI2, value);
	while (!q5_spi_flag(SPI2, 1)) {}
	return q5_spi_receive(SPI2);
}

// 0x23b0c. This always configures both DMA channels. It leaves the
// software mode word at 0x20002888 unchanged.
void q5_spi_init(void) {
	q5_apb1_clock(0x4000, 1);
	q5_apb2_clock(0x118, 1);
	q5_gpio_configure(GPIO_B, &(Q5GpioConfig){0xa000, 3, 0x18});
	q5_gpio_configure(GPIO_B, &(Q5GpioConfig){0x4000, 3, 0x48});
	q5_gpio_configure(GPIO_B, &(Q5GpioConfig){SELECT, 3, 0x10});
	q5_gpio_set(GPIO_B, SELECT);
	q5_gpio_configure(GPIO_A, &(Q5GpioConfig){0x80, 3, 0x10});
	q5_gpio_set(GPIO_A, 0x80);

	const Q5SpiConfig spi = {
		.mode = 0x104, .polarity = 2, .phase = 1, .select = 0x200,
		.prescaler = 8, .polynomial = 7
	};
	q5_spi_configure(SPI2, &spi);
	q5_spi_enable(SPI2, 1);
	q5_gpio_clear(GPIO_B, SELECT);
	exchange(0xab);
	q5_gpio_set(GPIO_B, SELECT);

	q5_ahb_clock(1, 1);
	q5_dma_reset(RX);
	q5_dma_reset(TX);
	Q5DmaConfig config = {
		.peripheral = SPI2 + 12, .memory = 0x200028b8, .count = 0x4000,
		.memory_increment = 0x80, .priority = 0x2000
	};
	q5_dma_configure(RX, &config);
	config.memory = 0x2000288c;
	config.direction = 0x10;
	config.memory_increment = 0;
	config.priority = 0x1000;
	q5_dma_configure(TX, &config);
	q5_spi_dma_request(SPI2, 2, 1);
	q5_spi_dma_request(SPI2, 1, 1);
}

static void flash_command(uint8_t command, uint32_t address, const uint8_t *src, unsigned count) {
	q5_gpio_clear(GPIO_B, SELECT);
	exchange(6);
	q5_gpio_set(GPIO_B, SELECT);

	q5_gpio_clear(GPIO_B, SELECT);
	exchange(command);
	exchange(address >> 16);
	exchange(address >> 8);
	exchange(address);
	for (unsigned i = 0; i < count; ++i)
		exchange(src[i]);
	q5_gpio_set(GPIO_B, SELECT);

	q5_gpio_clear(GPIO_B, SELECT);
	exchange(5);
	while (exchange(0xa5) & 1) {}
	q5_gpio_set(GPIO_B, SELECT);
}

// 0x23ca4. The erase request sends the low 24 address bits unchanged.
// There is no payload and the busy check has no timeout.
void q5_spi_erase_request(uint32_t address) {
	flash_command(0x20, address, 0, 0);
}

static void program_page(const uint8_t *src, uint32_t address, unsigned count) {
	flash_command(2, address, src, count);
}

// 0x23e28. Callers pass a 16-bit count. At a page-aligned address the
// last program command is sent even if the remaining length is zero.
void q5_spi_write(const void *src, uint32_t address, uint32_t count) {
	const uint8_t *bytes = src;
	unsigned offset = address & (PAGE - 1);
	if (offset) {
		unsigned first = PAGE - offset;
		if (count <= first) {
			program_page(bytes, address, count);
			return;
		}
		program_page(bytes, address, first);
		address += first;
		bytes += first;
		count = (uint16_t)(count - first);
	}
	while (count >= PAGE) {
		program_page(bytes, address, PAGE);
		bytes += PAGE;
		address += PAGE;
		count -= PAGE;
	}
	if (count || !offset)
		program_page(bytes, address, count);
}
