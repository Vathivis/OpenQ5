#include "display_points.h"
#include "display_adjust.h"
#include "thermal_periodic.h"
#include "numbers.h"
#include "single.h"

enum {
	LEVEL = 0x20002300, ICON = LEVEL + 0xf8, WINDOW = 0x2000c27c, CAPTION = WINDOW + 2,
	LABEL = 0x2000acf0, MOVE = 0x200027fc, STEP = 0x20002800, SHOWN = 0x2000ce78,
	TOTAL = 0x2000ce7c
};
#define BUTTON(i) grid_handle(WINDOW, i)
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

void q5_level_refresh(void) {
	uint8_t phase = Q5_U8(LEVEL + 3);
	if (phase >= 1 && phase <= 3) {
		static const unsigned normal[] = {0x552e4, 0x55310, 0x5533c};
		int active = phase - 1;
		for (int i = 0; i < 3; ++i)
			if (i != active)
				q5_button_image(Q5_HANDLE(ICON + i * 24), Q5_RESOURCE(normal[i]), 0);
		unsigned frame = ++Q5_U16(LEVEL + 6);
		unsigned image = frame & 1 ? normal[active] : 0x553d8 + active * 28;
		q5_button_image(Q5_HANDLE(ICON + active * 24), Q5_RESOURCE(image), 1);
	}
	if (Q5_U8(LEVEL + 1) == 1) {
		q5_wait_motion();
		Q5_U8(LEVEL + 1) = 0;
		Q5_U8(LEVEL + 3) = 3;
	}
}

void q5_menu_33_refresh(void) {
	uint8_t text[32] = {0};
	adjust_color(CAPTION);
	q5_format(text, TOKEN(0x5635c), q5_float_to_double(Q5_F32(SHOWN)));
	q5_caption_text(Q5_HANDLE(CAPTION), text);
}

static int small_step(void) {
	return q5_float_multiply(Q5_F32(STEP), 100.0f) == 5.0f;
}

static void show_step(void) {
	int small = small_step();
	grid_image(WINDOW, 6, small ? 0x56334 : 0x56348, 0);
	menu_bitmap(BUTTON(6));
	if (Q5_U8(Q5_LABELS))
		grid_label(WINDOW, 6, LABEL + (small ? 28 : 32));
}

void q5_menu_33(void) {
	static const uint8_t order[] = {0, 1, 3, 2, 4, 5};
	static const unsigned images[] = {0x562c4, 0x562d8, 0x56300, 0x562ec, 0x56314, 0x56324};
	Q5_U32(MOVE) = 0;
	Q5_U32(SHOWN) = 0;
	Q5_U8(0x200027ea) = 0;
	Q5_U8(0x200027e9) = 0;
	grid_begin(WINDOW, 33, 0x55c14, 1);
	grid_add(WINDOW, 0, 0, 301);
	grid_add(WINDOW, 1, 1, 302);
	grid_add(WINDOW, 3, 2, 303);
	grid_add(WINDOW, 2, 3, 306);
	grid_add(WINDOW, 4, 4, 310);
	grid_add(WINDOW, 6, 5, 312);
	grid_add(WINDOW, 5, 7, 311);
	Q5_U16(CAPTION) = q5_caption_create(160, 150, 80, 25, Q5_HANDLE(WINDOW), 2, 14, 354, TOKEN(0x56214));
	for (int i = 0; i < 6; ++i)
		grid_image(WINDOW, order[i], images[order[i]], i != 5);
	for (int i = 0; i < 6; ++i)
		menu_bitmap(BUTTON(order[i]));
	if (Q5_U8(Q5_LABELS)) {
		for (int i = 0; i < 5; ++i)
			grid_label(WINDOW, order[i], LABEL + 4 + 4 * order[i]);
		grid_label(WINDOW, 5, 0x2000aaac);
	}
	q5_menu_33_refresh();
	show_step();
}

static void offset(uintptr_t slot, int up) {
	float old = Q5_F32(slot), step = Q5_F32(STEP);
	Q5_F32(slot) = up ? q5_float_add(old, step) : q5_float_subtract(old, step);
}

void q5_menu_33_event(Q5Message *message) {
	if (message->id == 15)
		return;
	if (message->id != 38) {
		q5_window_default(message);
		return;
	}
	if (message->data != 2)
		return;
	int h = message->source;
	if (h == BUTTON(0) || h == BUTTON(1)) {
		Q5_U32(MOVE) = 0;
		Q5_U32(SHOWN) = 0;
		Q5_U32(TOTAL) = 0;
		q5_menu_enqueue(h == BUTTON(0) ? 5008 : 5009);
	} else if (h == BUTTON(3) || h == BUTTON(2)) {
		int up = h == BUTTON(3);
		offset(MOVE, up);
		offset(SHOWN, up);
		offset(TOTAL, up);
		q5_menu_enqueue(up ? 5010 : 5011);
	} else if (h == BUTTON(4)) {
		Q5_U32(SHOWN) = 0;
		q5_menu_enqueue(5012);
	} else if (h == BUTTON(6)) {
		Q5_F32(STEP) = small_step() ? 0.1f : 0.05f;
		show_step();
		return;
	} else if (h == BUTTON(5)) {
		Q5_U8(Q5_MENU_FROM) = 33;
		q5_menu_close_33();
		q5_menu_back();
		return;
	} else {
		return;
	}
	q5_menu_33_refresh();
}
