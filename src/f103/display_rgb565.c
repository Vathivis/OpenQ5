#include "display_rgb565.h"
#include "display_bitmap.h"
#include "display_draw.h"
#include "display_proportional.h"

unsigned q5_layer_format(unsigned layer) {
	return layer ? 0 : 565;
}

int q5_layer_native(unsigned layer) {
	return layer == 0;
}

static unsigned select_pixel(const uint8_t *source, unsigned previous) {
	unsigned pixel = source[0] | source[1] << 8;
	if (pixel != previous)
		q5_draw_foreground(q5_color_expand(pixel));
	return pixel;
}

// 0x7281c and 0x4f0b4 share the return path of the conversion loop.
static void restore(unsigned foreground) {
	Q5_U32(Q5_DRAW + 0x30) = 0x0fffffff;
	Q5_U16((Q5_U8(Q5_DRAW_MODE) & 4) ? Q5_DRAW : Q5_INK) = foreground;
}

void q5_draw_rgb565(int x, int y, int width, int height, const uint8_t *pixels,
		uintptr_t palette, int scale_x, int scale_y) {
	(void)palette;
	unsigned foreground = q5_gui_foreground_pixel();
	unsigned last = foreground;
	unsigned format = q5_layer_format(Q5_U8(Q5_DRAW + 13));
	int native = q5_layer_native(Q5_U8(Q5_DRAW + 13));
	int stride = width * 2;
	int unscaled = (scale_x | scale_y) == 1;
	if (format == 565 && native && unscaled) {
		q5_draw_bitmap(x, y, width, height, 1, 1, 16, stride, pixels, 0);
		return;
	}

	int top = (int16_t)Q5_U16(Q5_CLIP + 2), bottom = (int16_t)Q5_U16(Q5_CLIP + 6);
	if (unscaled) {
		int right = (int16_t)Q5_U16(Q5_CLIP + 4), left = (int16_t)Q5_U16(Q5_CLIP);
		int x1 = x + width - 1, y1 = y + height - 1;
		unsigned offset = 0;
		if (y < top) {
			offset = (top - y) * (unsigned)stride;
			height -= top - y;
			y = top;
		}
		if (y1 > bottom)
			height -= y1 - bottom;
		if (height < 1)
			return;
		if (x1 > right)
			width -= x1 - right;
		if (x < left) {
			offset += 2u * (left - x);
			width -= left - x;
			x = left;
		}
		if (width < 1)
			return;

		for (int row = 0; row < height; ++row, offset += stride) {
			for (int col = 0; col < width; ++col) {
				last = select_pixel(pixels + offset + 2 * col, last);
				q5_display_put(x + col, y + row, Q5_U16(Q5_INK));
			}
		}
	} else {
		for (int row = 0; row < height; ++row, y += scale_y) {
			int end = y + scale_y - 1;
			if (end < top || y > bottom)
				continue;
			int left = x;
			for (int col = 0; col < width; ++col, left += scale_x) {
				last = select_pixel(pixels + row * stride + 2 * col, last);
				q5_draw_fill(left, y, left + scale_x - 1, end);
			}
		}
	}
	restore(foreground);
}
