#include "display_widget_message.h"
#include "display_dirty.h"
#include "display_effect_table.h"
#include "display_focus.h"
#include "display_geometry.h"
#include "display_layout.h"
#include "display_lifecycle.h"
#include "display_visible.h"
#include "runtime.h"

enum { FOCUSED = 1, VERTICAL = 8, FOCUSABLE = 16 };

// A zero result means the common widget code handled the message.
int q5_widget_message(int handle, Q5Message *message) {
	uintptr_t object = (uintptr_t)q5_gui_object(handle);
	switch (message->id) {
	case 13: {
		Q5Message *child = (Q5Message *)message->data;
		if (!child->data || !Q5_U8(child->data + 8))
			return 1;
		q5_window_to_front(handle);
		return 0;
	}
	case 17:
		if ((Q5_U16(object + 38) & FOCUSABLE) && Q5_U8(message->data + 8))
			q5_window_focus(handle);
		return 1;
	case 20: {
		int16_t *rect = (int16_t *)message->data;
		q5_client_bounds((Q5Window *)object, rect);
		q5_rect_inset(rect, rect, widget_effect(object)->width);
		return 0;
	}
	case 21:
		message->data = (int16_t)Q5_U16(object + 36);
		return 0;
	case 22:
		Q5_U16(object + 36) = message->data;
		return 0;
	case 31:
		if (message->data == 1) {
			q5_widget_set_flags(handle, FOCUSED);
			q5_window_notify(handle, 8);
		} else {
			q5_widget_clear_flags(handle, FOCUSED);
			q5_window_notify(handle, 9);
		}
		message->data = 0;
		return 0;
	case 32:
		message->data = (Q5_U16(object + 38) & FOCUSABLE) != 0;
		return 0;
	case 0x300: {
		int old = widget_effect(object)->width;
		Q5_U32(object + 32) = message->data;
		int delta = old - widget_effect(object)->width;
		q5_window_arrange(q5_gui_object(handle), -delta, -delta, delta, delta);
		q5_window_invalidate(handle);
		return 0;
	}
	default:
		return 1;
	}
}

void q5_widget_border(uintptr_t object, const int16_t *rect) {
	Q5Window *window = (Q5Window *)object;
	int16_t area[4], dirty[4];
	if (!rect) {
		q5_window_client_rect(area);
		rect = area;
	}
	if (Q5_U8(object + 38) & VERTICAL) {
		int right = window->bounds[2] - window->bounds[0];
		int16_t x0 = rect[0], x1 = rect[2], y0 = rect[1], y1 = rect[3];
		area[0] = right - y1;
		area[1] = x0;
		area[2] = right - y0;
		area[3] = x1;
		rect = area;
	}
	int size = widget_effect(object)->width;
	q5_copy_bytes(dirty, window->dirty, sizeof(dirty));
	q5_window_offset(window->bounds, dirty);
	if (dirty[0] < rect[0] + size || dirty[2] > rect[2] - size ||
			dirty[1] < rect[1] + size || dirty[3] > rect[3] - size)
		widget_effect(object)->in_rect(rect);
}
