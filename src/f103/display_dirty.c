#include "display_dirty.h"
#include "display_draw.h"
#include "display_windows.h"
#include "registers.h"
#include "runtime.h"

enum {
	TRANSPARENT = 1, VISIBLE = 2, DIRTY = 0x20, TRANSPARENT_MASK = 0x801,
	DIRTY_COUNT = 0x2000cc02, HEAD = 0x2000cc04, DESKTOP = 0x2000cc06,
	TRANSPARENT_COUNT = 0x2000cc20
};

static int valid(const int16_t *r) {
	return r[2] >= r[0] && r[3] >= r[1];
}

int q5_rect_intersect(int16_t *out, const int16_t *a, const int16_t *b) {
	for (int i = 0; i < 4; ++i) {
		int use_a = i < 2 ? a[i] > b[i] : a[i] < b[i];
		out[i] = use_a ? a[i] : b[i];
	}
	return valid(out);
}

void q5_rect_union(int16_t *out, const int16_t *a, const int16_t *b) {
	if (!out)
		return;
	if (!a || !b) {
		q5_copy_bytes(out, a ? a : b, 8);
		return;
	}
	for (int i = 0; i < 4; ++i) {
		int use_a = i < 2 ? a[i] < b[i] : a[i] > b[i];
		out[i] = use_a ? a[i] : b[i];
	}
}

int q5_draw_set_clip(const int16_t *rect) {
	int16_t bounds[4];
	q5_display_bounds(bounds);
	return q5_rect_intersect((int16_t *)Q5_CLIP, rect, bounds);
}

void q5_rect_shift(int16_t *rect, int x, int y) {
	if (rect) {
		rect[0] += (unsigned)x;
		rect[2] += (unsigned)x;
		rect[1] += (unsigned)y;
		rect[3] += (unsigned)y;
	}
}

void q5_rect_limit(int16_t *area, const int16_t *bounds) {
	q5_rect_intersect(area, area, bounds);
}

static void mark_window(Q5Window *window, const int16_t *area) {
	if (!(window->flags & VISIBLE) || (window->flags & TRANSPARENT_MASK) == TRANSPARENT)
		return;
	int16_t clipped[4];
	if (!valid(area) || !q5_rect_intersect(clipped, area, window->bounds))
		return;
	if (window->flags & DIRTY) {
		q5_rect_union(window->dirty, window->dirty, clipped);
	} else {
		q5_copy_bytes(window->dirty, clipped, 8);
		window->flags |= DIRTY;
		++Q5_U16(DIRTY_COUNT);
	}
}

void q5_window_invalidate_rect(int handle, const int16_t *rect) {
	if (!handle)
		return;
	Q5Window *target = q5_gui_object(handle);
	if (!(target->flags & VISIBLE))
		return;
	int16_t area[4];
	q5_copy_bytes(area, target->bounds, 8);
	if (rect) {
		int16_t local[4];
		q5_copy_bytes(local, rect, 8);
		q5_rect_shift(local, area[0], area[1]);
		q5_rect_limit(area, local);
	}
	int root = handle;
	for (;;) {
		Q5Window *window = q5_gui_object(root);
		if (!(window->flags & VISIBLE))
			return;
		q5_rect_limit(area, window->bounds);
		if (!window->parent)
			break;
		root = window->parent;
	}
	if (root != (int16_t)Q5_U16(DESKTOP))
		return;
	if ((target->flags & TRANSPARENT_MASK) == TRANSPARENT) {
		for (int h = (int16_t)Q5_U16(HEAD); h;) {
			Q5Window *window = q5_gui_object(h);
			mark_window(window, area);
			h = window->next;
		}
	} else {
		mark_window(target, area);
	}
}

void q5_window_invalidate(int handle) {
	q5_window_invalidate_rect(handle, 0);
}

void q5_window_transparent(int handle) {
	Q5Window *window = q5_gui_object(handle);
	if (window && !(window->flags & TRANSPARENT)) {
		window->flags |= TRANSPARENT;
		++Q5_U32(TRANSPARENT_COUNT);
		q5_window_invalidate(handle);
	}
}

void q5_window_opaque(int handle) {
	Q5Window *window = q5_gui_object(handle);
	if (window && window->flags & TRANSPARENT) {
		window->flags &= ~TRANSPARENT;
		--Q5_U32(TRANSPARENT_COUNT);
		q5_window_invalidate(handle);
	}
}

static void widget_flags(int handle, unsigned flags, int set) {
	if (!handle)
		return;
	uintptr_t object = (uintptr_t)q5_gui_object(handle);
	unsigned old = Q5_U16(object + 38);
	unsigned updated = set ? old | flags : old & ~flags;
	if (old != updated) {
		Q5_U16(object + 38) = updated;
		q5_window_invalidate(handle);
	}
}

void q5_widget_set_flags(int handle, unsigned flags) {
	widget_flags(handle, flags, 1);
}

void q5_widget_clear_flags(int handle, unsigned flags) {
	widget_flags(handle, flags, 0);
}
