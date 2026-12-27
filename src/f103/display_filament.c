#include "display_filament.h"
#include "display_adjust.h"
#include "display_job.h"
#include "numbers.h"
#include "runtime.h"
#include "single_runtime.h"
#include "thermal_targets.h"

enum {
	FLAGS = 0x2000c898, BUSY = FLAGS + 2, WINDOW = FLAGS + 4, TEMPERATURE = FLAGS + 6,
	LABEL = 0x2000aa4c, LIVE = 0x20009a24, PENDING = 0x2000288d,
	SELECT = Q5_UI + 108, PREVIOUS = SELECT + 1, SAVED = Q5_UI + 104,
	TOOLS = 0x2000a4bc, ACTIVE = 0x20001748, SENSORS = 0x20001724
};
#define BUTTON(i) grid_handle(WINDOW, i)
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

void q5_menu_28_refresh(void) {
	uint8_t text[32] = {0};
	adjust_color(TEMPERATURE);
	int tool = (int8_t)Q5_U8(SELECT);
	uintptr_t sensor = Q5_U32(SENSORS + 4 * tool);
	uintptr_t slot = Q5_UI + 52 + 4 * tool;
	Q5_U32(slot) = Q5_U32(sensor + 8);
	q5_format(text, TOKEN(0x4d4f4), tool + 1, q5_float_to_int(Q5_F32(slot)),
		q5_float_to_int(Q5_F32(sensor + 12)));
	q5_caption_text(Q5_HANDLE(TEMPERATURE), text);
}

static void show_tool(void) {
	q5_menu_28_refresh();
	int second = Q5_U8(SELECT) == 1;
	grid_image(WINDOW, 2, second ? 0x4d500 : 0x4d510, 0);
	menu_bitmap(BUTTON(2));
	if (Q5_U8(Q5_LABELS))
		grid_label(WINDOW, 2, LABEL + (second ? 16 : 12));
}

void q5_menu_28(void) {
	grid_begin(WINDOW, 28, 0x4cd34, 0);
	grid_add(WINDOW, 0, 0, q5_widget_id());
	grid_add(WINDOW, 1, 3, q5_widget_id());
	grid_add(WINDOW, 2, 4, 303);
	grid_add(WINDOW, 3, 7, q5_widget_id());
	grid_image(WINDOW, 0, 0x4d4c0, 1);
	grid_image(WINDOW, 1, 0x4d4cc, 1);
	grid_image(WINDOW, 3, 0x4d4d8, 0);
	menu_bitmap(BUTTON(0));
	menu_bitmap(BUTTON(1));
	menu_bitmap(BUTTON(3));
	if (Q5_U8(Q5_LABELS)) {
		grid_label(WINDOW, 0, LABEL + 4);
		grid_label(WINDOW, 1, LABEL + 8);
		grid_label(WINDOW, 3, 0x2000aaac);
	}
	int h = q5_caption_create(80, 0, 158, 52, Q5_HANDLE(WINDOW), 2, 0, 354, TOKEN(0x4d4e8));
	Q5_U16(TEMPERATURE) = h;
	q5_caption_align(h, 14);
	show_tool();
}

static void close_page(void) {
	Q5_U8(Q5_MENU_FROM) = 28;
	menu_close(WINDOW);
}

static void leave(void) {
	if (!Q5_U8(LIVE))
		Q5_U32(Q5_U32(ACTIVE) + 60) = Q5_U32(SAVED);
	Q5_U32(SAVED) = 0;
	close_page();
	if (!Q5_U8(LIVE)) {
		q5_menu_back();
	} else {
		if (Q5_U8(TOOLS) == 2 && Q5_U8(PREVIOUS) <= 1)
			q5_menu_enqueue(1128 + Q5_U8(PREVIOUS));
		q5_menu_06();
	}
}

static void show_busy(void) {
	// Stock uses a zero caption handle, including the 80 spaces before
	// the formatted value. The caption setter ignores that handle.
	uint8_t text[80];
	q5_caption_foreground(0, Q5_U32(Q5_UI + 16));
	q5_caption_background(0, Q5_U32(Q5_UI + 12));
	q5_fill_bytes(text, sizeof(text), ' ');
	q5_caption_text(0, text);
	q5_format(text, Q5_STRING(LABEL + (Q5_U8(BUSY) == 1 ? 32 : 28)));
	q5_caption_text(0, text);
}

static void feed(int retract) {
	if (Q5_U8(LIVE) == 4)
		return;
	if (Q5_U8(BUSY) == 1) {
		show_busy();
		return;
	}
	Q5_U8(PENDING) = 1;
	Q5_U8(FLAGS + retract) = 1;
	float value = Q5_F32(Q5_U32(ACTIVE) + 56);
	uintptr_t target = Q5_UI + 0xb0 + 4 * retract;
	int ready = 0;
	if (!(q5_float_reverse_flags(value, 0) & 0x20000000u)) {
		uint32_t current = q5_float_to_int(value);
		uint32_t set = Q5_U32(target);
		ready = current - set < 2 || set < current;
	}
	close_page();
	if (ready) {
		q5_dialog_screen(retract ? 14 : 8);
	} else {
		q5_dialog_screen(retract ? 11 : 7);
		int tool = (int8_t)Q5_U8(SELECT);
		float desired = q5_uint_to_float(Q5_U32(target));
		Q5_F32(Q5_UI + 64 + 4 * tool) = desired;
		q5_set_hotend_target(desired, (uint8_t)tool, 0, 0);
	}
}

void q5_menu_28_event(Q5Message *message) {
	if (!adjust_release(message, 80, 0, 236, 103))
		return;
	int h = message->source;
	if (h == BUTTON(3))
		leave();
	else if (h == BUTTON(0))
		feed(0);
	else if (h == BUTTON(1))
		feed(1);
	else if (h == BUTTON(2)) {
		if (Q5_U8(TOOLS) == 2 && Q5_U8(SELECT) <= 1) {
			int next = !Q5_U8(SELECT);
			q5_menu_enqueue(1128 + next);
			Q5_U8(SELECT) = next;
		}
		show_tool();
	}
}
