#include "display_draw.h"
#include "lcd_bus.h"
#include "registers.h"

#define INK Q5_U16(Q5_INK)
#define MODE Q5_U8(Q5_DRAW_MODE)
#define LEFT ((int16_t)Q5_U16(Q5_CLIP))
#define TOP ((int16_t)Q5_U16(Q5_CLIP + 2))
#define RIGHT ((int16_t)Q5_U16(Q5_CLIP + 4))
#define BOTTOM ((int16_t)Q5_U16(Q5_CLIP + 6))

void q5_display_put(int x, int y, unsigned color) {
	q5_lcd_pixel(x, y, color);
}

unsigned q5_display_get(int x, int y) {
	return q5_lcd_read(x, y);
}

void q5_display_invert(int x, int y) {
	q5_display_put(x, y, 0xffff - q5_display_get(x, y));
}

// Lines use inclusive end coordinates. Stock restores a 319 by 239 window.
static void line(int x, int y, int end, int vertical) {
	int start = vertical ? y : x;
	unsigned length = (unsigned)end - start + 1;
	if (MODE & 1) {
		if (start <= end) {
			for (unsigned i = 0; i < length; ++i)
				q5_display_invert(vertical ? x : x + (int)i, vertical ? y + (int)i : y);
		}
		return;
	}
	q5_lcd_window(x, y, vertical ? 1 : length, vertical ? length : 1);
	q5_lcd_cursor(x, y);
	q5_lcd_begin();
	if (start <= end) {
		for (unsigned i = 0; i < length; ++i)
			q5_lcd_data(INK);
	}
	q5_lcd_window(0, 0, 319, 239);
}

void q5_display_hline(int x, int y, int end) {
	line(x, y, end, 0);
}

void q5_display_vline(int x, int y, int end) {
	line(x, y, end, 1);
}

void q5_display_fill(int x, int y, int right, int bottom) {
	unsigned width = (unsigned)right - x + 1;
	unsigned height = (unsigned)bottom - y + 1;
	q5_lcd_window(x, y, width, height);
	q5_lcd_cursor(x, y);
	q5_lcd_begin();
	if (x <= right && y <= bottom) {
		for (unsigned row = 0; row < height; ++row)
			for (unsigned col = 0; col < width; ++col)
				q5_lcd_data(INK);
	}
	q5_lcd_window(0, 0, 319, 239);
}

void q5_draw_pixel(int x, int y) {
	if (y < TOP || y > BOTTOM || x < LEFT || x > RIGHT)
		return;
	if (MODE & 1)
		q5_display_invert(x, y);
	else
		q5_display_put(x, y, INK);
}

static int clip(int *start, int *end, int low, int high) {
	if (*start < low)
		*start = low;
	if (*end > high)
		*end = high;
	return *start <= *end;
}

void q5_draw_hline(int x, int y, int end) {
	if (y >= TOP && y <= BOTTOM && clip(&x, &end, LEFT, RIGHT))
		q5_display_hline(x, y, end);
}

void q5_draw_vline(int x, int y, int end) {
	if (x >= LEFT && x <= RIGHT && clip(&y, &end, TOP, BOTTOM))
		q5_display_vline(x, y, end);
}

void q5_draw_fill(int x, int y, int right, int bottom) {
	if (clip(&x, &right, LEFT, RIGHT) && clip(&y, &bottom, TOP, BOTTOM))
		q5_display_fill(x, y, right, bottom);
}

void q5_display_bounds(int16_t *bounds) {
	bounds[0] = 0;
	bounds[1] = 0;
	bounds[2] = 319;
	bounds[3] = 239;
}

void q5_draw_reset_clip(void) {
	q5_display_bounds((int16_t *)Q5_CLIP);
}

uint8_t q5_draw_mode(uint8_t mode) {
	uint8_t old = MODE;
	if ((mode ^ old) & 4) {
		uint16_t background = Q5_U16(Q5_DRAW);
		Q5_U16(Q5_DRAW) = INK;
		INK = background;
	}
	MODE = mode;
	return old;
}

// The low byte of a GUI color is red. The high five bits of a pixel are red.
unsigned q5_color_pack(unsigned rgb) {
	return (rgb & 0xf8) << 8 | (rgb & 0xfc00) >> 5 | (rgb >> 19 & 31);
}

unsigned q5_color_mask(void) {
	return 0xffff;
}

unsigned q5_color_expand(unsigned pixel) {
	unsigned red = (pixel >> 11 & 31) * 255 / 31;
	unsigned green = (pixel >> 5 & 63) * 255 / 63;
	unsigned blue = (pixel & 31) * 255 / 31;
	return red | green << 8 | blue << 16;
}

// The driver table and the drawing API have distinct branch entries.
unsigned q5_display_pack(unsigned rgb) {
	return q5_color_pack(rgb);
}

unsigned q5_display_expand(unsigned pixel) {
	return q5_color_expand(pixel);
}

unsigned q5_display_mask(void) {
	return q5_color_mask();
}

unsigned q5_draw_pack(unsigned rgb) {
	return q5_display_pack(rgb);
}

unsigned q5_draw_expand(unsigned pixel) {
	return q5_display_expand(pixel);
}

void q5_draw_background(unsigned rgb) {
	if (Q5_U32(Q5_DRAW + 0x34) != rgb) {
		Q5_U32(Q5_DRAW + 0x34) = rgb;
		// 0x4f472 uses index -1 when the reverse flag is set.
		Q5_U16((MODE & 4) ? Q5_DRAW - 2 : Q5_DRAW) = q5_display_pack(rgb);
	}
}

void q5_draw_foreground(unsigned rgb) {
	if (Q5_U32(Q5_DRAW + 0x30) != rgb) {
		Q5_U32(Q5_DRAW + 0x30) = rgb;
		Q5_U16((MODE & 4) ? Q5_DRAW : Q5_INK) = q5_display_pack(rgb);
	}
}
