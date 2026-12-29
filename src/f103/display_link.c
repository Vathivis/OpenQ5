#include "display_link.h"
#include "display_adjust.h"
#ifdef OPENQ5_PANEL_IDENTIFIER
#include "panel_identifier_draw.h"
enum { CACHE_BYTES = sizeof(OpenQ5IdentifierCache) };
#else
#include "display_qr.h"
enum { CACHE_BYTES = 0 };
#endif

enum {
	CONNECTION = 0x20008790, IDENTIFIER = CONNECTION + 0x68,
	RESTART = 0x2000cce8, DRAWN = RESTART + 1, PREVIOUS = RESTART + 2,
	WINDOW = RESTART + 4, REQUEST = RESTART + 6, STATUS = RESTART + 8, BACK = RESTART + 12,
	LABEL = 0x2000aca0
};

static void set_enabled(int handle, int enabled) {
	Q5Window *window = q5_gui_object(handle);
	unsigned flags = enabled ? window->flags & ~16u : window->flags | 16u;
	if (window->flags != flags) {
		window->flags = flags;
		Q5Message message = {.id = 40, .data = enabled};
		q5_window_send(handle, &message);
	}
}

void q5_window_enable(int handle) {
	set_enabled(handle, 1);
}

void q5_window_disable(int handle) {
	set_enabled(handle, 0);
}

#ifdef OPENQ5_PANEL_IDENTIFIER
static void draw_code(int opening) {
	// Each page owns its cache. The allocator can move the window
	// between refreshes, so reacquire it from its handle each time.
	_Static_assert(sizeof(Q5Window) == 32, "Window extra data offset");
	Q5Window *window = q5_gui_object(Q5_HANDLE(WINDOW));
	if (window) {
		OpenQ5IdentifierCache *cache = (OpenQ5IdentifierCache *)(window + 1);
		Q5_U8(DRAWN) = openq5_identifier_draw(cache, (const uint8_t *)IDENTIFIER, opening);
	}
}

static void refresh_code(void) {
	draw_code(0);
}
#else
static void draw_code(int opening) {
	if (!Q5_U8(DRAWN)) {
		q5_qr_encode((const uint8_t *)IDENTIFIER);
		Q5_U8(DRAWN) = 1;
	}
	q5_text_background(0xffffff);
	q5_text_foreground(0xffffff);
	q5_gui_fill(10, 35, 200, 225);
	q5_text_foreground(0);
	int size = Q5_I32(Q5_QR_SIZE);
	if (size > 0 && size <= 80) {
		int scale = 80 / size;
		int side = 2 * (scale < 40 ? scale : 39);
		for (int x = 0; x < size; ++x) {
			for (int y = 0; y < size; ++y) {
				if (Q5_QR_CELL(x, y) == 1) {
					int left = 40 + side * x, top = 55 + side * y;
					q5_gui_fill(left, top, left + side - 1, top + side - 1);
				}
			}
		}
	}
	q5_draw_text_at((const uint8_t *)IDENTIFIER, opening ? 15 : 10, 200);
}

static void refresh_code(void) {
	if (!Q5_U8(IDENTIFIER))
		Q5_U8(DRAWN) = 0;
	else if (!Q5_U8(DRAWN))
		draw_code(0);
}
#endif

static void show_status(void) {
	adjust_color(STATUS);
	int state = Q5_U8(CONNECTION);
	if (state != 18)
		Q5_U8(RESTART) = 0;
	if (state == 18 && Q5_U8(RESTART)) {
		q5_caption_text(Q5_HANDLE(STATUS), Q5_STRING(LABEL + 8));
		q5_window_disable(Q5_HANDLE(REQUEST));
	} else {
		int offset = state == 16 ? 32 : state == 17 ? 12 : state == 18 ? 24 : 28;
		q5_caption_text(Q5_HANDLE(STATUS), Q5_STRING(LABEL + offset));
	}
	if (Q5_U8(CONNECTION) == 18 && !Q5_U8(RESTART))
		q5_window_enable(Q5_HANDLE(REQUEST));
	else
		q5_window_disable(Q5_HANDLE(REQUEST));
	refresh_code();
}

void q5_menu_23_refresh(void) {
	if (Q5_U8(PREVIOUS) != Q5_U8(CONNECTION) || Q5_U8(RESTART)) {
		show_status();
		Q5_U8(PREVIOUS) = Q5_U8(CONNECTION);
	}
	refresh_code();
}

void q5_menu_23(void) {
	menu_push(23);
	q5_display_clear();
	menu_title_bar();
	Q5_U16(WINDOW) = q5_window_create(240, 30, 79, 209, 2, Q5_CALLBACK(0x4a0c8), CACHE_BYTES);
	Q5_U16(STATUS) = q5_caption_create(0, 15, 78, 25, Q5_HANDLE(WINDOW), 2, 0, 354,
		(const uint8_t *)Q5_RESOURCE(0x4a514));
	q5_caption_align(Q5_HANDLE(STATUS), 14);
	Q5_U16(BACK) = q5_button_create(0, 105, 78, 104, Q5_HANDLE(WINDOW), 2, 0, q5_widget_id());
	Q5_U16(REQUEST) = q5_button_create(0, 50, 80, 40, Q5_HANDLE(WINDOW), 2, 0, q5_widget_id());
	q5_set_label(Q5_HANDLE(REQUEST), Q5_STRING(LABEL + 4));
	q5_button_image(Q5_HANDLE(REQUEST), 0, 1);
	q5_button_align(Q5_HANDLE(REQUEST), 14);
	q5_button_background(Q5_HANDLE(REQUEST), 0, 0xff0000);
	q5_button_background(Q5_HANDLE(REQUEST), 1, 0xff8080);
	draw_code(1);
	q5_button_image(Q5_HANDLE(BACK), Q5_RESOURCE(0x4a7cc), 1);
	menu_bitmap(Q5_HANDLE(BACK));
	if (Q5_U8(Q5_LABELS))
		q5_set_label(Q5_HANDLE(BACK), Q5_STRING(0x2000aaac));
	show_status();
}

void q5_menu_23_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	if (message->source == Q5_HANDLE(REQUEST)) {
		if (Q5_U8(CONNECTION) == 18) {
			q5_menu_close_23();
			q5_dialog_screen(6);
		}
	} else if (message->source == Q5_HANDLE(BACK)) {
		q5_menu_close_23();
		q5_menu_back();
	}
}
