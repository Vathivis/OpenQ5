#include "display_jog.h"
#include "display_actions.h"
#include "display_dialog_io.h"
#include "display_grid.h"
#include "display_navigation.h"
#include "numbers.h"

enum {
	AXIS = 0x2000c628, WINDOW = AXIS + 2, CAPTION = AXIS + 4, FIRST = AXIS + 12,
	INCREASE = FIRST, DECREASE = FIRST + 24, STEP = FIRST + 48, BACK = FIRST + 72,
	CHANGE_AXIS = FIRST + 96, DISTANCE = Q5_UI + 0x80, LABEL = 0x2000aaec,
	POSITION = 0x20001ff0, STATE = 0x20009a24
};

void q5_menu_04_refresh(void) {
	uint8_t text[20];
	for (int axis = 0; axis < 3; ++axis) {
		double position = q5_float_to_double(Q5_F32(POSITION + 4 * axis));
		q5_format(text, (const uint8_t *)Q5_RESOURCE(0x487dc + axis * 8), position);
		q5_caption_text(Q5_HANDLE(CAPTION + 2 * axis), text);
	}
}

void q5_menu_04_axis(void) {
	int axis = Q5_U8(AXIS);
	if (axis > 1)
		axis = 2;
	q5_button_image(Q5_HANDLE(CHANGE_AXIS), Q5_RESOURCE(0x487f4 + 16 * axis), 1);
	menu_bitmap(Q5_HANDLE(CHANGE_AXIS));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(Q5_HANDLE(INCREASE), Q5_STRING(LABEL + 4 + 8 * axis));
		q5_set_label(Q5_HANDLE(DECREASE), Q5_STRING(LABEL + 8 + 8 * axis));
		q5_set_label(Q5_HANDLE(CHANGE_AXIS), Q5_STRING(LABEL + 44 + 4 * axis));
	}
}

static void show_step(void) {
	float step = __builtin_fabsf(Q5_F32(DISTANCE));
	int tenths = q5_float_to_int(q5_float_multiply(10.0f, step));
	unsigned image, label;
	switch (tenths) {
	case 1: image = 0x48824; label = 28; break;
	case 10: image = 0x4883c; label = 32; break;
	case 100: image = 0x48850; label = 36; break;
	default: return;
	}
	q5_button_image(Q5_HANDLE(STEP), Q5_RESOURCE(image), 0);
	if (Q5_U8(Q5_LABELS))
		q5_set_label(Q5_HANDLE(STEP), Q5_STRING(LABEL + label));
}

static int button(int x, int y, int id) {
	return q5_button_create(x, y, 78, 104, Q5_HANDLE(WINDOW), 2, 0, id);
}

void q5_menu_04(void) {
	grid_begin(WINDOW, 4, 0x47fc4, 0);
	Q5_U16(INCREASE) = button(0, 0, 103);
	Q5_U16(DECREASE) = button(240, 0, 107);
	Q5_U16(STEP) = button(80, 105, 108);
	Q5_U16(BACK) = button(240, 105, 109);
	Q5_U16(CHANGE_AXIS) = button(0, 105, 110);
	for (int axis = 0; axis < 3; ++axis) {
		int align = axis == 0 ? 6 : axis == 1 ? 14 : 2;
		Q5_U16(CAPTION + 2 * axis) = q5_caption_create(80, 35 * axis, 158, 35, Q5_HANDLE(WINDOW),
			2, align, 354, (const uint8_t *)Q5_RESOURCE(0x48654));
	}
	for (int axis = 0; axis < 3; ++axis) {
		q5_caption_foreground(Q5_HANDLE(CAPTION + 2 * axis), Q5_U32(Q5_UI + 8));
		q5_caption_background(Q5_HANDLE(CAPTION + 2 * axis), Q5_U32(Q5_UI + 4));
	}
	q5_button_image(Q5_HANDLE(INCREASE), Q5_RESOURCE(0x487ac), 1);
	q5_button_image(Q5_HANDLE(DECREASE), Q5_RESOURCE(0x487bc), 1);
	q5_button_image(Q5_HANDLE(BACK), Q5_RESOURCE(0x487cc), 0);
	for (int i = 0; i < 4; ++i)
		menu_bitmap(Q5_HANDLE(FIRST + 24 * i));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(Q5_HANDLE(INCREASE), Q5_STRING(LABEL + 20));
		q5_set_label(Q5_HANDLE(DECREASE), Q5_STRING(LABEL + 24));
		q5_set_label(Q5_HANDLE(STEP), Q5_STRING(LABEL + 28));
		q5_set_label(Q5_HANDLE(BACK), Q5_STRING(0x2000aaac));
	}
	show_step();
	q5_menu_04_axis();
	q5_menu_04_refresh();
}

void q5_menu_04_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	int h = message->source;
	if (!h) {
		if (Q5_U8(STATE) != 4) {
			Q5_U32(DISTANCE) &= 0x7fffffffu;
			q5_menu_enqueue(1005);
		}
	} else if (h == Q5_HANDLE(INCREASE) || h == Q5_HANDLE(DECREASE)) {
		if (Q5_U8(STATE) != 4) {
			uint32_t magnitude = Q5_U32(DISTANCE) & 0x7fffffffu;
			Q5_U32(DISTANCE) = h == Q5_HANDLE(INCREASE) ? magnitude : magnitude | 0x80000000u;
			int axis = Q5_U8(AXIS);
			q5_menu_enqueue(axis == 0 ? 1005 : axis == 1 ? 1006 : 1007);
		}
		q5_menu_04_refresh();
	} else if (h == Q5_HANDLE(BACK)) {
		Q5_U8(Q5_MENU_FROM) = 4;
		q5_menu_close_04();
		q5_menu_back();
	} else if (h == Q5_HANDLE(STEP)) {
		// Stock truncates to a whole unit before the wrap test.
		unsigned amount = (unsigned)q5_float_to_int(Q5_F32(DISTANCE)) * 10u;
		if (amount == 100 || amount == 0u - 100)
			Q5_F32(DISTANCE) = 0.1f;
		else
			Q5_F32(DISTANCE) = q5_float_multiply(Q5_F32(DISTANCE), 10.0f);
		show_step();
	} else if (h == Q5_HANDLE(CHANGE_AXIS)) {
		unsigned axis = Q5_U8(AXIS);
		Q5_U8(AXIS) = axis < 2 ? axis + 1 : 0;
		q5_menu_04_axis();
	}
}
