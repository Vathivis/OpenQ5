#include "display_fixed.h"
#include "display_bitmap.h"
#include "display_draw.h"
#include "registers.h"

typedef struct {
	uint16_t first, last;
	const int16_t (*indices)[2];
} Extension;

typedef struct {
	const uint8_t *primary, *secondary;
	const Extension *extra;
	uint16_t first, last;
	uint8_t width, advance, stride;
} Fixed;

typedef struct {
	uintptr_t methods[5];
	uint8_t height, distance;
	int8_t scale_x, scale_y;
	const Fixed *glyphs;
} FixedFont;

#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
#include "../independent/home_panel.h"
#if defined(OPENQ5_INSPECTION_PANEL) || defined(OPENQ5_SIMULATED_BOARD)
#include "../independent/inspection_font.h"
#else
#include "../independent/home_font.h"
#endif

uintptr_t openq5_home_font(void) {
	static const Fixed map = {
		.primary = &home_glyphs[0][0], .first = ' ',
		.last = ' ' + sizeof(home_glyphs) / sizeof(home_glyphs[0]) - 1,
		.width = 5, .advance = 6, .stride = 1
	};
	static const FixedFont font = {
		.methods = {(uintptr_t)q5_fixed_glyph, (uintptr_t)q5_fixed_width},
		.height = 7, .distance = 7, .scale_x = 1, .scale_y = 1, .glyphs = &map
	};
	return (uintptr_t)&font;
}
#endif

#define FONT (*(const FixedFont *volatile *)(Q5_DRAW + 24))
#define X Q5_U16(Q5_DRAW + 34)
#define Y Q5_U16(Q5_DRAW + 36)

static int primary(const Fixed *map, unsigned code) {
	return code >= map->first && code <= map->last;
}

static int secondary(const Fixed *map, unsigned code) {
	const Extension *range = map->extra;
	return range && code >= range->first && code <= range->last;
}

int q5_fixed_has(uintptr_t font, unsigned code) {
	const Fixed *map = ((const FixedFont *)font)->glyphs;
	return primary(map, code) || secondary(map, code);
}

void q5_fixed_info(uintptr_t font, uint16_t *info) {
	(void)font;
	*info = 2;
}

int q5_fixed_width(unsigned code) {
	(void)code;
	return FONT->scale_x * FONT->glyphs->advance;
}

static void bitmap(int x, int y, const Fixed *map, const uint8_t *data, int index) {
	int height = FONT->height;
	int offset = index * height * map->stride;
	q5_draw_bitmap(x, y, map->width, height, FONT->scale_x, FONT->scale_y, 1, map->stride,
		data + offset, (const uint16_t *)Q5_DRAW);
}

void q5_fixed_glyph(unsigned code) {
	const Fixed *map = FONT->glyphs;
	const uint8_t *data = map->primary;
	int base = -1, overlay = -1;
	if (primary(map, code)) {
		base = code - map->first;
	} else if (secondary(map, code)) {
		const int16_t *indices = map->extra->indices[code - map->extra->first];
		base = indices[0];
		overlay = indices[1];
		data = map->secondary;
	}
	if (base != -1) {
		int x = (int16_t)X, y = (int16_t)Y;
		int mode = (int16_t)Q5_U16(Q5_DRAW + 42);
		uint8_t saved = q5_draw_mode(mode);
		bitmap(x, y, map, data, base);
		if (overlay != -1) {
			q5_draw_mode(mode | 2);
			bitmap(x, y, map, data, overlay);
		}
		if (FONT->height < FONT->distance && mode != 2) {
			q5_draw_mode(mode ^ 4);
			// Stock multiplies height by line distance for the top edge.
			q5_draw_fill(x, y + FONT->height * FONT->distance,
				x + FONT->scale_x * map->width, y + FONT->distance);
		}
		q5_draw_mode(saved);
	}
	// Missing codes still consume one cell.
	X += FONT->scale_x * map->advance;
}
