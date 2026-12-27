#ifndef OPENQ5_DISPLAY_GRID_H
#define OPENQ5_DISPLAY_GRID_H

#include "display_menu.h"
#include "display_windows_io.h"

// A row holds four buttons. The window handle precedes the 24-byte button records.
static inline uintptr_t grid_slot(uintptr_t window, unsigned index) {
	return window + 4 + 24 * index;
}

static inline int grid_handle(uintptr_t window, unsigned index) {
	return Q5_HANDLE(grid_slot(window, index));
}

static inline void grid_add(uintptr_t window, unsigned index, unsigned cell, int id) {
	Q5_U16(grid_slot(window, index)) = q5_button_create(80 * (cell % 4), 105 * (cell / 4),
		78, 104, Q5_HANDLE(window), 2, 0, id);
}

static inline void grid_image(uintptr_t window, unsigned index, unsigned offset, int option) {
	q5_button_image(grid_handle(window, index), Q5_RESOURCE(offset), option);
}

static inline void grid_label(uintptr_t window, unsigned index, uintptr_t text) {
	q5_set_label(grid_handle(window, index), Q5_STRING(text));
}

static inline void grid_begin(uintptr_t window, unsigned page, unsigned event, int clear_first) {
	menu_push(page);
	if (clear_first) {
		q5_display_clear();
		q5_text_background(Q5_U32(Q5_UI + 4));
		q5_text_foreground(Q5_U32(Q5_UI + 8));
		q5_draw_text_at(q5_menu_title(), 0, 0);
	} else {
		menu_title_bar();
	}
	Q5_U16(window) = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(event), 0);
}

static inline int grid_release(Q5Message *message) {
	switch (message->id) {
	case 12: case 13: case 15: return 0;
	case 38: return message->data == 2;
	default: q5_window_default(message); return 0;
	}
}

void q5_menu_12(void);
void q5_menu_12_event(Q5Message *message);
void q5_menu_13(void);
void q5_menu_13_event(Q5Message *message);
void q5_menu_24(void);
void q5_menu_24_event(Q5Message *message);
void q5_menu_27(void);
void q5_menu_27_event(Q5Message *message);
void q5_menu_31(void);
void q5_menu_31_event(Q5Message *message);

#endif
