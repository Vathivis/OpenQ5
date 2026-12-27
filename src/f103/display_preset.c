#include "display_preset.h"
#include "display_adjust.h"
#include "numbers.h"
#include "thermal_channels.h"

enum {
	WINDOW = 0x2000ca2c, TOOL_VALUE = WINDOW + 2, BED_VALUE = WINDOW + 4,
	BACK = WINDOW + 8, PREHEAT = WINDOW + 32, COOL = WINDOW + 56,
	TOOL = Q5_UI + 108, FAN = Q5_UI + 113, SENSORS = 0x20001724,
	TOOL_TARGET = Q5_UI + 76, BED_TARGET = Q5_UI + 84, PRESETS = Q5_UI + 88
};
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

void q5_menu_32_tool(void) {
	uint8_t text[32] = {0};
	adjust_color(TOOL_VALUE);
	int index = (int8_t)Q5_U8(TOOL);
	uintptr_t sensor = Q5_U32(SENSORS + 4 * index);
	uintptr_t saved = Q5_UI + 52 + 4 * index;
	if (Q5_F32(sensor + 8) != 5000.0f)
		Q5_U32(saved) = Q5_U32(sensor + 8);
	q5_format(text, TOKEN(0x48eec), index + 1, q5_float_to_int(Q5_F32(saved)),
		q5_float_to_int(Q5_F32(TOOL_TARGET + 4 * index)));
	q5_caption_text(Q5_HANDLE(TOOL_VALUE), text);
}

void q5_menu_32_bed(void) {
	uint8_t text[32] = {0};
	adjust_color(BED_VALUE);
	float target = Q5_F32(BED_TARGET);
	q5_format(text, TOKEN(0x48ef8), q5_float_to_int(q5_bed_temperature()), q5_float_to_int(target));
	q5_caption_text(Q5_HANDLE(BED_VALUE), text);
}

static void refresh(void) {
	q5_menu_32_tool();
	q5_menu_32_bed();
}

static void button(uintptr_t slot, int x, int y) {
	Q5_U16(slot) = q5_button_create(x, y, 78, 104, Q5_HANDLE(WINDOW), 2, 0, q5_widget_id());
}

static void caption(uintptr_t slot, int y, int align) {
	int h = q5_caption_create(80, y, 158, 35, Q5_HANDLE(WINDOW), 2, 0, 353, TOKEN(0x48ea8));
	Q5_U16(slot) = h;
	q5_caption_align(h, align);
}

void q5_menu_32(void) {
	grid_begin(WINDOW, 32, 0x48864, 0);
	button(PREHEAT, 0, 0);
	button(COOL, 0, 105);
	button(BACK, 240, 105);
	caption(TOOL_VALUE, 0, 6);
	caption(BED_VALUE, 35, 14);
	q5_button_image(Q5_HANDLE(PREHEAT), Q5_RESOURCE(0x48eb8), 1);
	q5_button_image(Q5_HANDLE(COOL), Q5_RESOURCE(0x48ecc), 1);
	q5_button_image(Q5_HANDLE(BACK), Q5_RESOURCE(0x48edc), 0);
	menu_bitmap(Q5_HANDLE(PREHEAT));
	menu_bitmap(Q5_HANDLE(COOL));
	menu_bitmap(Q5_HANDLE(BACK));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(Q5_HANDLE(PREHEAT), TOKEN(0x48e70));
		q5_set_label(Q5_HANDLE(COOL), Q5_STRING(0x2000ae2c));
		q5_set_label(Q5_HANDLE(BACK), Q5_STRING(0x2000aaac));
	}
	refresh();
}

void q5_menu_32_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	int h = message->source;
	if (h == Q5_HANDLE(BACK)) {
		Q5_U8(Q5_MENU_FROM) = 32;
		q5_menu_close_32();
		q5_menu_back();
		return;
	}
	uintptr_t target = TOOL_TARGET + 4 * (int8_t)Q5_U8(TOOL);
	// The zero source selects the first preset. Only the second one
	// receives a button during construction of this stock screen.
	if (h == Q5_HANDLE(PREHEAT) || !h) {
		uintptr_t data = PRESETS + (h == Q5_HANDLE(PREHEAT) ? 8 : 0);
		Q5_U32(target) = Q5_U32(data);
		Q5_U32(BED_TARGET) = Q5_U32(data + 4);
		q5_menu_enqueue(5006);
	} else if (h == Q5_HANDLE(COOL)) {
		Q5_U32(target) = 0;
		Q5_U32(BED_TARGET) = 0;
		Q5_U8(FAN) = 255;
		q5_menu_enqueue(5007);
	} else {
		return;
	}
	refresh();
}
