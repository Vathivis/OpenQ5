#include "display_rates.h"
#include "display_adjust.h"

enum {
	FAN_PAGE = 0x2000c460, FAN = Q5_UI + 0x71, RATE = 0x2000c6ac, RATE_PAGE = RATE + 2,
	STEP = Q5_UI + 0x7a, SPEED = 0x200020c8, FLOW = 0x200020cc, RATE_TEXT = 0x2000abf0
};
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))
#define FAN_KEY(index) adjust_handle(FAN_PAGE, index)
#define RATE_KEY(index) adjust_handle(RATE, index)

static void fan_labels(unsigned format) {
	uint8_t number[32] = {0}, title[12];
	adjust_color(FAN_PAGE + 2);
	adjust_color(FAN_PAGE + 4);
	if (Q5_U8(FAN)) {
		q5_format(number, TOKEN(format + 4), Q5_U8(FAN));
		q5_format(title, TOKEN(format));
	} else {
		q5_format(title, TOKEN(format));
		q5_format(number, TOKEN(format + 8));
	}
	q5_caption_text(Q5_HANDLE(FAN_PAGE + 2), number);
	q5_caption_text(Q5_HANDLE(FAN_PAGE + 4), title);
}

void q5_menu_08_refresh(void) {
	fan_labels(0x52cb0);
}

void q5_menu_08(void) {
	static const unsigned images[] = {0x52cf4, 0x52d00, 0x52d0c, 0x52d20, 0x52d34, 0x52d44};
	grid_begin(FAN_PAGE, 8, 0x525a4, 0);
	for (int i = 0; i < 6; ++i) {
		if (i == 2)
			Q5_U16(adjust_slot(FAN_PAGE, i)) = q5_button_create(0, 105, 79, 103, Q5_HANDLE(FAN_PAGE), 2, 0, 303);
		else
			adjust_button(FAN_PAGE, i, 0);
	}
	Q5_U16(FAN_PAGE + 2) = q5_caption_create(80, 35, 158, 35, Q5_HANDLE(FAN_PAGE), 2, 0, 353, TOKEN(0x52ce8));
	Q5_U16(FAN_PAGE + 4) = q5_caption_create(80, 0, 158, 35, Q5_HANDLE(FAN_PAGE), 2, 0, 353, TOKEN(0x52ce8));
	q5_caption_align(Q5_HANDLE(FAN_PAGE + 2), 14);
	q5_caption_align(Q5_HANDLE(FAN_PAGE + 4), 6);
	for (int i = 0; i < 6; ++i)
		q5_button_image(FAN_KEY(i), Q5_RESOURCE(images[i]), i != 5);
	for (int i = 0; i < 6; ++i)
		menu_bitmap(FAN_KEY(i));
	if (Q5_U8(Q5_LABELS)) {
		for (int i = 0; i < 5; ++i)
			q5_set_label(FAN_KEY(i), Q5_STRING(0x2000ad18 + i * 4));
		q5_set_label(FAN_KEY(5), Q5_STRING(0x2000aaac));
	}
	q5_menu_08_refresh();
}

void q5_menu_08_event(Q5Message *message) {
	if (!adjust_release(message, 80, 0, 236, 103))
		return;
	int h = message->source;
	if (h == FAN_KEY(5)) {
		Q5_U8(Q5_MENU_FROM) = 8;
		q5_menu_close_08();
		q5_menu_back();
		return;
	}
	if (h == FAN_KEY(2)) {
		q5_menu_enqueue(1054);
		Q5_U8(FAN) = 255;
	} else if (h == FAN_KEY(4)) {
		q5_menu_enqueue(1050);
		Q5_U8(FAN) = 0;
	} else if (h == FAN_KEY(3)) {
		q5_menu_enqueue(1052);
		Q5_U8(FAN) = 128;
	} else if (h == FAN_KEY(0)) {
		if (Q5_U8(FAN) < 255)
			++Q5_U8(FAN);
		q5_menu_enqueue(112);
	} else if (h == FAN_KEY(1)) {
		if (Q5_U8(FAN))
			--Q5_U8(FAN);
		q5_menu_enqueue(113);
	} else {
		return;
	}
	fan_labels(0x528cc);
}

void q5_menu_10_refresh(void) {
	uint8_t title[32] = {0}, value[12] = {0};
	adjust_color(RATE + 4);
	adjust_color(RATE + 6);
	unsigned mode = Q5_U8(RATE);
	if (mode <= 1) {
		q5_format(value, TOKEN(0x52550), Q5_U32(mode ? FLOW : SPEED));
		q5_format(title, Q5_STRING(RATE_TEXT + 36 + 4 * mode));
	}
	q5_caption_text(Q5_HANDLE(RATE + 4), title);
	q5_caption_text(Q5_HANDLE(RATE + 6), value);
	q5_button_image(RATE_KEY(3), Q5_RESOURCE(Q5_U8(RATE) == 1 ? 0x52558 : 0x5256c), 0);
	menu_bitmap(RATE_KEY(3));
	if (Q5_U8(Q5_LABELS))
		q5_set_label(RATE_KEY(3), Q5_STRING(RATE_TEXT + (Q5_U8(RATE) ? 12 : 16)));
}

static void show_step(void) {
	int small = Q5_U8(STEP) == 1;
	q5_button_image(RATE_KEY(2), Q5_RESOURCE(small ? 0x5257c : 0x52590), 0);
	if (Q5_U8(Q5_LABELS))
		q5_set_label(RATE_KEY(2), Q5_STRING(RATE_TEXT + (small ? 20 : 28)));
}

void q5_menu_10(void) {
	static const int cells[] = {0, 3, 6, 4, 7};
	grid_begin(RATE_PAGE, 10, 0x51f70, 0);
	for (int i = 0; i < 5; ++i) {
		int cell = cells[i];
		Q5_U16(adjust_slot(RATE, i)) = q5_button_create(80 * (cell % 4), 105 * (cell / 4),
			78, 104, Q5_HANDLE(RATE_PAGE), 2, 0, q5_widget_id());
	}
	for (int i = 0; i < 2; ++i)
		Q5_U16(RATE + 4 + 2 * i) = q5_caption_create(80, 35 * i, 158, 35, Q5_HANDLE(RATE_PAGE),
			2, 0, q5_widget_id(), TOKEN(0x524f4));
	q5_caption_align(Q5_HANDLE(RATE + 4), 6);
	q5_caption_align(Q5_HANDLE(RATE + 6), 14);
	q5_button_image(RATE_KEY(0), Q5_RESOURCE(0x52528), 1);
	q5_button_image(RATE_KEY(1), Q5_RESOURCE(0x52534), 1);
	q5_button_image(RATE_KEY(4), Q5_RESOURCE(0x52540), 1);
	menu_bitmap(RATE_KEY(0));
	menu_bitmap(RATE_KEY(1));
	menu_bitmap(RATE_KEY(3));
	menu_bitmap(RATE_KEY(2));
	menu_bitmap(RATE_KEY(4));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(RATE_KEY(0), Q5_STRING(RATE_TEXT + 4));
		q5_set_label(RATE_KEY(1), Q5_STRING(RATE_TEXT + 8));
		q5_set_label(RATE_KEY(2), Q5_STRING(RATE_TEXT + 20));
		q5_set_label(RATE_KEY(4), Q5_STRING(0x2000aaac));
	}
	q5_menu_10_refresh();
	show_step();
}

static void change_rate(int down) {
	unsigned step = Q5_U8(STEP);
	// The decrease paths have different ceilings. Both increase paths allow 1000.
	if (Q5_U8(RATE) == 0) {
		int old = Q5_I32(SPEED);
		int value = (int)((unsigned)old + (down ? 0u - step : step));
		int ceiling = down ? 500 : 1000;
		if (down && step && old < (int)step + 25)
			value = 25;
		Q5_I32(SPEED) = value < 25 ? 25 : value > ceiling ? ceiling : value;
		Q5_U32(Q5_UI + 0x1e4) = Q5_U32(SPEED);
		q5_menu_enqueue(down ? 5001 : 5000);
	} else if (Q5_U8(RATE) == 1) {
		unsigned old = Q5_U32(FLOW);
		unsigned value = old + (down ? 0u - step : step);
		unsigned ceiling = down ? 200 : 1000;
		if (down && old < step + 25)
			value = 25;
		Q5_U32(FLOW) = value < 25 ? 25 : value > ceiling ? ceiling : value;
		Q5_U32(Q5_UI + 0x1e8) = Q5_U32(FLOW);
		q5_menu_enqueue(down ? 5003 : 5002);
	}
}

void q5_menu_10_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	int h = message->source;
	if (h == RATE_KEY(4)) {
		q5_menu_close_10();
		q5_menu_back();
		return;
	}
	if (h == RATE_KEY(0))
		change_rate(0);
	else if (h == RATE_KEY(1))
		change_rate(1);
	else if (h == RATE_KEY(2)) {
		Q5_U8(STEP) = Q5_U8(STEP) == 1 ? 10 : 1;
		show_step();
		return;
	} else if (h == RATE_KEY(3))
		Q5_U8(RATE) = !Q5_U8(RATE);
	else if (!h)
		Q5_U8(RATE) = 1;
	else
		return;
	q5_menu_10_refresh();
}
