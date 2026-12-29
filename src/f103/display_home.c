#include "display_home.h"
#include "display_assets.h"
#include "display_choices.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_grid.h"
#include "display_navigation.h"
#include "display_navigation_io.h"
#include "numbers.h"
#include "runtime.h"
#include "single.h"
#include "thermal_channels.h"
#ifdef OPENQ5_PANEL_TEMPERATURES
#include "panel_temperature.h"
#endif

enum {
	HOME = 0x2000c9c8, LABEL = 0x2000ab24, SENSORS = 0x20001724, ACTIVE = 0x20001748,
	TOOLS = 0x2000a4bc, HAS_BED = 0x2000a4bd, FAN = Q5_UI + 0x71,
	FRAME = 0x2000ce82, IMAGE_DATA = 0x200028b8, SMALL = 0x20002818, LARGE = 0x20002804
};
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))
#ifdef OPENQ5_FILE_PANEL
#include "card_job.h"
#include "command_queue.h"
#endif
#if defined(OPENQ5_FILE_PANEL) || defined(OPENQ5_SIMULATED_BOARD)
#include "card_browser.h"
#endif
#ifdef OPENQ5_SIMULATED_BOARD
#include "simulated_stop.h"
#include "sd_print_state.h"
#endif
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
#define TEMPERATURE_FORMAT ((const uint8_t *)"%d/%d")
#else
#define TEMPERATURE_FORMAT TOKEN(0x25884)
#endif

static void blank(uint8_t *text, int x, int y) {
	q5_fill_bytes(text, 30, ' ');
	q5_draw_text_at(text, x, y);
}

static void tool_label(uint8_t *text, uintptr_t reading, int x, int y) {
	blank(text, x, y);
	float current = Q5_F32(reading);
#ifdef OPENQ5_PANEL_TEMPERATURES
	int shown = openq5_panel_degrees(current);
	int target = q5_float_to_int(Q5_F32(reading + 4));
#else
	if (q5_float_subtract(current, q5_int_to_float(q5_float_to_int(current))) >= 0.5f)
		Q5_F32(reading) = q5_float_add(1.0f, current);
	int target = q5_float_to_int(Q5_F32(reading + 4));
	int shown = q5_float_to_int(Q5_F32(reading));
#endif
	q5_format(text, TEMPERATURE_FORMAT, shown, target);
	q5_draw_text_at(text, x, y);
}

void q5_home_tool_labels(void) {
	uint8_t text[32] = {0};
	uintptr_t sensor[2] = {Q5_U32(SENSORS), Q5_U32(SENSORS + 4)};
	int dual = Q5_U8(TOOLS) == 2;
	q5_text_background(Q5_U32(Q5_UI + 28));
	if (dual) {
		for (int index = 0; index < 2; ++index) {
			if (Q5_F32(sensor[index] + 8) == 5000.0f)
				continue;
			tool_label(text, sensor[index] + 8, index ? 93 : 15, 110);
			Q5_U32(Q5_UI + 64 + 4 * index) = Q5_U32(sensor[index] + 12);
		}
	} else {
		tool_label(text, Q5_U32(ACTIVE) + 56, 44, 55);
		uintptr_t tool = Q5_U32(ACTIVE);
		Q5_U32(Q5_UI + 64 + 4 * Q5_U8(tool)) = Q5_U32(tool + 60);
	}
}

void q5_home_bed_label(void) {
	if (Q5_U8(HAS_BED) != 1)
		return;
	uint8_t text[32] = {0};
	blank(text, 132, 55);
	float current = q5_bed_temperature();
	int target = q5_float_to_int(Q5_F32(0x200016d8));
	q5_format(text, TEMPERATURE_FORMAT, q5_float_to_int(current), target);
	q5_draw_text_at(text, 132, 55);
}

static void fan_label(unsigned format) {
	uint8_t text[33] = {0};
	unsigned fan = Q5_U8(FAN);
	int x = fan < 10 ? 227 : fan < 100 ? 232 : 236;
	blank(text, x, 55);
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	(void)format;
	q5_format(text, (const uint8_t *)"%u", Q5_U8(FAN));
#else
	q5_format(text, TOKEN(format), Q5_U8(FAN));
#endif
	q5_draw_text_at(text, x, 55);
}

void q5_home_fan_label(void) {
	fan_label(0x254c8);
}

void q5_home_message(void) {
	uint8_t text[32] = {0};
	blank(text, 5, 210);
	q5_font_select(Q5_RESOURCE(0x691b4));
#ifdef OPENQ5_INSPECTION_PANEL
	if (Q5_COMMAND_QUEUE->fatal) {
		const char *message = Q5_PRINT_STATE->scan_status == OPENQ5_DIRECTORY_ERROR ?
			"SD ERROR - RESET" : "STOPPED - RESET";
		q5_draw_text_at((const uint8_t *)message, 10, 210);
		return;
	}
#elif defined(OPENQ5_SIMULATED_BOARD)
	if (openq5_stopped() || Q5_PRINT_STATUS) {
		const char *message;
		if (openq5_stopped())
			message = Q5_PRINT_STATE->scan_status == OPENQ5_DIRECTORY_ERROR ?
				"SD ERROR - RESET" : "STOPPED - RESET";
		else
			message = Q5_PRINT_STATUS == 2 ? "SIMULATOR - PAUSED" : "SIMULATOR - RUNNING";
		q5_draw_text_at((const uint8_t *)message, 10, 210);
		return;
	}
#endif
	q5_draw_text_at(Q5_STRING(LABEL + (Q5_U8(Q5_UI + 0xf4) == 1 ? 48 : 44)), 10, 210);
}

static void icon(unsigned name, uintptr_t image, int x, int y) {
	q5_load_image(TOKEN(name), (void *)IMAGE_DATA);
	q5_gui_image(image, x, y);
}

void q5_home_fan_frame(void) {
	if (Q5_U8(0x2000ce08 + Q5_U8(0x2000a5d5))) {
		int odd = ++Q5_U8(FRAME) & 1;
		if (Q5_U8(Q5_MENU_ID) == 1)
			icon(odd ? 0x2588c : 0x258c0, SMALL, 232, 17);
		else
			icon(odd ? 0x258a8 : 0x2588c, LARGE, 242, 17);
	}
	q5_home_fan_label();
}

static void home_button(int index, int x) {
	Q5_U16(grid_slot(HOME, index)) = q5_button_create(x, 14, 78, 104, Q5_HANDLE(HOME), 2, 0, q5_widget_id());
}

void q5_menu_01(void) {
	Q5_U8(Q5_MENU_DEPTH) = 0;
	q5_clear_backward((void *)Q5_MENU_STACK, 50);
	Q5_U8(Q5_MENU_STACK) = 1;
	Q5_U8(Q5_MENU_ID) = 1;
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	icon(0x258e4, SMALL, 56, 17);
	if (Q5_U8(HAS_BED) == 1)
		icon(0x25904, SMALL, 144, 20);
	icon(0x2588c, SMALL, 232, 17);

	Q5_U16(HOME) = q5_window_create(0, 75, 320, 135, 2, Q5_CALLBACK(0x24f78), 0);
	home_button(0, 0);
	home_button(3, 80);
	home_button(2, 160);
	home_button(1, 240);
	grid_image(HOME, 3, 0x25920, 0);
	grid_image(HOME, 2, 0x25930, 0);
	grid_image(HOME, 1, 0x2593c, 0);
	grid_image(HOME, 0, 0x25950, 0);
	menu_bitmap(grid_handle(HOME, 3));
	menu_bitmap(grid_handle(HOME, 1));
	menu_bitmap(grid_handle(HOME, 2));
	menu_bitmap(grid_handle(HOME, 0));
	if (Q5_U8(Q5_LABELS)) {
		grid_label(HOME, 3, LABEL + 36);
		grid_label(HOME, 2, LABEL + 32);
		grid_label(HOME, 1, LABEL + 16);
		grid_label(HOME, 0, LABEL + 4);
	}
	q5_home_tool_labels();
	q5_home_bed_label();
	fan_label(0x2582c);
	q5_home_message();
}

void q5_menu_01_event(Q5Message *message) {
	if (message->id == 15)
		return;
	if (message->id != 38) {
		q5_window_default(message);
		return;
	}
	if (message->data != 2)
		return;
#ifdef OPENQ5_FILE_PANEL
	// Only Files has a complete path back to Home.
#ifdef OPENQ5_SIMULATED_PANEL
	if (openq5_stopped())
		return;
#endif
	if (!message->source || message->source != grid_handle(HOME, 1) ||
			Q5_COMMAND_QUEUE->fatal || openq5_job_busy(Q5_PRINT_STATE))
		return;
#elif defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	// These tests provide only the Home resources.
	return;
#endif
	int h = message->source;
	void (*next)(void);
	if (h == grid_handle(HOME, 1))
		next = q5_menu_02;
	else if (!h)
		next = q5_menu_04;
	else if (h == grid_handle(HOME, 0))
		next = q5_menu_32;
	else if (h == grid_handle(HOME, 2))
		next = q5_menu_12;
	else if (h == grid_handle(HOME, 3))
		next = q5_menu_31;
	else
		return;
	Q5_U8(Q5_MENU_FROM) = 1;
	q5_menu_close_01();
	next();
}
