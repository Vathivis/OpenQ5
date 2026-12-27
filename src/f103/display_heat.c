#include "display_heat.h"
#include "display_adjust.h"
#include "numbers.h"
#include "single.h"
#include "thermal_channels.h"

enum {
	WINDOW = 0x2000c590, VALUE = WINDOW + 2, TITLE = WINDOW + 4, LABEL = 0x2000ab58,
	TOOL = Q5_UI + 0x6c, PREVIOUS = TOOL + 1, BED = TOOL + 2, STEP = TOOL + 3,
	SENSORS = 0x20001724, TOOLS = 0x2000a4bc, HAS_BED = 0x2000a4bd,
	MAX_NOZZLE = 0x2000a4b4, MAX_BED = 0x2000a4b8
};
#define BUTTON(index) adjust_handle(WINDOW, index)
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

static uintptr_t target(int bed) {
	int from = Q5_U8(Q5_MENU_FROM);
	uintptr_t group = Q5_UI + (from == 1 || from == 31 ? 0x4c : 0x40);
	return group + (bed ? 8 : 4 * (int8_t)Q5_U8(TOOL));
}

void q5_menu_09_refresh(void) {
	uint8_t number[32] = {0}, title[12];
	adjust_color(VALUE);
	adjust_color(TITLE);
	float current, set;
	if (!Q5_U8(BED)) {
		int tool = (int8_t)Q5_U8(TOOL);
		uintptr_t sensor = Q5_U32(SENSORS + 4 * tool);
		uintptr_t saved = Q5_UI + 52 + 4 * tool;
		if (Q5_F32(sensor + 8) != 5000.0f)
			Q5_U32(saved) = Q5_U32(sensor + 8);
		q5_format(title, TOKEN(0x51e6c), tool + 1);
		set = Q5_F32(target(0));
		current = Q5_F32(saved);
	} else {
		q5_format(title, TOKEN(0x51e70));
		set = Q5_F32(target(1));
		current = q5_bed_temperature();
	}
	q5_format(number, TOKEN(0x51f3c), q5_float_to_int(current), q5_float_to_int(set));
	q5_caption_text(Q5_HANDLE(TITLE), title);
	q5_caption_text(Q5_HANDLE(VALUE), number);
}

static void show_source(void) {
	unsigned image, label;
	if (Q5_U8(BED)) {
		if (Q5_U8(HAS_BED) != 1)
			return;
		image = 0x51f64;
		label = 24;
	} else if (Q5_U8(TOOL) == 1) {
		image = 0x51f44;
		label = 20;
	} else {
		image = 0x51f54;
		label = 16;
	}
	q5_button_image(BUTTON(2), Q5_RESOURCE(image), 0);
	menu_bitmap(BUTTON(2));
	if (Q5_U8(Q5_LABELS))
		q5_set_label(BUTTON(2), Q5_STRING(LABEL + label));
}

static void show_step(void) {
	if (Q5_U8(Q5_UI) != 1)
		return;
	int step = Q5_U8(STEP);
	int index = step == 1 ? 0 : step == 5 ? 1 : step == 10 ? 2 : -1;
	if (index >= 0) {
		q5_button_image(BUTTON(3), Q5_RESOURCE(0x51ef4 + index * 24), 0);
		if (Q5_U8(Q5_LABELS))
			q5_set_label(BUTTON(3), Q5_STRING(LABEL + 32 + index * 4));
	}
}

void q5_menu_09(void) {
	static const int ids[] = {0, 0, 303, 304, 0, 306};
	grid_begin(WINDOW, 9, 0x513a8, 0);
	for (int i = 0; i < 6; ++i)
		adjust_button(WINDOW, i, ids[i]);
	q5_button_image(BUTTON(0), Q5_RESOURCE(0x51eac), 1);
	q5_button_image(BUTTON(1), Q5_RESOURCE(0x51eb8), 1);
	q5_button_image(BUTTON(4), Q5_RESOURCE(0x51ec4), 0);
	q5_button_image(BUTTON(5), Q5_RESOURCE(0x51ed4), 0);
	for (int i = 0; i < 6; ++i)
		if (i != 2)
			menu_bitmap(BUTTON(i));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(BUTTON(0), Q5_STRING(LABEL + 8));
		q5_set_label(BUTTON(1), Q5_STRING(LABEL + 12));
		q5_set_label(BUTTON(4), Q5_STRING(LABEL + 28));
		q5_set_label(BUTTON(5), Q5_STRING(0x2000aaac));
	}
	int handle = q5_caption_create(80, 0, 158, 35, Q5_HANDLE(WINDOW), 2, 0, 353, TOKEN(0x51ee4));
	Q5_U16(TITLE) = handle;
	q5_caption_align(handle, 6);
	handle = q5_caption_create(80, 35, 158, 35, Q5_HANDLE(WINDOW), 2, 0, 353, TOKEN(0x51ee4));
	Q5_U16(VALUE) = handle;
	q5_caption_align(handle, 14);
	q5_menu_09_refresh();
	show_source();
	show_step();
}

static void select_source(void) {
	if (!Q5_U8(BED)) {
		if (Q5_U8(TOOLS) == 2 && !Q5_U8(TOOL)) {
			q5_menu_enqueue(1129);
			Q5_U8(TOOL) = 1;
		} else if (Q5_U8(HAS_BED) == 1) {
			Q5_U8(BED) = 1;
		} else if (Q5_U8(TOOLS) == 2) {
			q5_menu_enqueue(1128);
			Q5_U8(TOOL) = 0;
		}
	} else if (Q5_U8(BED) == 1) {
		Q5_U8(BED) = 0;
		Q5_U8(TOOL) = 0;
		q5_menu_enqueue(1128);
	}
	q5_menu_09_refresh();
	show_source();
}

static void edit_target(int down) {
	int bed = Q5_U8(BED) != 0;
	if (bed && Q5_U8(HAS_BED) != 1)
		return;
	uintptr_t slot = target(bed);
	float old = Q5_F32(slot);
	float step = q5_int_to_float((int8_t)Q5_U8(STEP));
	float value = down ? q5_float_subtract(old, step) : q5_float_add(step, old);
	if (value <= 0.0f)
		value = 0.0f;
	else if (!down) {
		float limit = Q5_F32(bed ? MAX_BED : MAX_NOZZLE);
		if (value >= limit)
			value = limit;
	}
	Q5_F32(slot) = value;
	q5_menu_enqueue((bed ? 110 : 108) + down);
}

static void clear_tool(int tool) {
	Q5_U32(Q5_UI + 76 + 4 * tool) = 0;
	Q5_U32(Q5_UI + 64 + 4 * tool) = 0;
}

static void off(void) {
	if (Q5_U8(BED)) {
		q5_menu_enqueue(1081);
		clear_tool(2);
		return;
	}
	int tool = (int8_t)Q5_U8(TOOL);
	clear_tool(tool);
	if (Q5_U8(TOOLS) == 2) {
		if (tool == 0 || tool == 1)
			q5_menu_enqueue(1082 + tool);
		clear_tool(tool);
	} else {
		q5_menu_enqueue(1082);
		clear_tool(0);
	}
}

void q5_menu_09_event(Q5Message *message) {
	if (!adjust_release(message, 80, 0, 236, 103))
		return;
	int h = message->source;
	if (h == BUTTON(2)) {
		select_source();
		return;
	}
	if (h == BUTTON(0) || h == BUTTON(1)) {
		edit_target(h != BUTTON(0));
	} else if (h == BUTTON(3)) {
		int step = Q5_U8(STEP);
		if (step == 1 || step == 5 || step == 10)
			Q5_U8(STEP) = step == 1 ? 5 : step == 5 ? 10 : 1;
		show_step();
		return;
	} else if (h == BUTTON(4)) {
		off();
	} else if (h == BUTTON(5)) {
		q5_menu_close_09();
		q5_menu_back();
		if (Q5_U8(TOOLS) == 2 && Q5_U8(PREVIOUS) <= 1)
			q5_menu_enqueue(1128 + Q5_U8(PREVIOUS));
		return;
	} else {
		return;
	}
	q5_menu_09_refresh();
}
