#include "display_geometry.h"
#include "display_dirty.h"
#include "display_lifecycle.h"
#include "runtime.h"

enum { VISIBLE = 2, RIGHT = 0x80, BOTTOM = 0x100, LEFT = 0x200, TOP = 0x400 };

static void shift(Q5Window *window, int dx, int dy) {
	q5_rect_shift(window->bounds, dx, dy);
	q5_rect_shift(window->dirty, dx, dy);
	q5_window_shift_siblings(window->child, dx, dy);
}

void q5_window_shift_siblings(int handle, int dx, int dy) {
	while (handle) {
		Q5Window *window = q5_gui_object(handle);
		shift(window, dx, dy);
		q5_window_signal(handle, 3);
		handle = window->sibling;
	}
}

void q5_window_move(int handle, int dx, int dy) {
	if (!handle)
		return;
	Q5Window *window = q5_gui_object(handle);
	int16_t before[4];
	q5_copy_bytes(before, window->bounds, sizeof(before));
	shift(window, dx, dy);
	if (window->flags & VISIBLE) {
		q5_window_mark_all(window->bounds);
		q5_window_mark_all(before);
	}
	q5_window_signal(handle, 3);
}

void q5_window_resize(int handle, int dw, int dh) {
	if (!handle || (!dw && !dh))
		return;
	Q5Window *window = q5_gui_object(handle);
	int16_t before[4], after[4], area[4];
	q5_copy_bytes(before, window->bounds, sizeof(before));
	q5_copy_bytes(after, before, sizeof(after));
	if ((window->flags & (LEFT | RIGHT)) == RIGHT)
		after[0] -= (unsigned)dw;
	else
		after[2] += (unsigned)dw;
	if ((window->flags & (TOP | BOTTOM)) == BOTTOM)
		after[1] -= (unsigned)dh;
	else
		after[3] += (unsigned)dh;
	q5_rect_union(area, before, after);
	q5_copy_bytes(window->bounds, after, sizeof(after));
	q5_window_mark_all(area);
	q5_window_arrange(window, after[0] - before[0], after[1] - before[1],
		after[2] - before[2], after[3] - before[3]);
	q5_rect_limit(window->dirty, window->bounds);
	q5_window_signal(handle, 5);
}

// A single anchor moves both edges by the same amount. With two anchors,
// the child follows each edge of its parent independently.
static void axis(int a, int b, int near, int far, int flags, int low, int high,
		int *move, int *resize) {
	int16_t start = a + (unsigned)(((flags & (low | high)) == high) ? far : near);
	int16_t end = b + (unsigned)((flags & high) ? far : near);
	*move = start - a;
	*resize = (end - start) - (b - a);
}

void q5_window_arrange(Q5Window *parent, int left, int top, int right, int bottom) {
	for (int handle = parent->child; handle;) {
		Q5Window *child = q5_gui_object(handle);
		const int16_t *r = child->bounds;
		int dx, dy, dw, dh;
		axis(r[0], r[2], left, right, child->flags, LEFT, RIGHT, &dx, &dw);
		axis(r[1], r[3], top, bottom, child->flags, TOP, BOTTOM, &dy, &dh);
		if (dx || dy)
			q5_window_move(handle, dx, dy);
		if (dw || dh)
			q5_window_resize(handle, dw, dh);
		handle = child->sibling;
	}
}
