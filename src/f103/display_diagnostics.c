#include "display_diagnostics.h"
#include "display_choices.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_grid.h"
#include "display_home.h"
#include "display_navigation.h"
#include "clocks.h"
#include "gpio.h"
#include "numbers.h"
#include "report.h"
#include "sd_open.h"
#include "sd_remove.h"
#include "sd_stream.h"
#include "thermal_channels.h"
#include "thermal_periodic.h"
#include "thermal_targets.h"
#include "tool_control.h"
#include "travel.h"

enum {
	DIAG = 0x2000273c, WINDOW = DIAG + 0x10, TEMPERATURES = DIAG + 0x2c,
	PATH = DIAG + 0x38, WRITTEN = DIAG + 0x4c, PAYLOAD = DIAG + 0x50,
	STEPS = 0x20001f44, FEED = 0x20001fc4, ACTIVE = 0x20001748,
	PORT_A = 0x40010800, PORT_C = 0x40011000, PORT_E = 0x40011800, PORT_F = 0x40011c00
};
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

void q5_menu_30_event(Q5Message *message) {
	if (!grid_release(message) || message->source != grid_handle(WINDOW, 0))
		return;
	q5_text_encoding_default();
	q5_font_select(0x080701b4);
	Q5_U8(Q5_MENU_FROM) = 30;
	q5_menu_close_30();
	q5_menu_01();
}

void q5_menu_30_refresh(void) {
	uint8_t text[56];
	for (int tool = 0; tool != 2; ++tool) {
		q5_select_extruder(tool);
		Q5_I32(TEMPERATURES + 4 * tool) = q5_float_to_int(Q5_F32(Q5_U32(ACTIVE) + 56));
	}
	Q5_I32(TEMPERATURES + 8) = q5_float_to_int(q5_bed_temperature());
	q5_format(text, TOKEN(0x42b88), Q5_I32(TEMPERATURES), Q5_I32(TEMPERATURES + 4), Q5_I32(TEMPERATURES + 8));
	q5_draw_text_at(text, 0, 40);
}

static int count(int axis, float distance) {
	return q5_float_to_int(q5_float_multiply(Q5_F32(STEPS + 4 * axis), distance));
}

static void test_motion(void) {
	for (int pass = 0; pass != 2; ++pass) {
		float distance = pass ? -20.0f : 20.0f;
		q5_relative_move(count(0, distance), count(1, distance), count(2, distance), 0, Q5_F32(FEED), 1, 1);
	}
	q5_wait_motion();
	for (int tool = 0; tool != 2; ++tool) {
		q5_select_extruder(tool);
		q5_relative_move(0, 0, 0, count(3, 20.0f), Q5_F32(FEED), 1, 1);
		q5_wait_motion();
		q5_relative_move(0, 0, 0, count(3, -20.0f), Q5_F32(FEED), 1, 1);
	}
}

static void test_card(void) {
	Q5File *file = (Q5File *)0x20001cf0;
	const char *path = (const char *)PATH;
	const char *text = (const char *)PAYLOAD;
	if (q5_file_open(file, path, Q5_OPEN_ALWAYS | Q5_FILE_WRITE)) {
		q5_draw_text_at(TOKEN(0x42b28), 0, 100);
		return;
	}
	// The message depends only on the open result, even for a short write.
	q5_file_write(file, text, q5_string_length(text), (uint32_t *)WRITTEN);
	q5_file_close(file);
	q5_draw_text_at(TOKEN(0x42b20), 0, 100);
	q5_fat_unlink(path);
}

static void configure(uintptr_t port, uint16_t mask, uint8_t mode) {
	Q5GpioConfig config = {mask, 3, mode};
	q5_gpio_configure(port, &config);
}

static void sample(int high) {
	if (high)
		q5_gpio_set(PORT_A, 0x100);
	else
		q5_gpio_clear(PORT_A, 0x100);
	volatile unsigned delay = 10000;
	while (delay--) {}
	Q5_U8(DIAG) = q5_gpio_input_bit(PORT_A, 4) != high;
	Q5_U8(DIAG + 2) = q5_gpio_input_bit(PORT_A, 16) != high;
	Q5_U8(DIAG + 3) = q5_gpio_input_bit(PORT_E, 64) != high;
	Q5_U8(DIAG + 7) = q5_gpio_input_bit(PORT_A, 0x8000) != high;
	Q5_U8(DIAG + 9) = q5_gpio_input_bit(PORT_A, 0x1000) != high;
	Q5_U8(DIAG + 11) = q5_gpio_input_bit(PORT_A, 0x800) != high;
	Q5_U8(DIAG + 12) = q5_gpio_input_bit(PORT_C, 16) != high;
}

static void input_result(int ok, int y, const uint8_t *pass, const uint8_t *fail) {
	if (ok) {
		q5_draw_text_at(pass, 0, y);
		return;
	}
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(255);
	q5_draw_text_at(fail, 0, y);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
}

static void test_inputs(void) {
	q5_apb2_clock(0xdc, 1);
	configure(PORT_F, 0x100, 16);
	q5_gpio_set(PORT_F, 0x100);
	configure(PORT_A, 0x14, 4);
	configure(PORT_E, 0x40, 4);
	configure(PORT_A, 0x8000, 4);
	configure(PORT_A, 0x1000, 4);
	configure(PORT_A, 0x800, 4);
	configure(PORT_C, 0x10, 4);
	// The stock code overwrites the same seven bytes in each pass.
	sample(1);
	sample(0);
	sample(1);
	input_result(Q5_U8(DIAG) == 1 && Q5_U8(DIAG + 2) == 1 && Q5_U8(DIAG + 3) == 1,
		130, TOKEN(0x42b30), TOKEN(0x42b44));
	input_result(Q5_U8(DIAG + 7) == 1 && Q5_U8(DIAG + 9) == 1 && Q5_U8(DIAG + 11) == 1 && Q5_U8(DIAG + 12) == 1,
		170, TOKEN(0x42b58), TOKEN(0x42b68));
}

void q5_menu_30(void) {
	menu_push(30);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_text_encoding_file();
	q5_font_select(0x08077bfc);
	q5_draw_text_at(TOKEN(0x42afc), 20, 0);
	test_motion();
	q5_set_hotend_target(50.0f, 0, 0, 0);
	q5_set_hotend_target(50.0f, 1, 0, 0);
	q5_set_bed_target(50.0f, 0);
	q5_set_fan(255, 1);
	q5_menu_30_refresh();
	test_card();
	test_inputs();
	Q5_U16(WINDOW) = q5_window_create(240, 135, 79, 104, 2, Q5_CALLBACK(0x42410), 0);
	grid_add(WINDOW, 0, 0, q5_widget_id());
	grid_image(WINDOW, 0, 0x42b78, 1);
	menu_bitmap(grid_handle(WINDOW, 0));
	q5_text_encoding_default();
}
