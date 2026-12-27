#ifndef OPENQ5_DISPLAY_ADJUST_H
#define OPENQ5_DISPLAY_ADJUST_H

#include "display_actions.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_grid.h"
#include "display_navigation.h"
#include "display_print_page.h"

// The value screens put two captions before a row of 24-byte button records.
static inline uintptr_t adjust_slot(uintptr_t window, unsigned index) {
	return window + 8 + 24 * index;
}

static inline int adjust_handle(uintptr_t window, unsigned index) {
	return Q5_HANDLE(adjust_slot(window, index));
}

static inline void adjust_button(uintptr_t window, unsigned index, int id) {
	int x = index < 2 ? index * 240 : (index - 2) * 80;
	Q5_U16(adjust_slot(window, index)) = q5_button_create(x, index < 2 ? 0 : 105, 78, 104,
		Q5_HANDLE(window), 2, 0, id ? id : q5_widget_id());
}

static inline void adjust_color(uintptr_t caption) {
	q5_caption_foreground(Q5_HANDLE(caption), Q5_U32(Q5_UI + 16));
	q5_caption_background(Q5_HANDLE(caption), Q5_U32(Q5_UI + 12));
}

static inline int adjust_release(Q5Message *message, int left, int top, int right, int bottom) {
	if (message->id == 15) {
		q5_text_foreground(Q5_U32(Q5_UI + 12));
		q5_gui_frame(left, top, right, bottom);
		q5_text_foreground(Q5_U32(Q5_UI + 12));
		q5_gui_fill(left, top, right, bottom);
		return 0;
	}
	return grid_release(message);
}

#endif
