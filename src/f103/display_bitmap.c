#include "display_bitmap.h"
#include "display_draw.h"
#include "lcd_bus.h"
#include "registers.h"

typedef void (*BitmapTarget)(int, int, int, int, int, int, unsigned, int, const uint8_t *, const uint16_t *);

static unsigned index_at(const uint8_t *row, unsigned col, unsigned depth) {
	if (depth == 16)
		return row[2 * col] | row[2 * col + 1] << 8;
	unsigned bit = col * depth;
	return (row[bit / 8] >> (8 - depth - bit % 8)) & ((1u << depth) - 1);
}

// 0x5e838. At 0x5e86c the indexed cases use the incoming R6 in the row
// coordinate. Pass it explicitly so the C compiler can allocate registers freely.
void q5_display_bitmap(int x, int y, int width, int height, unsigned depth, int stride,
		const uint8_t *data, unsigned skip, const uint16_t *palette, int row_bias) {
	q5_lcd_window(x, y, width, height);
	q5_lcd_cursor(x, y);
	q5_lcd_begin();
	if (depth != 1 && depth != 2 && depth != 4 && depth != 8 && depth != 16)
		return;
	if (depth >= 8)
		skip = 0;
	for (int row = 0; row < height; ++row, data += stride) {
		unsigned mode = Q5_U8(Q5_DRAW_MODE) & 3;
		for (int i = 0; i < width; ++i) {
			unsigned col = i + skip;
			unsigned index = index_at(data, col, depth);
			if (depth == 1) {
				if (mode == 1 && index)
					q5_display_invert(x + col, y);
				else if (!(mode & 1))
					q5_lcd_data(palette[index]);
			} else if (depth == 16) {
				if (index || !(mode & 2))
					q5_lcd_data(palette ? palette[index] : index);
			} else if (!(mode & 1) && (index || !(mode & 2))) {
				q5_lcd_pixel(x + col, (unsigned)y + row_bias, palette ? palette[index] : index);
			}
		}
	}
}

static void scaled(int x, int y, int width, int height, int sx, int sy, unsigned depth,
		int stride, const uint8_t *data, const uint16_t *palette) {
	for (int row = 0; row < height; ++row, y += sy, data += stride) {
		int bottom = y + sy - 1;
		if (bottom < (int16_t)Q5_U16(Q5_CLIP + 2) || y > (int16_t)Q5_U16(Q5_CLIP + 6))
			continue;
		int left = x;
		unsigned bits = 0;
		const uint8_t *next = data;
		uint8_t packed = 0;
		for (int col = 0; col < width; ++col, left += sx) {
			// Only reload a byte when the count reaches exactly zero.
			if (!bits) {
				packed = *next++;
				bits = 8;
			}
			unsigned index = depth > 8 ? 0 : packed >> (8 - depth);
			packed = depth > 8 ? 0 : packed << depth;
			bits -= depth;
			if (index || !(Q5_U8(Q5_DRAW_MODE) & 2)) {
				uint16_t old = Q5_U16(Q5_INK);
				Q5_U16(Q5_INK) = palette ? palette[index] : index;
				q5_draw_fill(left, y, left + sx - 1, bottom);
				Q5_U16(Q5_INK) = old;
			}
		}
	}
}

// 0x4f1a4
void q5_draw_bitmap(int x, int y, int width, int height, int scale_x, int scale_y,
		unsigned depth, int stride, const uint8_t *data, const uint16_t *palette) {
	BitmapTarget *target = *(BitmapTarget *volatile *)0x2000ce4c;
	if (target) {
		(*target)(x, y, width, height, scale_x, scale_y, depth, stride, data, palette);
		return;
	}
	if ((scale_x | scale_y) != 1) {
		scaled(x, y, width, height, scale_x, scale_y, depth, stride, data, palette);
		return;
	}
	int top = (int16_t)Q5_U16(Q5_CLIP + 2);
	int bottom = (int16_t)Q5_U16(Q5_CLIP + 6);
	int right = (int16_t)Q5_U16(Q5_CLIP + 4);
	int left = (int16_t)Q5_U16(Q5_CLIP);
	if (y < top) {
		height -= top - y;
		if (height < 1)
			return;
		data += stride * (top - y);
		y = top;
	}
	if (y + height - 1 > bottom) {
		height = bottom - y + 1;
		if (height < 1)
			return;
	}
	if (x + width - 1 > right)
		width = right - x + 1;
	unsigned skip = 0;
	int bias = x;
	if (x < left) {
		skip = left - x;
		width -= skip;
		if (depth == 1 || depth == 2 || depth == 4) {
			unsigned per_byte = 8 / depth;
			data += skip / per_byte;
			bias = skip - skip % per_byte;
			x += bias;
			skip %= per_byte;
		} else if (depth == 8 || depth == 16) {
			data += skip * (depth / 8);
			x = left;
			skip = 0;
		}
	}
	if (width > 0)
		q5_display_bitmap(x, y, width, height, depth, stride, data, skip, palette, bias);
}
