#include "display_extrude.h"
#include "display_adjust.h"
#include "numbers.h"

enum {
	WINDOW = 0x2000c328, TEMPERATURE = WINDOW + 2, LENGTH = WINDOW + 4, TOTAL = WINDOW + 152,
	LABEL = 0x2000ab8c, TOOL = Q5_UI + 0x6c, PREVIOUS = Q5_UI + 0x6d, STEP = Q5_UI + 0x7b,
	SPEED = Q5_UI + 0x7c, TOOLS = 0x2000a4bc, ACTIVE = 0x20001748, SENSORS = 0x20001724
};
#define BUTTON(index) adjust_handle(WINDOW, index)
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

static int magnitude(void) {
	int value = (int8_t)Q5_U8(STEP);
	return value < 0 ? -value : value;
}

void q5_menu_07_step(void) {
	if (Q5_U8(Q5_UI) != 1)
		return;
	int length = magnitude();
	int index = length == 1 ? 0 : length == 5 ? 1 : length == 10 ? 2 : -1;
	if (index >= 0) {
		q5_button_image(BUTTON(3), Q5_RESOURCE(0x4c3e0 + 20 * index), 0);
		if (Q5_U8(Q5_LABELS))
			q5_set_label(BUTTON(3), Q5_STRING(LABEL + 20 + 4 * index));
	}
}

void q5_menu_07_refresh(void) {
	uint8_t text[32] = {0};
	adjust_color(TEMPERATURE);
	int index = (int8_t)Q5_U8(TOOL);
	uintptr_t saved = Q5_UI + 52 + 4 * index;
	Q5_U32(saved) = Q5_U32(Q5_U32(SENSORS + 4 * index) + 8);
	q5_format(text, TOKEN(0x4c47c), q5_float_to_int(Q5_F32(saved)));
	q5_caption_text(Q5_HANDLE(TEMPERATURE), text);
}

static void show_length(void) {
	uint8_t text[32] = {0};
	adjust_color(LENGTH);
	int length = Q5_I32(TOTAL);
	int number = (int8_t)Q5_U8(TOOL) + 1;
	if ((unsigned)length + 98 <= 1096)
		q5_format(text, TOKEN(0x4c484), number, length);
	else if ((unsigned)length + 998 < 10997)
		q5_format(text, TOKEN(0x4c490), number, length / 10);
	else
		q5_format(text, TOKEN(0x4c49c), number, length / 1000);
	q5_caption_text(Q5_HANDLE(LENGTH), text);
}

static void show_tool(void) {
	unsigned index = Q5_U8(TOOL);
	if (index > 1)
		return;
	q5_button_image(BUTTON(2), Q5_RESOURCE(0x4c45c + index * 16), 0);
	menu_bitmap(BUTTON(2));
	if (Q5_U8(Q5_LABELS))
		q5_set_label(BUTTON(2), Q5_STRING(LABEL + 12 + index * 4));
}

static void show_speed(void) {
	unsigned speed = Q5_U8(SPEED);
	unsigned image = speed == 20 ? 0x4c41c : speed == 1 ? 0x4c430 : 0x4c444;
	q5_button_image(BUTTON(4), Q5_RESOURCE(image), 0);
	if (Q5_U8(Q5_LABELS))
		q5_set_label(BUTTON(4), Q5_STRING(LABEL + (speed == 20 ? 40 : speed == 1 ? 32 : 36)));
}

void q5_menu_07(void) {
	grid_begin(WINDOW, 7, 0x4b988, 0);
	for (int i = 0; i < 6; ++i)
		adjust_button(WINDOW, i, i == 2 ? 303 : 0);
	q5_button_image(BUTTON(0), Q5_RESOURCE(0x4c3a0), 1);
	q5_button_image(BUTTON(1), Q5_RESOURCE(0x4c3ac), 1);
	q5_button_image(BUTTON(5), Q5_RESOURCE(0x4c3b8), 0);
	menu_bitmap(BUTTON(0));
	menu_bitmap(BUTTON(1));
	menu_bitmap(BUTTON(4));
	menu_bitmap(BUTTON(3));
	menu_bitmap(BUTTON(5));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(BUTTON(0), Q5_STRING(LABEL + 4));
		q5_set_label(BUTTON(1), Q5_STRING(LABEL + 8));
		q5_set_label(BUTTON(5), Q5_STRING(0x2000aaac));
	}
	Q5_U16(LENGTH) = q5_caption_create(80, 0, 158, 35, Q5_HANDLE(WINDOW), 2, 0, 354, TOKEN(0x4c3c8));
	Q5_U16(TEMPERATURE) = q5_caption_create(80, 35, 158, 35, Q5_HANDLE(WINDOW), 2, 0, 353, TOKEN(0x4c3d4));
	q5_caption_align(Q5_HANDLE(LENGTH), 6);
	q5_caption_align(Q5_HANDLE(TEMPERATURE), 14);
	Q5_U32(TOTAL) = 0;
	q5_menu_07_refresh();
	show_length();
	show_tool();
	show_speed();
	q5_menu_07_step();
}

static void select_next(void) {
	int index = Q5_U8(TOOL);
	if (Q5_U8(TOOLS) == 2) {
		Q5_U8(PREVIOUS) = Q5_U8(Q5_U32(ACTIVE));
		if (index <= 1) {
			q5_menu_enqueue(index ? 1128 : 1129);
			Q5_U8(TOOL) = !index;
		}
	} else if (index) {
		q5_menu_enqueue(1128);
		Q5_U8(TOOL) = 0;
	}
	Q5_U32(TOTAL) = 0;
	q5_menu_07_refresh();
	show_tool();
	show_length();
}

void q5_menu_07_event(Q5Message *message) {
	if (!adjust_release(message, 80, 0, 236, 103))
		return;
	int h = message->source;
	if (h == BUTTON(5)) {
		Q5_U8(Q5_MENU_FROM) = 7;
		q5_menu_close_07();
		q5_menu_back();
		if (Q5_U8(TOOLS) == 2 && Q5_U8(PREVIOUS) <= 1)
			q5_menu_enqueue(1128 + Q5_U8(PREVIOUS));
	} else if (h == BUTTON(0) || h == BUTTON(1)) {
		if (Q5_U8(0x20009a24) == 4)
			return;
		int length = magnitude();
		Q5_U8(STEP) = h == BUTTON(0) ? length : -length;
		q5_menu_enqueue(1008);
		Q5_U32(TOTAL) += (int8_t)Q5_U8(STEP);
		show_length();
	} else if (h == BUTTON(2)) {
		select_next();
	} else if (h == BUTTON(3)) {
		int length = magnitude();
		if (length == 1 || length == 5 || length == 10)
			Q5_U8(STEP) = length == 1 ? 5 : length == 5 ? 10 : 1;
		q5_menu_07_step();
	} else if (h == BUTTON(4)) {
		unsigned speed = Q5_U8(SPEED);
		if (speed == 1 || speed == 10 || speed == 20)
			Q5_U8(SPEED) = speed == 1 ? 10 : speed == 10 ? 20 : 1;
		show_speed();
	}
}
