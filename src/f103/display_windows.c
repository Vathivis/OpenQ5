#include "display_windows.h"
#include "display_callbacks.h"
#include "display_windows_io.h"
#include "display_pointer.h"
#include "registers.h"

#define ROOT ((int16_t)Q5_U16(0x2000cc04))
#define CAPTURE Q5_U16(0x2000cc0a)
#define MODAL ((int16_t)Q5_U16(0x2000cdc0))
#define PRESSED Q5_U16(0x2000cdc8)
#define WATCHES (*(Q5Watch **)0x2000cc14)
#define PREVIOUS ((Q5Pointer *)0x2000ce14)

void *q5_gui_object(int handle) {
	if (!handle)
		return 0;
	int offset = (int16_t)Q5_U16(0x200068cc + handle * 6);
	return (void *)(0x20006d5cu + offset);
}

static Q5Window *window(int handle) {
	return q5_gui_object(handle);
}

int q5_window_parent(int handle) {
	return handle ? window(handle)->parent : 0;
}

int q5_window_first_sibling(int handle) {
	int parent = q5_window_parent(handle);
	return parent ? window(parent)->child : 0;
}

int q5_window_listed(int handle) {
	for (int item = ROOT; item; item = window(item)->next)
		if (item == handle)
			return 1;
	return 0;
}

int q5_window_valid(int handle) {
	return q5_window_listed(handle);
}

int q5_window_find(int handle, int stop, int x, int y) {
	Q5Window *item = window(handle);
	if (!(item->flags & 2) || x < item->bounds[0] || x > item->bounds[2] ||
			y < item->bounds[1] || y > item->bounds[3])
		return 0;
	int found = handle;
	for (int child = item->child; child && child != stop; child = window(child)->sibling) {
		int hit = q5_window_find(child, stop, x, y);
		if (hit)
			found = hit;
	}
	return found;
}

int q5_window_at(int x, int y) {
	return q5_window_find(ROOT, 0, x, y);
}

int q5_window_descendant(int handle, int ancestor) {
	if (ancestor) {
		while (handle) {
			handle = q5_window_parent(handle);
			if (ancestor == handle)
				return 1;
		}
	}
	return 0;
}

int q5_window_enabled(int handle) {
	return !(window(handle)->flags & 16);
}

void q5_window_send(int handle, Q5Message *message) {
	if (handle && window(handle)->callback) {
		message->target = handle;
		display_callback(window(handle)->callback, message);
	}
}

void q5_window_signal(int handle, int id) {
	Q5Message message = {.id = id};
	q5_window_send(handle, &message);
}

void q5_window_send_parent(int handle, Q5Message *message) {
	if (message) {
		int parent = q5_window_parent(handle);
		if (parent) {
			message->source = handle;
			q5_window_send(parent, message);
		}
	}
}

void q5_window_watch(Q5Watch *watch) {
	watch->next = WATCHES;
	WATCHES = watch;
}

void q5_window_unwatch(Q5Watch *watch) {
	Q5Watch **link = &WATCHES;
	while (*link) {
		if (*link == watch) {
			*link = watch->next;
			return;
		}
		link = &(*link)->next;
	}
}

void q5_window_deliver(int handle, Q5Message *message) {
	Q5Window *item = window(handle);
	message->target = handle;
	if (item->callback)
		display_callback(item->callback, message);
	else
		q5_window_default(message);
}

void q5_window_input(int handle, Q5Message *message) {
	if (q5_window_enabled(handle))
		q5_window_deliver(handle, message);
}

void q5_window_release(void) {
	int handle = (int16_t)CAPTURE;
	if (handle) {
		q5_window_signal(handle, 0x18);
		CAPTURE = 0;
	}
}

static void relative(Q5Pointer *point, int handle) {
	Q5Window *item = window(handle);
	point->x -= item->bounds[0];
	point->y -= item->bounds[1];
}

// Deliver the local pointer, then notify each parent while the handle is valid.
static void send_pointer(int handle, Q5Pointer *point) {
	if (point)
		relative(point, handle);
	Q5Message local = {.id = 12, .data = (uintptr_t)point};
	Q5Message copy = local;
	q5_window_input(handle, &copy);
	Q5Message notify = {.id = 13, .source = handle, .data = (uintptr_t)&local};
	while (q5_window_valid(handle)) {
		handle = q5_window_parent(handle);
		if (handle)
			q5_window_input(handle, &notify);
	}
}

int q5_pointer_dispatch(void) {
	Q5Pointer current;
	q5_touch_load(&current);
	Q5Watch watch = {0};
	q5_window_watch(&watch);
	int sent = 0;
	if (PREVIOUS->x != current.x || PREVIOUS->y != current.y || PREVIOUS->pressed != current.pressed) {
		q5_cursor_move(current.x, current.y);
		watch.handle = CAPTURE;
		if (!watch.handle)
			watch.handle = q5_window_at(current.x, current.y);
		if (!MODAL || q5_window_descendant(watch.handle, MODAL) || watch.handle == MODAL) {
			if (PREVIOUS->pressed != current.pressed && watch.handle) {
				Q5Pointer change = current;
				change.detail[0] = PREVIOUS->pressed;
				relative(&change, watch.handle);
				Q5Message transition = {.id = 17, .data = (uintptr_t)&change};
				q5_window_input(watch.handle, &transition);
			}
			if (PREVIOUS->pressed || current.pressed) {
				sent = 1;
				int previous = (int16_t)PRESSED;
				if (previous && previous != watch.handle) {
					Q5Pointer up = {.x = PREVIOUS->x, .y = PREVIOUS->y};
					send_pointer(previous, current.pressed ? 0 : &up);
					PRESSED = 0;
				}
				if (watch.handle) {
					Q5Pointer point = current;
					if (!current.pressed && Q5_U8(0x2000ce8a))
						q5_window_release();
					PRESSED = current.pressed ? watch.handle : 0;
					send_pointer(watch.handle, &point);
				}
			}
		}
		*PREVIOUS = current;
	}
	q5_window_unwatch(&watch);
	return sent;
}
