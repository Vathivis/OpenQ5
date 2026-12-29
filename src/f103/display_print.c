#include "display_print.h"
#include "display_print_io.h"
#include "display_widgets.h"
#include "display_dialog_io.h"
#include "display_menu.h"
#include "thermal_channels.h"
#include "runtime.h"
#include "numbers.h"
#ifdef OPENQ5_PANEL_TEMPERATURES
#include "panel_temperature.h"
#endif

enum {
	PRINT = 0x2000c828, HOURS = PRINT, MINUTES = PRINT + 2, SECONDS = PRINT + 3,
	RUNNING = PRINT + 5, LAST_SECOND = PRINT + 8, FAN_FRAME = PRINT + 9,
	TOOL_COUNT = 0x2000a4bc, HAS_BED = 0x2000a4bd, THERMISTORS = 0x20001724,
	ACTIVE_TOOL = 0x20001748, BED_TARGET = 0x200016d8
};
#ifdef OPENQ5_INSPECTION_PANEL
#include "../independent/inspection_resources.h"
#define FORMAT(offset) openq5_inspection_text(offset)
#else
#define FORMAT(offset) ((const uint8_t *)Q5_RESOURCE(offset))
#endif
#define WIDGET(offset) Q5_HANDLE(PRINT + (offset))

void q5_poll_ui_event(int inherited) {
	const uintptr_t queue = 0x2000cc90;
	int head = (int8_t)Q5_U8(queue + 40);
	if (head == (int8_t)Q5_U8(queue + 41))
		return;
	int action = (int16_t)Q5_U16(queue + 2 * head);
	Q5_U8(queue + 40) = head == 19 ? 0 : head + 1;
	if (action != -1)
		q5_ui_action(0x2000bea0, action, inherited);
}

void q5_print_time_reset(void) {
	Q5_U16(HOURS) = 0;
	Q5_U8(MINUTES) = 0;
	Q5_U8(SECONDS) = 0;
	Q5_U8(PRINT + 4) = 0;
}

void q5_print_time_start(void) {
	Q5_U8(RUNNING) = 1;
}

void q5_print_time_stop(void) {
	Q5_U8(RUNNING) = 0;
}

void q5_print_time_label(void) {
	if ((int8_t)Q5_U8(SECONDS) >= 60) {
		Q5_U8(SECONDS) = 0;
		if (++Q5_U8(MINUTES) >= 60) {
			Q5_U8(MINUTES) = 0;
			++Q5_U16(HOURS);
		}
	}
	if (Q5_U8(Q5_MENU_ID) != 3)
		return;
	if (Q5_U8(LAST_SECOND) != (int8_t)Q5_U8(SECONDS)) {
		uint8_t text[32] = {0};
		q5_caption_foreground(WIDGET(14), Q5_U32(Q5_UI + 16));
		q5_caption_background(WIDGET(14), Q5_U32(Q5_UI + 12));
		int hours = Q5_U16(HOURS), minutes = Q5_U8(MINUTES), seconds = (int8_t)Q5_U8(SECONDS);
		q5_format(text, FORMAT(0x2ea94), hours / 10, hours % 10, minutes / 10, minutes % 10,
			seconds / 10, seconds % 10, q5_float_to_double(Q5_F32(0x20001ff8)));
		q5_caption_text(WIDGET(14), text);
	}
	Q5_U8(LAST_SECOND) = Q5_U8(SECONDS);
}

static void format_tool(uint8_t *text, uintptr_t reading) {
	float value = Q5_F32(reading);
#ifdef OPENQ5_PANEL_TEMPERATURES
	int current = openq5_panel_degrees(value);
	int target = q5_float_to_int(Q5_F32(reading + 4));
#else
	float fraction = value - q5_int_to_float(q5_float_to_int(value));
	// Stock increments the stored reading, including its fractional part.
	if (fraction >= 0.5f)
		Q5_F32(reading) = 1.0f + value;
	int target = q5_float_to_int(Q5_F32(reading + 4));
	int current = q5_float_to_int(Q5_F32(reading));
#endif
	q5_format(text, FORMAT(0x2eab0), current, target);
}

void q5_print_tool_labels(void) {
	uint8_t text[33] = {0};
	uintptr_t sensor[2] = {Q5_U32(THERMISTORS), Q5_U32(THERMISTORS + 4)};
	int dual = Q5_U8(TOOL_COUNT) == 2;
	q5_text_background(Q5_U32(Q5_UI + 28));
	if (dual) {
		for (int i = 0; i < 2; ++i) {
			if (Q5_F32(sensor[i] + 8) == 5000.0f)
				continue;
			int x = i ? 88 : 10;
			q5_fill_bytes(text, 30, ' ');
			q5_draw_text_at(text, x, 220);
			format_tool(text, sensor[i] + 8);
			q5_draw_text_at(text, x, 220);
			Q5_U32(Q5_UI + 64 + 4 * i) = Q5_U32(sensor[i] + 12);
		}
	} else {
		q5_fill_bytes(text, 30, ' ');
		format_tool(text, Q5_U32(ACTIVE_TOOL) + 56);
		q5_set_label(WIDGET(40), text);
		uintptr_t tool = Q5_U32(ACTIVE_TOOL);
		Q5_U32(Q5_UI + 64 + 4 * Q5_U8(tool)) = Q5_U32(tool + 60);
	}
}

void q5_print_fan_label(void) {
	if (Q5_U8(0x2000ce08 + Q5_U8(0x2000a5d5))) {
		++Q5_U8(FAN_FRAME);
		q5_button_image(WIDGET(88), Q5_RESOURCE(Q5_U8(FAN_FRAME) & 1 ? 0x2eab8 : 0x2ea7c), 0);
	}
	uint8_t text[32] = {0};
	q5_fill_bytes(text, 30, ' ');
	q5_format(text, FORMAT(0x2e9e4), Q5_U8(Q5_UI + 0x71));
	q5_set_label(WIDGET(88), text);
}

void q5_print_bed_label(void) {
	if (Q5_U8(HAS_BED) != 1)
		return;
	uint8_t text[32] = {0};
	q5_fill_bytes(text, 30, ' ');
	float temperature = q5_bed_temperature();
	int target = q5_float_to_int(Q5_F32(BED_TARGET));
	q5_format(text, FORMAT(0x2eab0), q5_float_to_int(temperature), target);
	q5_set_label(WIDGET(64), text);
	Q5_U32(Q5_UI + 72) = Q5_U32(BED_TARGET);
}

void q5_print_progress(void) {
	uint64_t scaled = (uint64_t)Q5_U32(0x20009540) * 100;
	uint32_t total = Q5_U32(0x2000953c);
	// The zero divisor path at 0x58970 returns with the dividend intact.
	int percent = (int32_t)(total ? scaled / total : scaled);
	if (percent < 1 || Q5_U8(Q5_MENU_ID) != 3)
		return;
	q5_progress_value(WIDGET(12), percent);
#ifndef OPENQ5_INSPECTION_PANEL
	if (percent == 100 && Q5_U8(RUNNING)) {
		q5_print_time_stop();
		q5_button_image(WIDGET(16), Q5_RESOURCE(0x2eacc), 0);
		menu_bitmap(WIDGET(16));
	}
#endif
}
