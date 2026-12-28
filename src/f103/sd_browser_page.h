#ifndef OPENQ5_SD_BROWSER_PAGE_H
#define OPENQ5_SD_BROWSER_PAGE_H

#include "sd_browser.h"
#include "sd_browser_page_io.h"
#include "sd_browser_start_io.h"
#include "runtime.h"

enum {
	Q5_BROWSER_REVERSE = Q5_BROWSER + 0xf1,
	Q5_BROWSER_PREVIOUS = Q5_BROWSER + 0xf4,
	Q5_BROWSER_NEXT = Q5_BROWSER + 0x10c,
	Q5_BROWSER_EXIT = Q5_BROWSER + 0x124,
	Q5_BROWSER_LABELS = 0x2000ad54,
	Q5_BROWSER_NAMES = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, names),
	Q5_BROWSER_TYPES = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, types),
	Q5_BROWSER_ROWS = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, rows),
	Q5_BROWSER_STATUS = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, scan_status)
};

uint8_t *q5_string_last(const uint8_t *text, int ch);

static inline uintptr_t browser_level(void) {
	return Q5_BROWSER_LEVELS + 12 * (int8_t)Q5_U8(Q5_BROWSER_DEPTH);
}

static inline void browser_clear(void) {
	q5_text_background(Q5_U32(Q5_UI + 4));
	if (q5_window_valid(Q5_HANDLE(Q5_BROWSER_WINDOW)))
		q5_window_delete(Q5_HANDLE(Q5_BROWSER_WINDOW));
	q5_display_clear();
}

static inline int browser_parent(void) {
	uint8_t *slash = q5_string_last((const uint8_t *)Q5_BROWSER_PATH, '/');
	if (!slash)
		return 0;
	*slash = 0;
	browser_clear();
	uintptr_t level = browser_level();
	Q5_U32(level + 8) = 0;
	Q5_U32(level) = 0;
	Q5_U32(level + 4) = 0;
	--Q5_U8(Q5_BROWSER_DEPTH);
	return 1;
}

// The same five slots are filled from the other end when paging backwards.
static inline void browser_draw(unsigned reverse) {
	uint8_t text[100];
	q5_clear_bytes(text, sizeof(text));
	q5_text_encoding_default();
	q5_draw_text_at(q5_menu_title(), 0, 0);
	int parent = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(0x46b9c), 0);
	Q5_U16(Q5_BROWSER_WINDOW) = parent;
	for (unsigned i = 0; i < 3; ++i) {
		if (i)
			parent = Q5_HANDLE(Q5_BROWSER_WINDOW);
		Q5_U16(Q5_BROWSER_PREVIOUS + 24 * i) =
			q5_button_create(80 * (i + 1), 105, 79, 104, parent, 2, 0, 104 + i);
	}
	q5_button_image(Q5_HANDLE(Q5_BROWSER_PREVIOUS), Q5_RESOURCE(0x47f74), 1);
	q5_button_image(Q5_HANDLE(Q5_BROWSER_NEXT), Q5_RESOURCE(0x47f84), 1);
	q5_button_image(Q5_HANDLE(Q5_BROWSER_EXIT), Q5_RESOURCE(0x47f98), 0);
	for (unsigned i = 0; i < 3; ++i)
		menu_bitmap(Q5_HANDLE(Q5_BROWSER_PREVIOUS + 24 * i));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(Q5_HANDLE(Q5_BROWSER_PREVIOUS), Q5_STRING(Q5_BROWSER_LABELS + 4));
		q5_set_label(Q5_HANDLE(Q5_BROWSER_NEXT), Q5_STRING(Q5_BROWSER_LABELS + 8));
		q5_set_label(Q5_HANDLE(Q5_BROWSER_EXIT), Q5_STRING(0x2000aaac));
	}
	q5_button_default_foreground(Q5_U32(Q5_UI + 20), 0);
	q5_button_default_foreground(Q5_U32(Q5_UI + 20), 1);
	q5_button_default_background(Q5_U32(Q5_UI + 24), 0);
	q5_button_default_background(Q5_U32(Q5_UI + 24), 1);
	q5_gui_pump();
	q5_text_encoding_file();

	Q5_U8(Q5_BROWSER_REVERSE) = reverse;
	for (unsigned i = 0; i < 5 && i < Q5_U8(Q5_BROWSER_ROWS); ++i) {
		unsigned slot = reverse ? 4 - i : i;
		uintptr_t button = Q5_BROWSER + 24 * i;
		int handle = q5_button_create((i % 4) * 80, (i / 4) * 105, 78, 104,
			Q5_HANDLE(Q5_BROWSER_WINDOW), 2, 0, i == 4 ? 111 : 103 + i);
		Q5_U16(button) = handle;
		q5_button_font(handle, Q5_RESOURCE(0x70bfc));
		q5_fill_bytes(text, sizeof(text), 0);
		q5_display_file_name((const uint8_t *)(Q5_BROWSER_NAMES + 200 * slot), 16, 8, text);
		uintptr_t icon = Q5_U8(Q5_BROWSER_TYPES + slot) == 1 ? Q5_RESOURCE(0x47fa8) : Q5_RESOURCE(0x47fb4);
		q5_button_image(Q5_HANDLE(button), icon, 0);
		menu_bitmap(Q5_HANDLE(button));
		q5_set_label(Q5_HANDLE(button), text);
		if (i != 4)
			Q5_U8(Q5_BROWSER_REVERSE) = reverse;
	}
	q5_gui_pump();
	q5_text_encoding_default();
	q5_ui_set_code(6);
}

#endif
