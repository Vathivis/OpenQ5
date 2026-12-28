#include "lcd_setup.h"
#include "clocks.h"
#include "gpio.h"
#include "state.h"

#define PANEL Q5_U16(Q5_LCD_IDENTIFIER)
#define COMMAND Q5_U16(0x6001fffe)
#define DATA Q5_U16(0x60020000)
#define FSMC(bank) Q5_U32(0xa0000000u + 4 * (bank))
#define WRITE_TIMING(bank) Q5_U32(0xa0000104u + 4 * (bank))

static uint32_t timing(const Q5LcdTiming *t) {
	return t->setup | t->hold << 4 | t->data << 8 | t->clock << 20 | t->latency << 24 | t->mode;
}

void q5_lcd_fsmc_configure(const Q5LcdBusConfig *c) {
	unsigned bank = c->bank;
	FSMC(bank) = c->multiplex | c->type | c->width | c->burst | c->async_wait | c->polarity |
		c->wrap | c->wait_active | c->write | c->wait | c->extended | c->write_burst;
	if (c->type == 8)
		FSMC(bank) |= 0x40;
	FSMC(bank + 1) = timing(c->read_timing) | c->read_timing->turnaround << 16;
	WRITE_TIMING(bank) = c->extended == 0x4000 ? timing(c->write_timing) : 0x0fffffff;
}

void q5_lcd_fsmc_enable(unsigned bank, int enable) {
	if (enable)
		FSMC(bank) |= 1;
	else
		FSMC(bank) &= 0xffffe;
}

void q5_lcd_delay(unsigned ticks) {
	// This particular hook is a single return, unlike the spin loops below.
	(void)ticks;
}

static void wait_blocks(unsigned count) {
	while (count--) {
		for (volatile unsigned i = 0; i < 10000; ++i) {
		}
	}
}

static void wait_power(void) {
	for (int i = 0; i < 2; ++i) {
		volatile uint16_t count = 50000;
		while (count)
			--count;
	}
}

static void pins(uintptr_t port, uint16_t mask, uint8_t mode) {
	Q5GpioConfig config = {mask, 3, mode};
	q5_gpio_configure(port, &config);
}

static void start_bus(void) {
	const uintptr_t c = 0x40011000, d = 0x40011400, e = 0x40011800;
	q5_ahb_clock(0x100, 1);
	q5_apb2_clock(0x1f9, 1);
	pins(d, 0xc733, 0x18);
	pins(e, 0xff80, 0x18);
	pins(d, 0x800, 0x18);
	pins(d, 0x80, 0x18);
	pins(e, 0x60, 0x18);
	pins(d, 0x2000, 0x10);
	q5_gpio_clear(d, 0x2000);
	pins(c, 0x40, 0x10);
	q5_gpio_clear(c, 0x40);
	for (volatile unsigned i = 0; i < 4000000; ++i) {
	}
	q5_gpio_set(c, 0x40);

	const Q5LcdTiming read = {.setup = 15, .data = 60};
	const Q5LcdTiming write = {.setup = 9, .data = 8};
	const Q5LcdBusConfig bus = {.width = 16, .write = 0x1000,
		.read_timing = &read, .write_timing = &write};
	q5_lcd_fsmc_configure(&bus);
	q5_lcd_fsmc_enable(0, 1);
}

static void reg(uint16_t index, uint16_t value) {
	COMMAND = index;
	DATA = value;
}

static void read_id(unsigned command) {
	COMMAND = command;
	(void)DATA;
	(void)DATA;
	unsigned high = DATA << 8;
	PANEL = high;
	PANEL = high | DATA;
}

static int reversed(void) {
	return Q5_U8(0x2000a444) == 0xee;
}

static void scan_area(unsigned direction, int partial, unsigned interface) {
	reg(0x50, 0);
	reg(0x51, 239);
	reg(0x52, 0);
	reg(0x53, 319);
	reg(0x60, direction);
	reg(0x61, 1);
	reg(0x6a, 0);
	if (partial) {
		for (int i = 0x80; i <= 0x85; ++i)
			reg(i, 0);
	}
	reg(0x90, 0x10);
	reg(0x92, interface);
}

static void interface_timing(unsigned cycles, unsigned divider) {
	reg(0x93, cycles);
	reg(0x95, divider);
	reg(0x97, 0);
	reg(0x98, 0);
}

static void gate_control(unsigned period, unsigned external) {
	reg(8, period);
	reg(9, 0);
	reg(10, 0);
	reg(12, external);
	reg(13, 0);
	reg(15, 0);
}

static void power_off(unsigned mode) {
	reg(0x10, 0);
	reg(0x11, mode);
	reg(0x12, 0);
	reg(0x13, 0);
}

static void power_on(unsigned intermediate, unsigned final) {
	reg(7, 0x21);
	wait_blocks(50);
	reg(7, intermediate);
	wait_blocks(50);
	reg(7, final);
	wait_blocks(50);
}

static void init_9320(void) {
	reg(0, 0);
	reg(1, 0x100);
	reg(2, 0x700);
	reg(3, 0x1018);
	reg(4, 0);
	gate_control(0x202, 1);
	wait_power();
	reg(7, 0x101);
	wait_power();
	reg(0x10, 0x10c0);
	reg(0x11, 7);
	reg(0x12, 0x110);
	reg(0x13, 0xb00);
	reg(0x29, 0);
	reg(0x2b, 0x4010);
	scan_area(0x2700, 1, 0);
	interface_timing(1, 0x110);
	reg(7, 0x173);
}

static void gamma_93(const uint16_t *value) {
	static const uint8_t index[] = {0x30, 0x31, 0x32, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3c, 0x3d};
	for (unsigned i = 0; i < sizeof(index); ++i)
		reg(index[i], value[i]);
}

static void init_9331(void) {
	reg(0xe7, 0x1014);
	reg(1, 0x100);
	reg(2, 0x200);
	reg(3, 0x1030);
	gate_control(0x202, 0);
	power_off(7);
	wait_blocks(200);
	reg(0x10, 0x1690);
	reg(0x11, 0x227);
	wait_blocks(50);
	reg(0x12, 0xc);
	wait_blocks(50);
	reg(0x13, 0x800);
	reg(0x29, 0x11);
	reg(0x2b, 0xb);
	wait_blocks(50);
	reg(0x20, 0);
	reg(0x21, 0);
	static const uint16_t gamma[] = {0, 0x106, 0, 0x204, 0x160a, 0x707, 0x106, 0x707, 0x402, 0xc0f};
	gamma_93(gamma);
	scan_area(0x2700, 1, 0x600);
	power_on(0x61, 0x133);
}

static void init_9325(void) {
	reg(0xe3, 0x3008);
	reg(0xe7, 0x12);
	reg(0xef, 0x1231);
	int reverse = reversed();
	reg(1, reverse ? 0 : 0x100);
	reg(2, 0x700);
	reg(3, 0x1018);
	reg(4, 0);
	gate_control(0x207, 0);
	power_off(7);
	wait_blocks(10);
	reg(0x10, 0x1290);
	reg(0x11, 0x227);
	wait_blocks(10);
	reg(0x12, 0x1a);
	wait_blocks(10);
	reg(0x13, 0x1800);
	reg(0x29, 0x28);
	reg(0x2b, 12);
	wait_blocks(10);
	reg(0x20, 0);
	reg(0x21, 0);
	wait_blocks(10);
	static const uint16_t gamma[] = {0, 0x305, 3, 0x304, 15, 0x407, 0x204, 0x707, 0x403, 0x1604};
	gamma_93(gamma);
	wait_blocks(10);
	scan_area(reverse ? 0x2700 : 0xa700, 1, 0x600);
	if (PANEL == 0x9328)
		interface_timing(3, 0x110);
	reg(7, 0x133);
}

static void init_1505(void) {
	reg(0xe5, 0x8000);
	reg(0, 1);
	int reverse = reversed();
	reg(1, reverse ? 0 : 0x100);
	wait_blocks(50);
	reg(2, 0x700);
	reg(3, 0x1018);
	reg(4, 0);
	gate_control(0x202, 0);
	power_off(0);
	wait_blocks(50);
	reg(0x10, 0x17b0);
	reg(0x11, 0x37);
	wait_blocks(50);
	reg(0x12, 0x138);
	wait_blocks(50);
	reg(0x13, 0x1700);
	reg(0x29, 0x1f);
	wait_blocks(50);
	reg(0x20, 0);
	reg(0x21, 0);
	static const uint16_t gamma[] = {0x707, 7, 0x603, 0x700, 0x202, 2, 0x1f0f, 0x707, 0, 0, 0x707, 0, 7, 0};
	for (unsigned i = 0; i < sizeof(gamma)/sizeof(gamma[0]); ++i)
		reg(0x30 + i, gamma[i]);
	scan_area(reverse ? 0xa700 : 0x2700, 0, 0);
	interface_timing(3, 0x101);
	power_on(0x31, 0x173);
}

static void init_8989(void) {
	reg(0, 1);
	reg(3, 0xa8a4);
	reg(12, 0);
	reg(13, 0x80c);
	reg(14, 0x2b00);
	reg(0x1e, 0xb0);
	reg(1, 0x2b3f);
	reg(2, 0x600);
	reg(0x10, 0);
	reg(0x11, 0x6058);
	reg(5, 0);
	reg(6, 0);
	reg(0x16, 0xef1c);
	reg(0x17, 3);
	reg(7, 0x233);
	reg(11, 0);
	reg(15, 0);
	reg(0x41, 0);
	reg(0x42, 0);
	reg(0x48, 0);
	reg(0x49, 319);
	reg(0x4a, 0);
	reg(0x4b, 0);
	reg(0x44, 0xef00);
	reg(0x45, 0);
	reg(0x46, 319);
	static const uint16_t gamma[] = {0x707, 0x204, 0x204, 0x502, 0x507, 0x204, 0x204, 0x502};
	for (unsigned i = 0; i < 8; ++i)
		reg(0x30 + i, gamma[i]);
	reg(0x3a, 0x302);
	reg(0x3b, 0x302);
	reg(0x23, 0);
	reg(0x24, 0);
	reg(0x25, 0x8000);
	reg(0x4f, 0);
	reg(0x4e, 0);
}

static void send(unsigned command, const uint8_t *bytes, unsigned count) {
	COMMAND = command;
	for (unsigned i = 0; i < count; ++i)
		DATA = bytes[i];
}

#define SEND(command, ...) send(command, (const uint8_t[]){__VA_ARGS__}, sizeof((const uint8_t[]){__VA_ARGS__}))

static void init_9341(void) {
	COMMAND = 1;
	wait_blocks(150);
	SEND(0xcf, 0, 0xdb, 0x30);
	SEND(0xb1, 0, 0x18);
	SEND(0xed, 0x64, 3, 0x12, 0x81);
	SEND(0xe8, 0x85, 0, 0x70);
	SEND(0xcb, 0x39, 0x2c, 0, 0x34, 2);
	reg(0xf7, 0x20);
	SEND(0xea, 0, 0);
	reg(0xc0, 0x22);
	reg(0xc1, 0x12);
	SEND(0xc5, 0x5c, 0x4c);
	reg(0xc7, 0x8f);
	reg(0x36, reversed() ? 0x28 : 0xe8);
	reg(0x3a, 0x55);
	reg(0xf2, 2);
	reg(0x26, 1);
	// The 0xe1 at file offset 0x57916 is a data byte in the 0xe0 transfer.
	SEND(0xe0, 0xf, 0x20, 0x19, 0xf, 0x10, 8, 0x4a, 0xf6, 0x3a, 0xf, 0x14, 9, 0x18, 11, 8,
		0xe1, 0, 0x1e, 0x1e, 5, 0xf, 4, 0x31, 0x33, 0x43, 4, 11, 6, 0x27, 0x34, 0xf);
	COMMAND = 0x11;
	wait_blocks(5);
	COMMAND = 0x29;
	SEND(0x2a, 0, 0, 1, 0x3f);
	SEND(0x2b, 0, 0, 0, 0xef);
	COMMAND = 0x2c;
}

static void init_other(void) {
	COMMAND = 0x11;
	q5_lcd_delay(120);
	reg(0x36, reversed() ? 0x64 : 0xa4);
	reg(0x3a, 5);
	SEND(0xb2, 12, 12, 0, 0x33, 0x33);
	reg(0xb7, 0x35);
	reg(0xbb, 0x29);
	reg(0xc0, 0x2c);
	reg(0xc2, 1);
	reg(0xc3, 0x10);
	reg(0xc4, 0x20);
	reg(0xc6, 15);
	SEND(0xd0, 0xa4, 0xa1);
	SEND(0xe0, 0xd0, 0, 2, 7, 10, 0x28, 0x32, 0x44, 0x42, 6, 14, 0x12, 0x14, 0x17);
	SEND(0xe1, 0xd0, 0, 2, 7, 10, 0x28, 0x31, 0x54, 0x47, 14, 0x1c, 0x17, 0x1b, 0x1e);
	COMMAND = 0x29;
}

static int recognized(uint16_t id) {
	switch (id) {
	case 0x9320: case 0x9300: case 0x9331: case 0x8989:
	case 0x9325: case 0x9328: case 0x9341: case 0x1505: return 1;
	default: return 0;
	}
}

void q5_lcd_init(void) {
	start_bus();
	wait_blocks(5);
	reg(0, 1);
	wait_blocks(5);
	PANEL = DATA;
	wait_blocks(5);
	PANEL = DATA;
	if (PANEL < 0xff || PANEL == 0xffff)
		read_id(0xd3);
	if (!recognized(PANEL))
		read_id(4);

	switch (PANEL) {
	case 0x9320: case 0x9300: init_9320(); break;
	case 0x9331: init_9331(); break;
	case 0x8989: init_8989(); break;
	case 0x9325: case 0x9328: init_9325(); break;
	case 0x9341: init_9341(); break;
	case 0x1505: init_1505(); break;
	default: init_other(); break;
	}
}
