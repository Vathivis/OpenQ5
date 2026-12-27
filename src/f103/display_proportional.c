#include "display_proportional.h"
#include "display_menu.h"
#include "display_dialog.h"
#include "display_draw.h"
#include "display_bitmap.h"
#include "sd_name_io.h"
#include "runtime.h"

typedef struct {
	uint8_t size, advance, stride;
	const uint8_t *data;
} Character;

typedef struct Range {
	uint16_t first, last;
	const Character *characters;
	const struct Range *next;
} Range;

typedef struct {
	uintptr_t methods[5];
	uint8_t height, distance;
	int8_t scale_x, scale_y;
	const Range *ranges;
} VariableFont;

#define FONT (*(const VariableFont *volatile *)(Q5_DRAW + 24))
#define EXTERNAL ((const VariableFont *)Q5_RESOURCE(0x70bfc))
#define X Q5_U16(Q5_DRAW + 34)
#define Y Q5_U16(Q5_DRAW + 36)
#define GLYPH ((uint8_t *)0x2000cd30)

unsigned q5_gui_background_pixel(void) {
	return Q5_U16(Q5_DRAW);
}

unsigned q5_gui_foreground_pixel(void) {
	return Q5_U16(Q5_INK);
}

unsigned q5_gui_background(void) {
	return q5_draw_expand(q5_gui_background_pixel());
}

unsigned q5_gui_foreground(void) {
	return q5_draw_expand(q5_gui_foreground_pixel());
}

void *q5_gui_memset(void *dest, int value, unsigned count) {
	q5_fill_backward(dest, count, value);
	return dest;
}

static const Range *find(const VariableFont *font, unsigned code) {
	for (const Range *r = font->ranges; r; r = r->next)
		if (code >= r->first && code <= r->last)
			return r;
	return 0;
}

void q5_proportional_info(uintptr_t font, uint16_t *info) {
	(void)font;
	*info = 1;
}

int q5_proportional_has(uintptr_t font, unsigned code) {
	return find((const VariableFont *)font, code) != 0;
}

int q5_proportional_width(unsigned code) {
	const VariableFont *font = FONT;
	const Range *r = find(font, code);
	if (!r)
		return 0;
	if (font == EXTERNAL)
		return code < 0x81 ? 8 : 16;
	return r->characters[code - r->first].size * font->scale_x;
}

static const uint8_t *external_glyph(unsigned code, void *invalid_buffer) {
	q5_text_encoding_file();
	if (code < 0x80)
		return Q5_STRING(0x0806d094 + code * 8);
	unsigned lead = code >> 8, trail = (uint8_t)code;
	if (lead < 0x81 || lead == 0xff || trail < 0x40 || trail == 0xff) {
		// 0x722c8 passes the caller's R7 into the 32-byte clear.
		q5_clear_backward(invalid_buffer, 32);
		return 0;
	}
	unsigned column = trail - (trail < 0x7f ? 0x40 : 0x41);
	unsigned index = 190 * (lead - 0x81) + column;
	q5_gui_memset(GLYPH, 0, 32);
	q5_spi_read(GLYPH, 0x62d000 + index * 32, 32);
	return GLYPH;
}

void q5_proportional_glyph(unsigned code, void *invalid_buffer) {
	int mode = (int16_t)Q5_U16(Q5_DRAW + 42);
	const VariableFont *font = FONT;
	const Range *r = find(font, code);
	if (!r)
		return;
	const Character *ch = r->characters;
	const uint8_t *data;
	if (font == EXTERNAL) {
		data = external_glyph(code, invalid_buffer);
		if (!data && code >= 0x80)
			return;
	} else {
		ch += code - r->first;
		data = ch->data;
	}

	uint8_t old = q5_draw_mode(mode);
	q5_draw_bitmap((int16_t)X, (int16_t)Y, ch->size, font->height, font->scale_x, font->scale_y,
		1, ch->stride, data, (const uint16_t *)Q5_DRAW);
	font = FONT;
	if (font->height < font->distance && mode != 2) {
		int height = font->height * font->scale_y;
		int distance = font->distance * font->scale_y;
		unsigned saved = q5_gui_foreground();
		q5_text_foreground(q5_gui_background());
		int x = (int16_t)X, y = (int16_t)Y;
		q5_draw_fill(x, y + height, x + ch->size, y + distance);
		q5_text_foreground(saved);
	}
	q5_draw_mode(old);
	X += FONT->scale_x * ch->advance;
}
