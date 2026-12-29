#include "display_assets.h"
#include "display_bitmap.h"
#include "display_draw.h"
#include "display_image_method.h"
#include "display_paint.h"
#include "display_text_io.h"
#include "lcd_bus.h"
#include "registers.h"
#include "sd_name_io.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "../independent/inspection_resources.h"
#elif defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
#include "../independent/home_panel.h"
#endif

enum {
	NAME_TABLE = 0x3000, LENGTH_TABLE = 0x7000, ENTRIES = 0x8000,
	SCREEN = 0x9000, IMAGES = 0x2f000, RETRY = 0x20002884, BUFFER = 0x200028b8,
	OFFSET = 0x2000ce64, COLORS = 0x2000b5cc, WIDTH = 320, HEIGHT = 240, ROWS = 24
};

int q5_compare_asset_name(const uint8_t *a, const uint8_t *b) {
	while (*a && *a == *b) {
		++a;
		++b;
	}
	return (int)*a - *b;
}

void q5_load_image(const uint8_t *name, void *dest) {
#ifdef OPENQ5_INSPECTION_PANEL
	name = openq5_inspection_image((uintptr_t)name);
#elif defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	name = openq5_image_name((uintptr_t)name);
#endif
	uint8_t entries;
	q5_spi_read(&entries, ENTRIES, 1);
	if (entries == 0xff)
		return;
	uint32_t cursor = NAME_TABLE;
	for (unsigned i = 0; i < entries; ++i) {
		uint8_t key[52];
		unsigned used = 0;
		do {
			// A valid name and its terminator fit in the stock scratch buffer.
			if (used == sizeof key)
				return;
			q5_spi_read(key + used, cursor++, 1);
		} while (key[used++]);
		uint32_t length;
		q5_spi_read(&length, LENGTH_TABLE + 4 * i, 4);
		if (q5_compare_asset_name(name, key))
			continue;
		uint32_t address = IMAGES + (i << 14);
		q5_spi_read(dest, address, (uint16_t)length);
		if (Q5_U8(RETRY)) {
			Q5_U8(RETRY) = 0;
			q5_spi_read(dest, address, (uint16_t)length);
		}
		return;
	}
}

void q5_screen_read(uintptr_t source, void *dest, unsigned count) {
	(void)source;
	q5_spi_read(dest, SCREEN + Q5_U32(OFFSET), (uint16_t)count);
	unsigned offset = Q5_U32(OFFSET) + count;
	Q5_U32(OFFSET) = offset < WIDTH * HEIGHT * 2 ? offset : 0;
}

void q5_screen_image(void) {
	for (unsigned row = 0; row < HEIGHT; row += ROWS) {
		q5_screen_read(0x20002868, (void *)BUFFER, WIDTH * ROWS * 2);
		q5_lcd_window(0, row, WIDTH, ROWS);
		q5_lcd_cursor(0, row);
		q5_lcd_begin();
		for (unsigned i = 0; i < WIDTH * ROWS; ++i)
			q5_lcd_data(Q5_U16(BUFFER + i * 2));
	}
	// The final stock call passes the largest coordinates as the dimensions.
	q5_lcd_window(0, 0, WIDTH - 1, HEIGHT - 1);
}

const uint16_t *q5_image_palette(uintptr_t palette) {
	if (!palette || !Q5_U32(palette + 8))
		return 0;
	int entries = Q5_I32(palette);
	if (entries > 256)
		return 0;
	uintptr_t table = Q5_U32(palette + 8);
	for (int i = 0; i < entries; ++i)
		Q5_U16(COLORS + 2 * i) = q5_draw_pack(Q5_U32(table + 4 * i));
	return (const uint16_t *)COLORS;
}


void q5_gui_image(uintptr_t image, int x, int y) {
	x += Q5_I32(Q5_DRAW + 0x40);
	y += Q5_I32(Q5_DRAW + 0x44);
	int16_t bounds[4] = {x, y, x + Q5_U16(image) - 1, y + Q5_U16(image + 2) - 1};
	if (!q5_visible_first(bounds))
		return;
	do {
		uintptr_t palette = Q5_U32(image + 12);
		uint8_t mode = q5_gui_draw_mode(0);
		int transparent = palette && Q5_U8(palette + 4);
		q5_gui_draw_mode(transparent ? mode | 2 : mode & ~2);
		uintptr_t methods = Q5_U32(image + 16);
		int width = Q5_U16(image), height = Q5_U16(image + 2);
		const uint8_t *pixels = (const uint8_t *)Q5_U32(image + 8);
		if (methods) {
			Q5ImageMethod draw = display_image_method(methods);
			draw(x, y, width, height, pixels, palette, 1, 1);
		} else {
			const uint16_t *colors = q5_image_palette(palette);
			int depth = Q5_U16(image + 6);
			if (!colors && depth == 1)
				colors = (const uint16_t *)Q5_DRAW;
			q5_draw_bitmap(x, y, width, height, 1, 1, depth, Q5_U16(image + 4), pixels, colors);
		}
		q5_gui_draw_mode(mode);
	} while (q5_visible_next());
}
