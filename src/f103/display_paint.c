#include "display_paint.h"
#include "display_menu.h"
#include "display_lifecycle.h"
#include "display_choices.h"
#include "display_visible.h"
#include "display_dirty.h"
#include "display_draw.h"
#include "runtime.h"

enum { TRANSPARENT = 1, VISIBLE = 2, DIRTY = 32, DIRECT = 0x1000 };
#define SELECTED Q5_HANDLE(Q5_DRAW + 60)
#define X Q5_I32(Q5_DRAW + 64)
#define Y Q5_I32(Q5_DRAW + 68)
#define PAINTING Q5_U8(Q5_GUI + 25)
#define OVERLAY Q5_U16(Q5_GUI + 42)
#define NEXT_WINDOW Q5_U16(Q5_GUI + 44)

static Q5Window *window(int handle) {
	return q5_gui_object(handle);
}

uint8_t q5_pen_size(uint8_t size) {
	uint8_t old = Q5_U8(Q5_DRAW + 20);
	Q5_U8(Q5_DRAW + 20) = size;
	return old;
}

int q5_text_align(int alignment) {
	int old = (int16_t)Q5_U16(Q5_DRAW + 44);
	Q5_U16(Q5_DRAW + 44) = alignment;
	return old;
}

int q5_text_mode(int mode) {
	int old = (int16_t)Q5_U16(Q5_DRAW + 42);
	Q5_U16(Q5_DRAW + 42) = mode;
	return old;
}

uint8_t q5_gui_draw_mode(uint8_t mode) {
	return q5_draw_mode(mode);
}

uint8_t q5_paint_defaults(void) {
	q5_text_background(0);
	q5_text_foreground(0xffffff);
	q5_pen_size(1);
	q5_text_align(0);
	q5_text_mode(0);
	q5_gui_draw_mode(0);
	q5_font_select(Q5_RESOURCE(0x705d0));
	uint8_t saved = Q5_U8(Q5_DRAW + 22);
	Q5_U8(Q5_DRAW + 22) = 0;
	return saved;
}

void q5_draw_save(void *state) {
	q5_copy_aligned(state, (const void *)Q5_DRAW, 72);
}

void q5_draw_restore(const void *state) {
	q5_copy_aligned((void *)Q5_DRAW, state, 72);
}

void q5_desktop_event(Q5Message *message) {
	if (message->id == 14) {
		const int *key = (const int *)message->data;
		if (key[1] == 1 && !Q5_I32(0x2000cdb8))
			Q5_I32(0x2000cdb8) = key[0];
		return;
	}
	if (message->id == 15 && Q5_U32(Q5_GUI + 52) != 0x0fffffff) {
		q5_text_background(Q5_U32(Q5_GUI + 52));
		q5_display_clear();
	}
	q5_window_default(message);
}

static void send_paint(int h, Q5Window *w) {
	Q5Message msg = {.id = 15, .data = (uintptr_t)w->dirty};
	q5_paint_defaults();
	Q5_U32(Q5_DRAW + 56) = 0;
	q5_window_send(h, &msg);
}

static void paint(int h, Q5Window *w) {
	if (!w->callback || !(w->flags & VISIBLE))
		return;
	++PAINTING;
	if (w->flags & DIRECT)
		send_paint(h, w);
	else if (q5_visible_first(w->dirty)) {
		do {
			send_paint(h, w);
		} while (q5_visible_next());
	}
	--PAINTING;
}

// An overlay keeps the selected window as the source of the dirty area.
// Only the coordinate origin changes while the overlay receives message 15.
static int paint_overlay(int h, Q5Window *w) {
	Q5Window *source = window(SELECTED);
	if (!q5_rect_overlaps(source->dirty, w->bounds))
		return 0;
	int x = X, y = Y;
	q5_rect_intersect(w->dirty, w->bounds, source->dirty);
	OVERLAY = h;
	X = w->bounds[0];
	Y = w->bounds[1];
	paint(h, w);
	OVERLAY = 0;
	X = x;
	Y = y;
	return 1;
}

void q5_paint_children(Q5Window *parent) {
	if (!(parent->flags & VISIBLE))
		return;
	for (int h = parent->child; h; h = window(h)->sibling) {
		Q5Window *child = window(h);
		if ((child->flags & 3) != (TRANSPARENT | VISIBLE) ||
				!q5_rect_overlaps(child->bounds, parent->dirty))
			continue;
		int16_t saved[4];
		q5_copy_bytes(saved, parent->dirty, 8);
		if (paint_overlay(h, child))
			q5_paint_children(child);
		q5_copy_bytes(parent->dirty, saved, 8);
	}
}

void q5_paint_window(const Q5Paint *job) {
	Q5Window *w = job->window;
	if ((w->flags & 0x801) != TRANSPARENT)
		paint(job->handle, w);
	if (!Q5_U32(Q5_TRANSPARENT))
		return;
	q5_paint_children(w);
	// Also visit children of opaque siblings above each ancestor.
	while (w->parent) {
		int parent = w->parent;
		for (int h = w->sibling; h; h = window(h)->sibling) {
			Q5Window *other = window(h);
			if ((other->flags & 3) == (TRANSPARENT | VISIBLE))
				paint_overlay(h, other);
			q5_paint_children(other);
		}
		w = window(parent);
	}
}

static int on_desktop(int h, int16_t *area) {
	int root;
	do {
		root = h;
		Q5Window *ancestor = window(h);
		if (!(ancestor->flags & VISIBLE))
			return 0;
		q5_rect_limit(area, ancestor->bounds);
		h = ancestor->parent;
	} while (h);
	return root == Q5_HANDLE(Q5_DESKTOP);
}

void q5_paint_pending(void) {
	int h = (int16_t)NEXT_WINDOW;
	if (!h)
		h = Q5_HANDLE(Q5_WINDOW_HEAD);
	uint32_t saved[18];
	q5_draw_save(saved);
	int painted = 0;
	while (h && !painted) {
		Q5Window *w = window(h);
		if (w->flags & DIRTY) {
			if (w->callback && on_desktop(h, w->dirty)) {
				Q5_U16(Q5_DRAW + 60) = h;
				q5_draw_reset_clip();
				X = w->bounds[0];
				Y = w->bounds[1];
				Q5Paint job = {h, w, w->dirty};
				q5_paint_window(&job);
				painted = 1;
			}
			w->flags &= ~DIRTY;
			if (w->flags & 0x2000)
				w->flags |= 4;
			--Q5_U16(Q5_PENDING);
		}
		h = w->next;
	}
	NEXT_WINDOW = h;
	q5_draw_restore(saved);
}
