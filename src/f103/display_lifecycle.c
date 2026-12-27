#include "display_lifecycle.h"
#include "display_menu.h"
#include "display_storage.h"
#include "display_dirty.h"
#include "display_draw.h"
#include "runtime.h"

static Q5Window *window(int handle) {
	return q5_gui_object(handle);
}

void q5_window_mark(int handle, const int16_t *area) {
	Q5Window *w = window(handle);
	if (!(w->flags & 2) || (w->flags & 0x801) == 1)
		return;
	int16_t clipped[4];
	if (!q5_rect_intersect(clipped, area, w->bounds))
		return;
	if (w->flags & 32) {
		q5_rect_union(w->dirty, w->dirty, clipped);
	} else {
		q5_copy_bytes(w->dirty, clipped, 8);
		w->flags |= 32;
		++Q5_U16(Q5_PENDING);
	}
}

void q5_window_mark_all(const int16_t *area) {
	for (int h = Q5_HANDLE(Q5_WINDOW_HEAD); h; h = window(h)->next)
		q5_window_mark(h, area);
}

int q5_window_previous_sibling(int handle) {
	int h = q5_window_first_sibling(handle);
	if (h == handle)
		return 0;
	while (h && window(h)->sibling != handle)
		h = window(h)->sibling;
	return h;
}

void q5_window_to_back(int handle) {
	int previous = q5_window_previous_sibling(handle);
	if (previous) {
		Q5Window *w = window(handle), *parent = window(w->parent);
		window(previous)->sibling = w->sibling;
		w->sibling = parent->child;
		parent->child = handle;
		q5_window_mark_all(w->bounds);
	}
}

void q5_window_notify(int handle, unsigned action) {
	Q5Message message = {.id = 38, .data = action};
	q5_window_send_parent(handle, &message);
}

static void select_window(int handle) {
	Q5_U16(Q5_DRAW + 60) = handle;
	Q5Window *w = window(handle);
	q5_draw_reset_clip();
	Q5_I32(Q5_DRAW + 64) = w->bounds[0];
	Q5_I32(Q5_DRAW + 68) = w->bounds[1];
}

// Children with flag 8 stay above ordinary children. The global list has
// a separate order and inserts each new item immediately after its head.
void q5_window_link_child(int handle, int parent) {
	if (!parent)
		return;
	Q5Window *w = window(handle);
	w->parent = parent;
	int16_t *slot = &window(parent)->child;
	while (*slot) {
		Q5Window *other = window(*slot);
		if (!(w->flags & 8) && (other->flags & 8))
			break;
		slot = &other->sibling;
	}
	w->sibling = *slot;
	*slot = handle;
}

int q5_window_new(int x, int y, int width, int height, int parent, unsigned flags, uintptr_t callback, int extra) {
	flags |= Q5_U16(Q5_DEFAULT_FLAGS);
	parent = (int16_t)parent;
	if (!parent && Q5_U16(Q5_WINDOWS))
		parent = Q5_HANDLE(Q5_DESKTOP);
	if (parent == -1)
		parent = 0;
	if (parent) {
		Q5Window *p = window(parent);
		x = (unsigned)x + p->bounds[0];
		y = (unsigned)y + p->bounds[1];
		if (!width)
			width = p->bounds[2] - p->bounds[0] + 1;
		if (!height)
			height = p->bounds[3] - p->bounds[1] + 1;
	}
	int h = q5_gui_calloc((int16_t)(32u + extra));
	if (!h)
		return 0;
	++Q5_U16(Q5_WINDOWS);
	Q5Window *w = window(h);
	w->bounds[0] = x;
	w->bounds[1] = y;
	w->bounds[2] = (unsigned)x + width - 1;
	w->bounds[3] = (unsigned)y + height - 1;
	w->callback = (void (*)(Q5Message *))callback;
	w->flags |= flags & 0x3f8f;
	int head = Q5_HANDLE(Q5_WINDOW_HEAD);
	if (head) {
		w->next = window(head)->next;
		window(head)->next = h;
	} else {
		Q5_U16(Q5_WINDOW_HEAD) = h;
	}
	if (parent)
		q5_window_link_child(h, parent);
	if (flags & 32)
		select_window(h);
	if (flags & 1)
		++Q5_U32(Q5_TRANSPARENT);
	if (flags & 64)
		q5_window_to_back(h);
	if (flags & 2)
		q5_window_invalidate(h);
	q5_window_signal(h, 1);
	return h;
}

int q5_window_create(int x, int y, int width, int height, unsigned flags, uintptr_t callback, int extra) {
	return q5_window_new(x, y, width, height, 0, flags, callback, extra);
}

void q5_window_unlink_child(int handle) {
	Q5Window *w = window(handle);
	if (!w->parent)
		return;
	int16_t *slot = &window(w->parent)->child;
	while (*slot && *slot != handle)
		slot = &window(*slot)->sibling;
	if (*slot)
		*slot = w->sibling;
}

static void clear_references(int handle) {
	Q5_U16(Q5_GUI + 44) = 0;
	if (Q5_HANDLE(Q5_FOCUS) == handle)
		Q5_U16(Q5_FOCUS) = 0;
	if (Q5_HANDLE(Q5_CAPTURE) == handle)
		Q5_U16(Q5_CAPTURE) = 0;
	for (Q5Watch *w = (Q5Watch *)Q5_U32(Q5_WATCHES); w; w = w->next)
		if (w->handle == handle)
			w->handle = 0;
}

void q5_window_delete(int handle) {
	if (!handle || !q5_window_listed(handle))
		return;
	Q5Window *w = window(handle);
	clear_references(handle);
	q5_window_notify(handle, 7);
	for (int child = w->child; child;) {
		int next = window(child)->sibling;
		q5_window_delete(child);
		child = next;
	}
	q5_window_signal(handle, 11);
	Q5Window *current = window(handle);
	if (current->parent) {
		q5_window_unlink_child(handle);
		q5_window_mark_all(current->bounds);
		current->parent = 0;
	}
	// The desktop remains at the head. Search for a predecessor only.
	for (int h = Q5_HANDLE(Q5_WINDOW_HEAD); h; h = window(h)->next) {
		if (window(h)->next == handle) {
			window(h)->next = current->next;
			break;
		}
	}
	if (w->flags & 1)
		--Q5_U32(Q5_TRANSPARENT);
	if (w->flags & 32)
		--Q5_U16(Q5_PENDING);
	--Q5_U16(Q5_WINDOWS);
	q5_gui_free(handle);
	select_window(Q5_HANDLE(Q5_WINDOW_HEAD));
}

void q5_window_default(Q5Message *message) {
	int h = message->target;
	switch (message->id) {
	case 14:
		q5_window_send_parent(h, message);
		return;
	case 20: {
		int16_t *rect = (int16_t *)message->data;
		Q5Window *w = window(h);
		rect[0] = rect[1] = 0;
		rect[2] = w->bounds[2] - w->bounds[0];
		rect[3] = w->bounds[3] - w->bounds[1];
		break;
	}
	case 23:
		message->data = h;
		return;
	case 34:
		message->data = 0x0fffffff;
		return;
	case 40:
		q5_window_invalidate(h);
		return;
	}
	message->data = 0;
}
