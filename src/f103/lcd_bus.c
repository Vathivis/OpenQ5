/* Stock F103 halfword bus. Coordinates are already narrowed by the drawing layer. */
#include "lcd_bus.h"
#include "state.h"

#define PANEL Q5_U16(Q5_LCD_IDENTIFIER)
#define COMMAND Q5_U16(0x6001fffe)
#define DATA Q5_U16(0x60020000)

static int rotated(uint16_t id) {
	return id == 0x9325 || id == 0x9328 || id == 0x1505;
}

static void reg(uint16_t index, uint16_t value) {
	COMMAND = index;
	DATA = value;
}

static void coordinate(uint16_t value) {
	DATA = value >> 8;
	DATA = (uint8_t)value;
}

// 0x565d4
void q5_lcd_begin(void) {
	uint16_t id = PANEL;
	COMMAND = rotated(id) || id == 0x8989 ? 0x22 : 0x2c;
}

// 0x5660c
void q5_lcd_data(uint16_t word) {
	DATA = word;
}

// 0x56612
void q5_lcd_window(uint16_t x, uint16_t y, uint16_t width, uint16_t height) {
	uint16_t id = PANEL;
	uint16_t last_y = y + height - 1;
	if (rotated(id)) {
		reg(0x50, y);
		reg(0x51, last_y);
		reg(0x52, 320 - x - width);
		reg(0x53, 319 - x);
	} else if (id == 0x8989) {
		reg(0x44, y | (last_y << 8));
		reg(0x45, 320 - x - width);
		reg(0x46, 319 - x);
		q5_lcd_cursor(x, y);
		COMMAND = 0x22;
	} else {
		COMMAND = 0x2a;
		coordinate(x);
		coordinate(x + width - 1);
		COMMAND = 0x2b;
		coordinate(y);
		coordinate(last_y);
	}
}

// 0x57f04
void q5_lcd_cursor(uint16_t x, uint16_t y) {
	uint16_t id = PANEL;
	if (id == 0x8989 || rotated(id)) {
		uint16_t first = id == 0x8989 ? 0x4e : 0x20;
		reg(first, y);
		reg(first + 1, 319 - x);
	} else if (id == 0x9919) {
		reg(0x4e, x);
		reg(0x4f, y);
	} else {
		COMMAND = 0x2a;
		coordinate(x);
		COMMAND = 0x2b;
		coordinate(y);
	}
}

// 0x57f94. The read sequence uses 0x2c on the 0x1505 panel.
uint16_t q5_lcd_read(uint16_t x, uint16_t y) {
	q5_lcd_cursor(x, y);
	uint16_t id = PANEL;
	COMMAND = id == 0x9325 || id == 0x9328 || id == 0x8989 ? 0x22 : 0x2c;
	(void)DATA;
	uint16_t pixel = DATA;
	return (pixel << 11) | (pixel & 0x07e0) | (pixel >> 11);
}

// 0x5803c. The stock checks admit both upper limits.
void q5_lcd_pixel(uint16_t x, uint16_t y, uint16_t color) {
	if (x <= 320 && y <= 240) {
		q5_lcd_cursor(x, y);
		q5_lcd_begin();
		q5_lcd_data(color);
	}
}
