#ifndef OPENQ5_DISPLAY_MENU_H
#define OPENQ5_DISPLAY_MENU_H

#include "display_menu_io.h"
#include "display_windows.h"
#include "display_text.h"
#include "registers.h"

enum {
	Q5_UI = 0x2000a22c, Q5_MENU_STACK = 0x2000c1c0, Q5_MENU_DEPTH = Q5_MENU_STACK + 0x32,
	Q5_MENU_FROM = Q5_MENU_STACK + 0x34, Q5_MENU_ID = 0x2000288e, Q5_LABELS = Q5_UI + 0x1ed
};

// Opaque stock resource and callback identifiers for comparing operations.
// No firmware bytes are linked into the test program.
#define Q5_RESOURCE(offset) (0x08007000u + (offset))
#define Q5_CALLBACK(offset) (Q5_RESOURCE(offset) | 1u)
#define Q5_HANDLE(address) ((int16_t)Q5_U16(address))
#define Q5_STRING(address) ((const uint8_t *)Q5_U32(address))

static inline void menu_push(int id) {
	int depth = (int8_t)Q5_U8(Q5_MENU_DEPTH);
	if ((int8_t)Q5_U8(Q5_MENU_STACK + depth) != id) {
		Q5_U8(Q5_MENU_DEPTH) = ++depth;
		Q5_U8(Q5_MENU_STACK + (int8_t)depth) = id;
	}
	Q5_U8(Q5_MENU_ID) = id;
}

static inline void menu_title_bar(void) {
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_draw_text_at(q5_menu_title(), 0, 0);
}

static inline void menu_close(uintptr_t window) {
	q5_text_background(Q5_U32(Q5_UI + 4));
	if (q5_window_valid(Q5_HANDLE(window))) {
		q5_window_delete(Q5_HANDLE(window));
		q5_gui_pump();
	}
}

static inline void menu_bitmap(int handle) {
	q5_button_bitmap(handle, 0, 0x20002804, (int8_t)Q5_U8(0x2000ce83), (int8_t)Q5_U8(0x2000ce84));
}

static inline void menu_button_color(int handle, uint32_t rgb) {
	q5_button_background(handle, 0, rgb);
	q5_button_background(handle, 1, rgb);
	q5_button_foreground(handle, 0, rgb);
	q5_button_foreground(handle, 1, rgb);
}

void q5_level_screen(void);
void q5_level_event(Q5Message *message);

#endif
