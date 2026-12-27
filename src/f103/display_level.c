#include "display_menu.h"

enum {
	LEVEL = 0x20002300, WINDOW = LEVEL + 4, FIRST = LEVEL + 8, BACK = LEVEL + 0x98,
	STEP = 24, ICON = LEVEL + 0xf8, TEXT = 0x2000ac1c
};

static void button(uintptr_t slot, unsigned grid, int id) {
	Q5_U16(slot) = q5_button_create(80 * (grid % 4), 105 * (grid / 4),
		78, 104, Q5_HANDLE(WINDOW), 2, 0, id);
}

static void automatic(void) {
	const uintptr_t slot[] = {FIRST, LEVEL + 0xb0, LEVEL + 0xc8, LEVEL + 0xe0};
	const unsigned image[] = {0x552cc, 0x552fc, 0x55328, 0x55350};
	const unsigned icon[] = {0x552e4, 0x55310, 0x5533c};
	const uint32_t color[] = {0xe79700, 0x4241e7, 0xe74197};
	for (int i = 0; i < 4; ++i)
		button(slot[i], i, 301 + i);
	for (int i = 0; i < 3; ++i)
		Q5_U16(ICON + i * STEP) = q5_button_create(10 + 80 * i, 10, 60, 50, Q5_HANDLE(WINDOW), 2, 0, 301 + i);
	button(BACK, 7, 309);
	for (int i = 0; i < 4; ++i) {
		q5_button_image(Q5_HANDLE(slot[i]), Q5_RESOURCE(image[i]), 0);
		if (i < 3)
			q5_button_image(Q5_HANDLE(ICON + i * STEP), Q5_RESOURCE(icon[i]), i < 2);
	}
	q5_button_image(Q5_HANDLE(BACK), Q5_RESOURCE(0x55364), 0);
	for (int i = 0; i < 4; ++i) {
		menu_bitmap(Q5_HANDLE(slot[i]));
		if (i < 3)
			q5_button_bitmap(Q5_HANDLE(ICON + i * STEP), 0, 0x2000282c, 0, 0);
	}
	menu_bitmap(Q5_HANDLE(BACK));
	for (int i = 0; i < 3; ++i)
		menu_button_color(Q5_HANDLE(ICON + i * STEP), color[i]);
	if (Q5_U8(Q5_LABELS)) {
		const unsigned label[] = {32, 24, 28, 36};
		for (int i = 0; i < 4; ++i)
			q5_set_label(Q5_HANDLE(slot[i]), Q5_STRING(TEXT + label[i]));
	}
}

static void manual(void) {
	int count = Q5_U8(Q5_UI + 0xc2);
	count = count < 3 ? 3 : count > 5 ? 5 : count;
	for (int i = 0; i < count; ++i)
		button(FIRST + (i + 1) * STEP, i, 301 + i);
	button(BACK, 7, 309);
	for (int i = 0; i < count; ++i)
		q5_button_image(Q5_HANDLE(FIRST + (i + 1) * STEP), Q5_RESOURCE(0x55374 + 20 * i), 1);
	q5_button_image(Q5_HANDLE(BACK), Q5_RESOURCE(0x55364), 0);
	for (int i = 0; i < count; ++i)
		menu_bitmap(Q5_HANDLE(FIRST + (i + 1) * STEP));
	menu_bitmap(Q5_HANDLE(BACK));
	if (Q5_U8(Q5_LABELS)) {
		for (int i = 1; i <= count; ++i)
			q5_set_label(Q5_HANDLE(FIRST + i * STEP), Q5_STRING(TEXT + 4 * i));
	}
}

void q5_level_screen(void) {
	menu_push(29);
	menu_title_bar();
	Q5_U16(WINDOW) = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(0x549f8), 0);
	if (Q5_U8(Q5_UI + 0xc1) == 1)
		automatic();
	else
		manual();
	if (Q5_U8(Q5_LABELS))
		q5_set_label(Q5_HANDLE(BACK), Q5_STRING(0x2000aaac));
}

static void leave(void) {
	Q5_U8(Q5_MENU_FROM) = 29;
	menu_close(WINDOW);
}

void q5_level_event(Q5Message *message) {
	if (message->id != 0x26 || message->data != 2)
		return;
	int h = message->source;
	if (h == Q5_HANDLE(BACK)) {
		Q5_U8(LEVEL + 3) = 1;
		Q5_U8(LEVEL + 2) = 0;
		Q5_U8(0x2000c72c) = 0;
		Q5_U8(LEVEL) = 0;
		menu_close(WINDOW);
		q5_menu_back();
	} else if (h == Q5_HANDLE(FIRST) || h == Q5_HANDLE(ICON)) {
		int repeat = Q5_U8(LEVEL + 2) == 1;
		leave();
		q5_dialog_screen(repeat ? 19 : 17);
		if (!repeat)
			Q5_U8(LEVEL + 2) = 1;
	} else if (h == Q5_HANDLE(LEVEL + 0xb0) || h == Q5_HANDLE(ICON + STEP)) {
		Q5_U8(LEVEL + 1) = 1;
		leave();
		q5_dialog_screen(18);
	} else if (h == Q5_HANDLE(LEVEL + 0xc8) || h == Q5_HANDLE(ICON + 2 * STEP)) {
		leave();
		Q5_F32(Q5_UI + 0x80) = 1.0f;
		q5_menu_34();
	} else if (h == Q5_HANDLE(LEVEL + 0xe0)) {
		q5_queue_home(0x2000ba5c);
		leave();
		q5_menu_33();
	} else {
		for (int i = 1; i <= 5; ++i) {
			if (h == Q5_HANDLE(FIRST + i * STEP)) {
				Q5_U8(LEVEL) = i;
				break;
			}
		}
	}
}
