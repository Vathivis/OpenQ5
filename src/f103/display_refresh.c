#include "display_refresh.h"
#include "display_refresh_io.h"
#include "display_choices.h"
#include "display_draw.h"
#include "display_menu.h"
#include "display_print.h"
#include "numbers.h"
#include "single.h"
#include "travel.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "inspection_panel.h"
#include "../independent/inspection_resources.h"
#endif
#ifdef OPENQ5_PANEL_TEMPERATURES
#include "panel_temperature.h"
#endif

enum {
	REFRESH = Q5_MENU_ID - 1, HOME_READY = Q5_MENU_ID + 1,
	ACTIVE_TOOL = 0x20001748, TOOL_COUNT = 0x2000a4bc,
	ACTIVITY = 0x200028a8, ELAPSED = ACTIVITY + 2, LEVEL_PENDING = 0x2000cbb6
};

void q5_text_clear_tail(void) {
	int base = q5_text_baseline();
	int top = (int16_t)Q5_U16(Q5_DRAW + 0x24) - base;
	int height = Q5_U8(Q5_U32(Q5_DRAW + 0x18) + 0x15);
	q5_clear_area((int16_t)Q5_U16(Q5_DRAW + 0x22), top, 4000, top + height - 1);
}

void q5_text_at_clear(const uint8_t *text, int x, int y) {
	q5_draw_text_at(text, x, y);
	q5_text_clear_tail();
}

static void activity_label(unsigned offset) {
#ifdef OPENQ5_INSPECTION_PANEL
	q5_text_at_clear(openq5_panel_activity(openq5_inspection_text(offset)), 220, 0);
#else
	q5_text_at_clear((const uint8_t *)Q5_RESOURCE(offset), 220, 0);
#endif
}

void q5_print_activity(void) {
	if (Q5_U16(ELAPSED) < 1000)
		return;
	Q5_U16(ELAPSED) = 0;
	switch (Q5_U8(ACTIVITY)) {
	case 1:
		activity_label(0x49cd0);
		activity_label(0x49cd8);
		++Q5_U8(ACTIVITY);
		break;
	case 2:
		activity_label(0x49ce4);
		++Q5_U8(ACTIVITY);
		break;
	case 3:
		activity_label(0x49cf0);
		Q5_U8(ACTIVITY) = 1;
		break;
	default:
		activity_label(0x49cf0);
		break;
	}
}

static void remember_tool(int index, int select) {
	if (select) {
		q5_select_extruder(index);
		Q5_U8(Q5_U32(ACTIVE_TOOL)) = index;
	}
	uintptr_t reading = Q5_U32(ACTIVE_TOOL) + 56;
	float value = Q5_F32(reading);
#ifdef OPENQ5_PANEL_TEMPERATURES
	Q5_F32(Q5_UI + 0x34 + 4 * index) = q5_int_to_float(openq5_panel_degrees(value));
#else
	float fraction = q5_float_subtract(value, q5_int_to_float(q5_float_to_int(value)));
	if (fraction >= 0.5f)
		Q5_F32(reading) = q5_float_add(1, value);
	Q5_U32(Q5_UI + 0x34 + 4 * index) = Q5_U32(reading);
#endif
}

static void home_page(void) {
	// Only the home page treats any nonzero request as pending.
	if (Q5_U8(REFRESH)) {
		Q5_U8(REFRESH) = 0;
		q5_home_tool_labels();
		q5_home_bed_label();
	}
	q5_home_fan_frame();
	q5_home_fan_label();
	q5_home_message();
	if (Q5_U8(HOME_READY) != 1) {
		Q5_U8(HOME_READY) = 1;
		int dual = (int8_t)Q5_U8(TOOL_COUNT) == 2;
		if (dual)
			remember_tool(1, 1);
		remember_tool(0, dual);
	}
}

static int pending(void) {
	if (Q5_U8(REFRESH) != 1)
		return 0;
	Q5_U8(REFRESH) = 0;
	return 1;
}

static void print_page(void) {
	if (pending()) {
		q5_print_tool_labels();
		q5_print_bed_label();
	}
	q5_print_progress();
	q5_print_fan_label();
	if (Q5_U8(Q5_UI + 0x1d8) == 1)
		q5_print_activity();
	else
		activity_label(0x2e0d0);
}

void q5_refresh_screen(void) {
	switch ((int8_t)Q5_U8(Q5_MENU_ID)) {
	case 1: home_page(); break;
	case 3: print_page(); break;
	case 4: q5_menu_04_refresh(); break;
	case 5:
		if (pending())
			q5_menu_05_labels();
		q5_menu_05_progress();
		break;
	case 6: if (pending()) q5_menu_06_refresh(); break;
	case 7: if (pending()) q5_menu_07_refresh(); break;
	case 8: if (pending()) q5_menu_08_refresh(); break;
	case 9: if (pending()) q5_menu_09_refresh(); break;
	case 21: q5_dialog_refresh(); break;
	case 22: q5_network_status(); break;
	case 23: q5_menu_23_refresh(); break;
	case 28: if (pending()) q5_menu_28_refresh(); break;
	case 29:
		if (Q5_U16(LEVEL_PENDING) == 1) {
			Q5_U16(LEVEL_PENDING) = 0;
			q5_level_refresh();
		}
		break;
	case 30: q5_menu_30_refresh(); break;
	case 32:
		q5_menu_32_tool();
		q5_menu_32_bed();
		break;
	case 33: if (pending()) q5_menu_33_refresh(); break;
	case 34: if (pending()) q5_menu_34_refresh(); break;
	}
	q5_print_time_label();
}
