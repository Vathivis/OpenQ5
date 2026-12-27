#include "display_visible.h"
#include "display_lifecycle.h"
#include "display_dirty.h"
#include "display_draw.h"
#include "display_menu.h"
#include "runtime.h"

#define CURRENT Q5_HANDLE(Q5_DRAW + 60)
#define LOCAL_CLIP ((const int16_t *)Q5_U32(Q5_DRAW + 56))
#define REQUEST ((int16_t *)Q5_GUI)
#define REGION ((int16_t *)(Q5_GUI + 8))
#define PASS Q5_I32(Q5_GUI + 16)
#define NESTING Q5_I32(Q5_GUI + 20)
#define ENABLED Q5_U8(Q5_GUI + 24)
#define PAINTING Q5_U8(Q5_GUI + 25)
#define HIDDEN Q5_U8(Q5_GUI + 27)
#define OVERLAY Q5_HANDLE(Q5_GUI + 42)

static Q5Window *window(int handle) {
	return q5_gui_object(handle);
}

void q5_window_offset(const int16_t *bounds, int16_t *area) {
	q5_rect_shift(area, bounds[0], bounds[1]);
}

static void limit_local(int16_t *area) {
	if (LOCAL_CLIP) {
		int16_t local[4];
		q5_copy_bytes(local, LOCAL_CLIP, 8);
		q5_window_offset(window(OVERLAY ? OVERLAY : CURRENT)->bounds, local);
		q5_rect_limit(area, local);
	}
}

int q5_visible_clip(void) {
	int16_t clip[4];
	if (ENABLED) {
		q5_copy_bytes(clip, REGION, 8);
	} else {
		q5_copy_bytes(clip, window(CURRENT)->bounds, 8);
		for (int h = OVERLAY; h; h = window(h)->parent) {
			Q5Window *w = window(h);
			if (!(w->flags & 2))
				break;
			q5_rect_limit(clip, w->bounds);
		}
	}
	limit_local(clip);
	return q5_draw_set_clip(clip);
}

enum Scan { BOTTOM, LEFT, RIGHT };

// The three passes choose a horizontal band, skip covered pixels on its
// left edge, then stop the visible run just before the next opaque window.
static int scan(int handle, int16_t *area, const int16_t *parent, enum Scan edge) {
	int changed = 0;
	for (int h = handle; h; h = window(h)->sibling) {
		Q5Window *w = window(h);
		if (!(w->flags & 2))
			continue;
		int16_t clip[4];
		if (parent)
			q5_rect_intersect(clip, w->bounds, parent);
		else
			q5_copy_bytes(clip, w->bounds, 8);
		if (!q5_rect_overlaps(area, clip))
			continue;
		if (w->flags & 1) {
			for (int c = w->child; c; c = window(c)->sibling)
				changed |= scan(c, area, clip, edge);
		} else if (edge == BOTTOM) {
			int end = area[1] < w->bounds[1] ? clip[1] - 1 : clip[3];
			if (end < area[3])
				area[3] = end;
		} else if (edge == LEFT) {
			area[0] = clip[2] + 1;
			changed = 1;
		} else {
			area[2] = clip[0] - 1;
		}
	}
	return changed;
}

void q5_visible_limit_bottom(int handle, int16_t *area, const int16_t *parent) {
	scan(handle, area, parent, BOTTOM);
}

int q5_visible_skip_left(int handle, int16_t *area, const int16_t *parent) {
	return scan(handle, area, parent, LEFT);
}

void q5_visible_limit_right(int handle, int16_t *area, const int16_t *parent) {
	scan(handle, area, parent, RIGHT);
}

static int obscured(int16_t *area, enum Scan edge) {
	for (int h = CURRENT; h; h = window(h)->parent) {
		if (scan(window(h)->sibling, area, 0, edge))
			return 1;
	}
	return scan(window(CURRENT)->child, area, 0, edge);
}

int q5_visible_region(void) {
	int16_t area[4];
	q5_copy_bytes(area, REGION, 8);
	if (!PASS) {
		area[0] = REQUEST[0];
		area[1] = REQUEST[1];
	} else {
		area[0] = REGION[2] + 1;
		if (area[0] > REQUEST[2]) {
			area[0] = REQUEST[0];
			area[1] = REGION[3] + 1;
		}
	}
	while (area[1] <= REQUEST[3]) {
		if (area[0] == REQUEST[0]) {
			area[3] = REQUEST[3];
			area[2] = REQUEST[2];
			obscured(area, BOTTOM);
		}
		do {
			area[2] = area[0];
		} while (obscured(area, LEFT));
		area[2] = REQUEST[2];
		if (area[0] <= area[2]) {
			obscured(area, RIGHT);
			if (PASS >= 201)
				return 0;
			q5_copy_bytes(REGION, area, 8);
			return 1;
		}
		q5_copy_bytes(REGION, area, 8);
		area[0] = REQUEST[0];
		area[1] = REGION[3] + 1;
	}
	return 0;
}

int q5_visible_next(void) {
	if (!ENABLED)
		return 0;
	if (NESTING < 2) {
		if (HIDDEN) {
			HIDDEN = 0;
			((void (*)(void))Q5_U32(0x2000ce54))();
		}
		++PASS;
		if (q5_visible_region()) {
			q5_visible_clip();
			uintptr_t hide = Q5_U32(0x2000ce50);
			if (hide)
				HIDDEN = ((int (*)(const int16_t *))hide)(REGION);
			return 1;
		}
	}
	--NESTING;
	return 0;
}

static int ancestors(int handle, int16_t *area) {
	int top;
	do {
		top = handle;
		Q5Window *w = window(handle);
		if (!(w->flags & 2))
			return 0;
		q5_rect_limit(area, w->bounds);
		handle = w->parent;
	} while (handle);
	return top == Q5_HANDLE(Q5_DESKTOP);
}

int q5_visible_first(const int16_t *bounds) {
	if (!ENABLED) {
		q5_visible_clip();
		return 1;
	}
	if (++NESTING >= 2)
		return 1;
	Q5Window *w = window(CURRENT);
	PASS = -1;
	int16_t area[4];
	q5_copy_bytes(area, PAINTING ? w->dirty : w->bounds, 8);
	if (bounds)
		q5_rect_limit(area, bounds);
	limit_local(area);
	if ((OVERLAY && !ancestors(OVERLAY, area)) || !ancestors(CURRENT, area)) {
		--NESTING;
		return 0;
	}
	q5_copy_bytes(REQUEST, area, 8);
	return q5_visible_next();
}
