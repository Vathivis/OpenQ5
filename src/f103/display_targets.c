#include "display_targets.h"
#include "display_draw.h"
#include "display_text_io.h"
#include "registers.h"

#define ORIGIN_X Q5_U32(Q5_DRAW + 0x40)
#define ORIGIN_Y Q5_U32(Q5_DRAW + 0x44)

void q5_gui_hline(int y, int x0, int x1) {
	unsigned left = ORIGIN_X, top = ORIGIN_Y;
	x0 += left;
	x1 += left;
	y += top;
	int16_t bounds[4] = {x0, y, x1, y};
	if (q5_visible_first(bounds)) {
		do {
			q5_draw_hline(x0, y, x1);
		} while (q5_visible_next());
	}
}

void q5_gui_vline(int x, int y0, int y1) {
	unsigned left = ORIGIN_X, top = ORIGIN_Y;
	x += left;
	y0 += top;
	y1 += top;
	int16_t bounds[4] = {x, y0, x, y1};
	if (q5_visible_first(bounds)) {
		do {
			q5_draw_vline(x, y0, y1);
		} while (q5_visible_next());
	}
}

// Stock traces one octant. It rounds the cutoff and squared radius separately.
static int octant(int radius) {
	return (int)(707u * radius) / 1000 + 1;
}

static int squared(int radius, int step) {
	return (unsigned)radius * radius + (unsigned)step * step;
}

void q5_draw_disc(int x, int y, int radius) {
	unsigned cx = x, cy = y;
	int edge = octant(radius);
	int limit = squared(radius, 0) + (unsigned)(radius / 2);
	int width = radius;
	q5_draw_hline(cx - width, cy, cx + width);
	for (int row = 1; row <= edge; ++row) {
		if (squared(width, row) > limit) {
			if (width > edge) {
				q5_draw_hline(cx - (row - 1), cy + width, cx + (row - 1));
				q5_draw_hline(cx - (row - 1), cy - width, cx + (row - 1));
			}
			--width;
		}
		q5_draw_hline(cx - width, cy + row, cx + width);
		q5_draw_hline(cx - width, cy - row, cx + width);
	}
}

void q5_gui_point(int x, int y) {
	x += ORIGIN_X;
	y += ORIGIN_Y;
	if (q5_visible_first(0)) {
		do {
			int pen = Q5_U8(Q5_DRAW + 0x14);
			if (pen == 1)
				q5_draw_pixel(x, y);
			else
				q5_draw_disc(x, y, (pen - 1) / 2);
		} while (q5_visible_next());
	}
}

static void reflect(unsigned x, unsigned y, int step, int radius) {
	q5_draw_pixel(x + step, y + radius);
	q5_draw_pixel(x - step, y + radius);
	q5_draw_pixel(x + radius, y + step);
	q5_draw_pixel(x + radius, y - step);
	if (radius) {
		q5_draw_pixel(x + step, y - radius);
		q5_draw_pixel(x - step, y - radius);
		q5_draw_pixel(x - radius, y + step);
		q5_draw_pixel(x - radius, y - step);
	}
}

void q5_gui_circle(int x, int y, int radius) {
	unsigned cx = ORIGIN_X + x, cy = ORIGIN_Y + y;
	int16_t bounds[4] = {cx - radius, cy - radius, cx + radius, cy + radius};
	if (!q5_visible_first(bounds))
		return;
	do {
		int edge = octant(radius);
		int limit = squared(radius, 0) + (unsigned)(radius / 2);
		int width = radius;
		q5_draw_pixel(cx + radius, cy);
		q5_draw_pixel(cx - radius, cy);
		q5_draw_pixel(cx, cy + radius);
		q5_draw_pixel(cx, cy - radius);
		for (int i = 1; i <= edge; ++i) {
			if (squared(width, i) > limit) {
				// The outline emits both sides of a change in width.
				reflect(cx, cy, i, width);
				--width;
			}
			reflect(cx, cy, i, width);
		}
	} while (q5_visible_next());
}
