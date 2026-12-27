#include "display_height.h"
#include "display_adjust.h"
#include "numbers.h"
#include "single_runtime.h"

enum {
	HOMING = 0x2000c72c, EDITED = HOMING + 1, WINDOW = HOMING + 2,
	NAME = HOMING + 4, VALUE = HOMING + 6, LABEL = 0x2000ad8c,
	STEP = Q5_UI + 0x214, POSITION = 0x20001ff8
};
#define BUTTON(i) adjust_handle(HOMING, i)
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

void q5_queue_level_home(Q5Serial *port) {
	const char *commands = "M251\nG28\n";
	while (*commands)
		q5_enqueue_text(port->queue, *commands++);
}

static void colors(void) {
	q5_caption_background(Q5_HANDLE(NAME), Q5_U32(Q5_UI + 12));
	q5_caption_background(Q5_HANDLE(VALUE), Q5_U32(Q5_UI + 12));
	q5_caption_foreground(Q5_HANDLE(NAME), Q5_U32(Q5_UI + 16));
	q5_caption_foreground(Q5_HANDLE(VALUE), Q5_U32(Q5_UI + 16));
}

void q5_menu_34_refresh(void) {
	uint8_t caption[20] = {0}, value[20] = {0};
	colors();
	q5_format(caption, TOKEN(0x55c00));
	q5_format(value, TOKEN(0x55c0c), q5_float_to_double(Q5_F32(POSITION)));
	q5_caption_text(Q5_HANDLE(NAME), caption);
	q5_caption_text(Q5_HANDLE(VALUE), value);
}

static float step_size(void) {
	float step = Q5_F32(STEP);
	float scaled = q5_float_multiply(step, 100.0f);
	return scaled > 0 ? scaled : q5_float_multiply(-100.0f, step);
}

static void show_step(void) {
	float size = step_size();
	int image = size == 10.0f ? 0x55bb8 : size == 100.0f ? 0x55bd0 : 0x55be8;
	q5_button_image(BUTTON(2), Q5_RESOURCE(image), 1);
	menu_bitmap(BUTTON(2));
	if (Q5_U8(Q5_LABELS)) {
		int slot = size == 10.0f ? 16 : size == 100.0f ? 20 : 12;
		q5_set_label(BUTTON(2), Q5_STRING(LABEL + slot));
	}
}

static void button(int index, int x, int y, int id) {
	Q5_U16(adjust_slot(HOMING, index)) = q5_button_create(x, y, 78, 104, Q5_HANDLE(WINDOW), 2, 0, id);
}

void q5_menu_34(void) {
	grid_begin(WINDOW, 34, 0x55428, 0);
	button(0, 0, 0, q5_widget_id());
	button(1, 240, 0, q5_widget_id());
	button(2, 0, 105, 303);
	button(4, 160, 105, q5_widget_id());
	button(3, 240, 105, 306);
	q5_button_image(BUTTON(0), Q5_RESOURCE(0x55b74), 1);
	q5_button_image(BUTTON(1), Q5_RESOURCE(0x55b80), 1);
	q5_button_image(BUTTON(4), Q5_RESOURCE(0x55b8c), 1);
	q5_button_image(BUTTON(3), Q5_RESOURCE(0x55b9c), 1);
	menu_bitmap(BUTTON(0));
	menu_bitmap(BUTTON(1));
	menu_bitmap(BUTTON(4));
	menu_bitmap(BUTTON(3));
	if (Q5_U8(Q5_LABELS)) {
		q5_set_label(BUTTON(0), Q5_STRING(LABEL + 4));
		q5_set_label(BUTTON(1), Q5_STRING(LABEL + 8));
		q5_set_label(BUTTON(4), Q5_STRING(LABEL + 24));
		q5_set_label(BUTTON(3), Q5_STRING(0x2000aaac));
	}
	Q5_U16(NAME) = q5_caption_create(80, 0, 158, 35, Q5_HANDLE(WINDOW), 2, 6, 353, TOKEN(0x55bac));
	Q5_U16(VALUE) = q5_caption_create(80, 35, 158, 35, Q5_HANDLE(WINDOW), 2, 14, 353, TOKEN(0x55aa4));
	colors();
	show_step();
	q5_menu_34_refresh();
}

static void close_page(void) {
	Q5_U8(Q5_MENU_FROM) = 34;
	q5_menu_close_34();
}

static void apply(void) {
	// BHI after the reversed comparison also takes the unordered case.
	uint32_t flags = q5_float_reverse_flags(Q5_F32(POSITION), 30.0f);
	if ((flags & 0x60000000u) != 0x20000000u) {
		close_page();
		q5_dialog_screen(20);
	} else if (Q5_U8(HOMING) == 1) {
		close_page();
		q5_dialog_screen(19);
	} else if (Q5_U8(EDITED) == 1) {
		Q5_U8(EDITED) = 0;
		q5_queue_level_home(Q5_CONSOLE);
		Q5_U8(HOMING) = 1;
	}
}

void q5_menu_34_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	int h = message->source;
	if (h == BUTTON(2)) {
		Q5_F32(STEP) = step_size() == 5.0f ? 0.1f : 0.05f;
		show_step();
	} else if (h == BUTTON(0) || h == BUTTON(1)) {
		int down = h != BUTTON(0);
		Q5_U8(EDITED) = 1;
		Q5_U32(STEP) = (Q5_U32(STEP) & 0x7fffffffu) | (down ? 0x80000000u : 0);
		q5_menu_enqueue(down ? 5005 : 5004);
	} else if (h == BUTTON(4)) {
		apply();
	} else if (h == BUTTON(3)) {
		close_page();
		q5_menu_back();
	}
}
