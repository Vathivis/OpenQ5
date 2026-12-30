// Independent 320 x 240 diagnostic menu. No external fonts or printer UI.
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

enum Page { MENU, TEMPS, INPUTS, TOUCH, CARD, BOARD, COLORS, TARGETS };
static enum Page page;
static int pattern_seen;
static unsigned chart_sample;
static char previous[9][48];

static void field(unsigned row, unsigned x, unsigned y, unsigned size, unsigned cells,
		const char *text, uint16_t color, uint16_t bg) {
	for (unsigned i = 0; i < cells; ++i) {
		char c = *text ? *text++ : ' ';
		if (previous[row][i] != c) {
			char glyph[] = {c, 0};
			label(x+i*6*size, y, size, glyph, color, bg);
			previous[row][i] = c;
		}
	}
}

static void line(unsigned row, unsigned y, const char *text, uint16_t color) {
	field(row, 16, y, 2, 24, text, color, BACKGROUND);
}

static void button(unsigned x, unsigned width, const char *text) {
	box(x, 191, width, 41, LINE);
	box(x, 191, 4, 41, MINT);
	label(x+18, 204, 2, text, WHITE, LINE);
}

static void pattern(void) {
	static const uint16_t bars[] = {0xffff,0xffe0,0x07ff,0x07e0,0xf81f,0xf800,0x001f,0};
	label(16, 45, 2, "TOP LEFT", WHITE, BACKGROUND);
	label(196, 45, 2, "TOP RIGHT", WHITE, BACKGROUND);
	for (unsigned i = 0; i < 8; ++i)
		box(16+i*36, 68, 36, 44, bars[i]);
	for (unsigned i = 0; i < 32; ++i) {
		unsigned x = 16+i*9;
		unsigned gray = (i << 11) | ((i*63/31) << 5) | i;
		box(x, 119, 9, 15, gray);
		box(x, 136, 9, 14, i << 11);
		box(x, 152, 9, 14, (i*63/31) << 5);
		box(x, 168, 9, 14, i);
	}
	label(173, 208, 2, "BOTTOM", MUTED, BACKGROUND);
	pattern_seen = 1;
}

const char *diag_pattern(void) {
	return pattern_seen ? "PATTERN SHOWN / CHECK BY EYE" : "PATTERN NOT SHOWN";
}

static void draw_page(enum Page next) {
	static const char *const titles[] = {"OPENQ5", "TEMPERATURES", "ENDSTOPS", "TOUCH",
		"SD CARD", "HARDWARE", "DISPLAY"};
	page = next;
	for (unsigned i = 0; i < 9; ++i)
		for (unsigned j = 0; j < 48; ++j)
			previous[i][j] = ' ';
	box(0, 0, 320, 240, BACKGROUND);
	if (page == TARGETS) {
		Point t = diag_target();
		char count[] = "TARGET 1 / 5";
		count[7] = '0'+diag_target_number();
		label(88, 63, 2, count, WHITE, BACKGROUND);
		label(58, 158, 2, "TAP AND LIFT ONCE", MUTED, BACKGROUND);
		label(76, 182, 1, "WAIT 30 SECONDS TO CANCEL", MUTED, BACKGROUND);
		box(t.x-14, t.y-1, 29, 3, MINT);
		box(t.x-1, t.y-14, 3, 29, MINT);
		box(t.x-3, t.y-3, 7, 7, WHITE);
		return;
	}
	box(0, 0, 320, 36, HEADER);
	box(0, 0, 5, 36, MINT);
	label(14, page ? 11 : 8, page ? 2 : 3, titles[page], WHITE, HEADER);
	if (page == MENU) {
		static const char *const names[] = {"TEMP", "ENDSTOPS", "TOUCH", "SD CARD", "HARDWARE", "DISPLAY"};
		label(133, 15, 1, "DIAG 02", MINT, HEADER);
		for (unsigned i = 0; i < 6; ++i) {
			unsigned x = 10+155*(i%2), y = 44+54*(i/2);
			box(x, y, 145, 47, LINE);
			box(x, y, 3, 47, i < 2 ? MINT : i < 4 ? 0x651e : AMBER);
			label(x+10, y+8, 2, names[i], WHITE, LINE);
		}
		label(20, 128, 1, "HOLD 2S TO ALIGN", MUTED, LINE);
		label(175, 74, 1, "X Y Z / PROBE", MUTED, LINE);
		label(20, 182, 1, "MCU / LCD / CLOCK", MUTED, LINE);
		label(175, 182, 1, "BARS / GRADIENTS", MUTED, LINE);
		box(0, 207, 320, 33, HEADER);
		label(12, 214, 1, "HEAT AND MOTION LOCKED", MINT, HEADER);
		label(12, 226, 1, "UNVERIFIED / READ ONLY", AMBER, HEADER);
		return;
	}
	button(12, 108, "MENU");
	switch (page) {
	case TEMPS:
		chart_sample = UINT32_MAX;
		label(134, 200, 1, "TYPE 1 ESTIMATES / C", MUTED, BACKGROUND);
		label(134, 216, 1, "LAST 32 SAMPLES / AUTO SCALE", MUTED, BACKGROUND);
		break;
	case INPUTS:
		label(16, 48, 1, "TOWER INPUTS / ACTIVE HIGH", MUTED, BACKGROUND);
		label(16, 143, 1, "LEVELING PROBE / ACTIVE LOW", MUTED, BACKGROUND);
		label(142, 208, 1, "NO MOTION / RAW LEVELS", MINT, BACKGROUND);
		break;
	case TOUCH:
		button(132, 176, "ALIGN TOUCH");
		label(16, 48, 1, "RAW AND MAPPED POSITION", MUTED, BACKGROUND);
		label(16, 119, 1, "FIVE POINT CHECK / VOLATILE", MUTED, BACKGROUND);
		break;
	case CARD:
		button(132, 176, "READ CARD");
		label(16, 48, 1, "FAT32 / FIRST 512 BYTES / NO WRITES", MUTED, BACKGROUND);
		label(16, 172, 1, "Q5.CFG OR Q5TEST.TXT / NO SETTINGS APPLIED", MUTED, BACKGROUND);
		break;
	case BOARD:
		label(16, 48, 1, "OPENQ5 F103 DIAG 02 / UNVERIFIED", MINT, BACKGROUND);
		label(141, 208, 1, "NOMINAL CLOCK / RCC CFGR", MUTED, BACKGROUND);
		break;
	case COLORS:
		pattern();
		break;
	default:
		break;
	}
}

static void trend(const DiagReadings *r, unsigned index, unsigned y, uint16_t ink) {
	const DiagHistory *h = &r->history[index];
	unsigned n = r->samples < HISTORY ? r->samples : HISTORY;
	int lo = 5000, hi = -550;
	for (unsigned i = 0; i < n; ++i) {
		int t = h->recent[i];
		if (t == INVALID_TEMP)
			continue;
		if (t < lo)
			lo = t;
		if (t > hi)
			hi = t;
	}
	box(16, y, 288, 23, HEADER);
	for (unsigned i = 0; i < n; ++i) {
		int t = h->recent[(r->samples-n+i) % HISTORY];
		unsigned x = 16+(HISTORY-n+i)*9;
		if (t == INVALID_TEMP)
			box(x, y+20, 7, 3, 0xf9e8);
		else
			box(x, y+(hi == lo ? 10 : 20*(hi-t)/(hi-lo)), 8, 3, ink);
	}
}

void diag_panel_update(const DiagReadings *r) {
	if (!display || page == TARGETS)
		return;
	field(0, 210, 11, 2, 9, r->time, WHITE, HEADER);
	switch (page) {
	case MENU:
		field(1, 20, 74, 1, 22, r->tool, MUTED, LINE);
		field(2, 175, 128, 1, 22, r->card.status, MUTED, LINE);
		field(3, 164, 220, 1, 25, r->touch, MUTED, HEADER);
		break;
	case TEMPS:
		for (unsigned i = 0; i < 2; ++i) {
			unsigned y = 47+i*71;
			line(1+i, y, i ? r->bed : r->tool, WHITE);
			field(3+i, 16, y+21, 1, 48, r->history[i].range, MUTED, BACKGROUND);
			if (chart_sample != r->samples)
				trend(r, i, y+35, i ? AMBER : MINT);
		}
		chart_sample = r->samples;
		break;
	case INPUTS:
		for (unsigned i = 0; i < 4; ++i)
			line(1+i, i == 3 ? 160 : 65+26*i, r->input[i], i == 3 ? AMBER : WHITE);
		break;
	case TOUCH:
		line(1, 65, r->touch, WHITE);
		line(2, 90, diag_pixels(r), WHITE);
		line(3, 135, diag_alignment(), MINT);
		line(4, 160, diag_mapping(), MUTED);
		break;
	case CARD:
		line(1, 67, r->card.status, MINT);
		line(2, 94, r->card.root, WHITE);
		line(3, 121, r->card.file, WHITE);
		field(4, 16, 148, 1, 48, r->card.sample, MUTED, BACKGROUND);
		break;
	case BOARD:
		line(1, 67, r->chip, WHITE);
		line(2, 96, r->flash, WHITE);
		line(3, 125, r->lcd, WHITE);
		line(4, 154, r->clock, WHITE);
		break;
	default:
		break;
	}
}

void diag_navigate(DiagReadings *r) {
	Point p;
	unsigned action = diag_gesture(r, &p);
	if (action == TIMED_OUT) {
		draw_page(MENU);
	} else if (action == HOLD && page != TARGETS) {
		diag_begin_targets(r->seconds);
		draw_page(TARGETS);
	} else if (action == TAP) {
		if (page == TARGETS) {
			draw_page(diag_next_target(r->seconds) ? TOUCH : TARGETS);
		} else if (page == MENU) {
			int x = p.x-10, y = p.y-44;
			if ((unsigned)x < 300 && (unsigned)y < 155 && x%155 < 145 && y%54 < 47)
				draw_page(1+2*(y/54)+x/155);
		} else if (p.y >= 191 && p.y < 232) {
			if (p.x >= 12 && p.x < 120) {
				draw_page(MENU);
			} else if (p.x >= 132 && p.x < 308) {
				if (page == TOUCH) {
					diag_begin_targets(r->seconds);
					draw_page(TARGETS);
				} else if (page == CARD) {
					diag_scan(r, 1);
				}
			}
		}
	}
	diag_panel_update(r);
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
	diag_touch_init(display);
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
	draw_page(MENU);
	BSRR(GPIOD) = BIT(13);
	return identification;
}

int diag_panel_present(void) {
	return display != 0;
}
