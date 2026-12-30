// Minimal 320 x 240 status display. No external fonts or printer UI.
#include "diagnostic.h"
#include "../../src/independent/home_font.h"

#define COMMAND REG16(0x6001fffe)
#define DATA REG16(0x60020000)
#define BCR REG32(0xa0000000)
#define BTR REG32(0xa0000004)

enum {
	BACKGROUND = 0x08e4, HEADER = 0x11a7, LINE = 0x222b,
	WHITE = 0xf7de, MUTED = 0x9df8, MINT = 0x572f, AMBER = 0xfe8a
};

static unsigned display;
static char identification[5];

static void bus_pins(uint32_t port, uint16_t pins) {
	for (unsigned pin = 0; pin < 16; ++pin)
		if (pins & BIT(pin))
			pin_mode(port, pin, 11);
}

static unsigned read_id(unsigned command) {
	COMMAND = command;
	(void)DATA;
	(void)DATA;
	unsigned high = DATA & 255;
	return (high << 8) | (DATA & 255);
}

static void coordinate(unsigned n) {
	DATA = n >> 8;
	DATA = n & 255;
}

static void window(unsigned x, unsigned y, unsigned w, unsigned h) {
	COMMAND = 0x2a;
	coordinate(x);
	coordinate(x+w-1);
	COMMAND = 0x2b;
	coordinate(y);
	coordinate(y+h-1);
	COMMAND = 0x2c;
}

static void box(unsigned x, unsigned y, unsigned w, unsigned h, uint16_t color) {
	window(x, y, w, h);
	for (unsigned left = w*h; left; --left)
		DATA = color;
}

static void label(unsigned x, unsigned y, unsigned size, const char *text, uint16_t ink, uint16_t bg) {
	while (*text && x+size*6 <= 320) {
		unsigned c = (uint8_t)*text++;
		if (c < ' ' || c > 'Z')
			c = '?';
		window(x, y, 6*size, 7*size);
		for (unsigned i = 0; i < 7; ++i) {
			uint8_t row = home_glyphs[c-' '][i];
			for (unsigned sy = 0; sy < size; ++sy)
				for (unsigned j = 0; j < 6; ++j)
					for (unsigned sx = 0; sx < size; ++sx)
						DATA = row & (0x80 >> j) ? ink : bg;
		}
		x += size*6;
	}
}

static void draw_page(void) {
	box(0, 0, 320, 240, BACKGROUND);
	box(0, 0, 320, 41, HEADER);
	box(0, 0, 5, 41, MINT);
	label(16, 10, 3, "OPENQ5", WHITE, HEADER);
	label(138, 14, 2, "F103 / DIAG 02", MUTED, HEADER);
	box(16, 55, 10, 10, MINT);
	label(34, 53, 2, "HEAT OFF", WHITE, BACKGROUND);
	box(162, 55, 10, 10, MINT);
	label(180, 53, 2, "MOTORS OFF", WHITE, BACKGROUND);
	box(16, 79, 288, 1, LINE);
	label(16, 88, 1, "TEMPERATURE ESTIMATES / TYPE 1", MUTED, BACKGROUND);
	box(16, 148, 288, 1, LINE);
	box(0, 208, 320, 32, HEADER);
	label(16, 217, 2, "UNVERIFIED", AMBER, HEADER);
	label(188, 217, 2, "READ ONLY", WHITE, HEADER);
}

const char *diag_panel_start(void) {
	AHB |= BIT(8);
	(void)AHB;
	BSRR(GPIOD) = BIT(13+16);  // backlight off
	BSRR(GPIOC) = BIT(6+16);
	pin_mode(GPIOD, 13, 2);
	pin_mode(GPIOC, 6, 2);
	BCR = 0;
	// FSMC D0..15, A16, NOE, NWE and NE1. Exclude every motor pin.
	bus_pins(GPIOD, 0xcfb3);
	bus_pins(GPIOE, 0xff80);  // D4..D12. Leave PE5 and PE6 unchanged.
	// Nine nominal 8 MHz cycles. The mapped 72 MHz build uses 75.
	BTR = (7u << 8) | 2u;
	BCR = BIT(12) | BIT(4) | BIT(0);  // 16-bit SRAM bus, asynchronous, no WAIT
	diag_delay_us(10000);
	BSRR(GPIOC) = BIT(6);
	diag_delay_us(120000);
	display = read_id(0xd3);
	if (display != 0x9341)
		display = read_id(4);
	static const char hex[] = "0123456789ABCDEF";
	for (unsigned i = 0; i < 4; ++i)
		identification[i] = hex[(display >> (12-4*i)) & 15];
	if (display != 0x9341 && display != 0x8552) {
		display = 0;
		BCR = 0;
		return identification;
	}
	COMMAND = 0x11;  // leave sleep
	diag_delay_us(120000);
	// Use the Q5's reversed landscape setting on both controllers.
	// Change both address directions and keep the original color order.
	COMMAND = 0x36;
	DATA = display == 0x9341 ? 0x28 : 0x64;
	COMMAND = 0x3a;
	DATA = display == 0x9341 ? 0x55 : 5;
	COMMAND = 0x29;
	draw_page();
	BSRR(GPIOD) = BIT(13);
	return identification;
}

int diag_panel_present(void) {
	return display != 0;
}

// Only redraw a row when its contents change. Blank trailing cells if
// a shorter report replaces a longer one.
static char previous[4][25];

static void update(unsigned line, unsigned y, const char *text, uint16_t ink) {
	char *old = previous[line];
	for (unsigned i = 0; i < 24; ++i) {
		char c = *text ? *text++ : ' ';
		if (old[i] != c) {
			char glyph[] = {c, 0};
			label(16+i*12, y, 2, glyph, ink, BACKGROUND);
			old[i] = c;
		}
	}
}

void diag_panel_update(const DiagReadings *r, const char *card) {
	if (!display)
		return;
	update(0, 103, r->tool, WHITE);
	update(1, 126, r->bed, WHITE);
	update(2, 160, r->touch, MUTED);
	update(3, 184, card, MUTED);
}
