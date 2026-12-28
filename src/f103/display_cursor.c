#include "display_cursor.h"
#include "display_draw.h"
#include "display_menu.h"

enum {
	CURSOR = 0x2000ccbc, CLIP = CURSOR + 8, VISIBLE = CURSOR + 0x11,
	BUFFER = CURSOR + 0x14, SHAPE = CURSOR + 0x18, X = CURSOR + 0x1c,
	Y = CURSOR + 0x20, COLORS = CURSOR + 0x24, DRIVER = 0x200028a4
};

unsigned q5_image_pixel(uintptr_t image, unsigned x, unsigned y) {
	unsigned depth = Q5_U16(image + 6);
	if (depth != 1 && depth != 2 && depth != 4 && depth != 8 && depth != 16)
		return 0;
	uintptr_t row = Q5_U32(image + 8) + y * Q5_U16(image + 4);
	if (depth == 16)
		return Q5_U8(row + x * 2) | Q5_U8(row + x * 2 + 1) << 8;
	unsigned bit = x * depth;
	return Q5_U8(row + bit / 8) >> (8 - depth - (bit & 7)) & ((1u << depth) - 1);
}

static int on_screen(int x, int y) {
	return y >= (int16_t)Q5_U16(CLIP + 2) && y <= (int16_t)Q5_U16(CLIP + 6) &&
		x >= (int16_t)Q5_U16(CLIP) && x <= (int16_t)Q5_U16(CLIP + 4);
}

static unsigned color(unsigned index) {
	if (index < 4)
		return Q5_U16(COLORS + index * 2);
	uintptr_t image = Q5_U32(Q5_U32(SHAPE));
	uintptr_t palette = Q5_U32(image + 12);
	return q5_draw_pack(Q5_U32(Q5_U32(palette + 8) + index * 4));
}

typedef void (*Put)(int x, int y, unsigned pixel);

static void put(int x, int y, uint16_t pixel) {
	if (!on_screen(x, y))
		return;
	uintptr_t table = Q5_U32(DRIVER);
	// The panel table at 0x72ec0 has display_put in slot nine.
	uintptr_t method = table == Q5_RESOURCE(0x72ec0) ? Q5_CALLBACK(0x5e69c) : Q5_U32(table + 0x24);
	if (method == Q5_CALLBACK(0x5e69c))
		q5_display_put(x, y, pixel);
	else
		((Put)method)(x, y, pixel);
}

static int inside(int x, int y, int width, int height) {
	return x >= 0 && x < width && y >= 0 && y < height;
}

static void move_visible(int handle, int dx, int dy) {
	uintptr_t image = Q5_U32(Q5_U32(SHAPE));
	uint16_t *saved = q5_gui_object(handle);
	int width = Q5_U16(image), height = Q5_U16(image + 2);
	int xstep = dx > 0 ? 1 : -1, ystep = dy > 0 ? 1 : -1;

	// Traverse toward the displacement. An overlapping destination can still
	// read its old background from the part of the buffer ahead of this pixel.
	for (int j = dy > 0 ? 0 : height - 1; j >= 0 && j < height; j += ystep) {
		for (int i = dx > 0 ? 0 : width - 1; i >= 0 && i < width; i += xstep) {
			uint16_t *slot = saved + (unsigned)j * width + i;
			unsigned index = q5_image_pixel(image, i, j);
			int old_x = i - (unsigned)dx, old_y = j - (unsigned)dy;
			int new_x = i + (unsigned)dx, new_y = j + (unsigned)dy;
			int left = (int16_t)Q5_U16(CURSOR), top = (int16_t)Q5_U16(CURSOR + 2);
			if (index && (!inside(old_x, old_y, width, height) || !q5_image_pixel(image, old_x, old_y)))
				put(left + i, top + j, *slot);

			int x = left + (unsigned)new_x, y = top + (unsigned)new_y;
			if (inside(new_x, new_y, width, height))
				*slot = saved[(unsigned)new_y * width + new_x];
			else
				*slot = on_screen(x, y) ? q5_display_get(x, y) : 0;
			if (index)
				put(x, y, color(index));
		}
	}
}

void q5_cursor_move(int x, int y) {
	int handle = Q5_HANDLE(BUFFER);
	if (!handle)
		return;
	int dx = x - Q5_U32(X), dy = y - Q5_U32(Y);
	if (!dx && !dy)
		return;
	if (Q5_U8(VISIBLE))
		move_visible(handle, dx, dy);
	Q5_I32(X) = x;
	Q5_I32(Y) = y;
	uintptr_t shape = Q5_U32(SHAPE);
	if (shape) {
		unsigned left = x - Q5_U32(shape + 4), top = y - Q5_U32(shape + 8);
		uintptr_t image = Q5_U32(shape);
		Q5_U16(CURSOR) = left;
		Q5_U16(CURSOR + 2) = top;
		Q5_U16(CURSOR + 4) = left + Q5_U16(image) - 1;
		Q5_U16(CURSOR + 6) = top + Q5_U16(image + 2) - 1;
	}
}
