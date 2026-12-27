#include "display_job.h"
#include "display_menu.h"
#include "display_navigation.h"
#include "display_navigation_io.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_choices.h"
#include "display_actions.h"
#include "display_actions_io.h"
#include "display_grid.h"
#include "display_print.h"
#include "display_print_page.h"
#include "display_widgets.h"
#include "numbers.h"
#include "runtime.h"
#include "thermal_channels.h"

enum {
	RUN = 0x2000c4f8, PAUSE = 0x2000c3c4, ACTIVE = 0x20001748,
	TOOLS = 0x2000a4bc, HAS_BED = 0x2000a4bd, FILE_ACTIVE = 0x2000954c,
	PAUSE_REQUEST = 0x2000c89a, PRINT_STATE = 0x20009a24
};
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))
#define KEY(base, index) Q5_HANDLE((base) + 24 * (index))

typedef struct {
	uintptr_t window, first, progress, caption;
	unsigned page, event, empty, format;
} JobPage;

static const JobPage running = {RUN, RUN + 8, RUN + 2, RUN + 4, 5, 0x4b1f4, 0x4b8a0, 0x4b958};
static const JobPage paused = {PAUSE + 2, PAUSE + 12, PAUSE + 8, PAUSE + 4, 6, 0x26754, 0x26df4, 0x26ea0};

static void progress(const JobPage *page) {
	uint64_t scaled = (uint64_t)Q5_U32(0x20009540) * 100;
	uint32_t total = Q5_U32(0x2000953c);
	int percent = (int32_t)(total ? scaled / total : scaled);
	if (percent >= 1 && Q5_U8(Q5_MENU_ID) == page->page)
		q5_progress_value(Q5_HANDLE(page->progress), percent);
}

void q5_menu_05_progress(void) {
	progress(&running);
}

static int temperature(void) {
	return q5_float_to_int(Q5_F32(Q5_U32(ACTIVE) + 56));
}

static void labels(const JobPage *page) {
	uint8_t text[52] = {0};
	uintptr_t first = page->caption, second = first + 2;
	q5_caption_foreground(Q5_HANDLE(first), Q5_U32(Q5_UI + 16));
	q5_caption_foreground(Q5_HANDLE(second), Q5_U32(Q5_UI + 16));
	q5_caption_background(Q5_HANDLE(first), Q5_U32(Q5_UI + 12));
	q5_caption_background(Q5_HANDLE(second), Q5_U32(Q5_UI + 12));
	int dual = Q5_U8(TOOLS) == 2;
	if (Q5_U8(HAS_BED) == 1) {
		int bed = q5_float_to_int(q5_bed_temperature());
		q5_format(text, TOKEN(page->format), temperature(), bed);
	} else {
		q5_format(text, TOKEN(page->format + 16), temperature());
	}
	q5_caption_text(Q5_HANDLE(first), text);
	q5_clear_bytes(text, 50);
	int fan = page == &running ? Q5_U8(Q5_UI + 0x71) : Q5_U8(0x2000ce08 + Q5_U8(0x2000a5d5));
	if (dual) {
		int other = page == &running ? temperature() : q5_float_to_int(Q5_F32(Q5_UI + 56));
		q5_format(text, TOKEN(page->format + 24), other, fan);
	} else {
		q5_format(text, TOKEN(page->format + 40), fan);
	}
	q5_caption_text(Q5_HANDLE(second), text);
}

void q5_menu_05_labels(void) {
	labels(&running);
}

void q5_menu_06_refresh(void) {
	labels(&paused);
}

static void title(const JobPage *page) {
	menu_push(page->page);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_text_encoding_file();
	q5_font_select(Q5_RESOURCE(0x70bfc));
	q5_draw_text_at(q5_menu_title(), 0, 0);
	q5_font_select(Q5_RESOURCE(0x691b4));
	q5_text_encoding_default();
	Q5_U16(page->window) = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(page->event), 0);
}

static void button(const JobPage *page, int index, int cell, int id) {
	Q5_U16(page->first + 24 * index) = q5_button_create(80 * (cell % 4), 105 * (cell / 4),
		78, 104, Q5_HANDLE(page->window), 2, 0, id);
}

static void instruments(const JobPage *page) {
	uintptr_t bar = page->progress, first = page->caption;
	Q5_U16(bar) = q5_progress_create(85, 15, 150, 30, Q5_HANDLE(page->window), 2, 0, 0);
	Q5_U16(first) = q5_caption_create(85, 60, 76, 40, Q5_HANDLE(page->window), 2, 0, 353, TOKEN(page->empty));
	Q5_U16(first + 2) = q5_caption_create(160, 60, 76, 40, Q5_HANDLE(page->window), 2, 0, 354, TOKEN(page->empty));
	q5_caption_align(Q5_HANDLE(first), 12);
	q5_caption_align(Q5_HANDLE(first + 2), 12);
	q5_progress_color(Q5_HANDLE(bar), 0, 0xff00);
	q5_progress_text_color(Q5_HANDLE(bar), 0, 0);
	q5_progress_font(Q5_HANDLE(bar), Q5_RESOURCE(0x691b4));
}

static void pictures(const JobPage *page, const uint8_t *order, const unsigned *images) {
	for (int i = 0; i < 6; ++i)
		q5_button_image(KEY(page->first, order[i]), Q5_RESOURCE(images[i]), 0);
	for (int i = 0; i < 6; ++i)
		menu_bitmap(KEY(page->first, order[i]));
}

static void captions(const JobPage *page, const uint8_t *order, const uintptr_t *strings) {
	if (Q5_U8(Q5_LABELS))
		for (int i = 0; i < 6; ++i)
			q5_set_label(KEY(page->first, order[i]), Q5_STRING(strings[i]));
}

void q5_menu_05(void) {
	static const uint8_t order[] = {0, 1, 2, 3, 5, 4};
	static const unsigned images[] = {0x4b8f0, 0x4b900, 0x4b910, 0x4b920, 0x4b930, 0x4b948};
	static const uintptr_t strings[] = {0x2000ade8, 0x2000adec, 0x2000adf0, 0x2000adf8, 0x2000adf4, 0x2000aaac};
	title(&running);
	button(&running, 0, 0, 301);
	button(&running, 1, 3, 302);
	button(&running, 2, 4, 303);
	button(&running, 5, 5, 106);
	button(&running, 3, 6, 107);
	button(&running, 4, 7, 306);
	pictures(&running, order, images);
	instruments(&running);
	q5_menu_05_labels();
	captions(&running, order, strings);
}

void q5_menu_06(void) {
	static const uint8_t order[] = {0, 1, 2, 3, 4, 5};
	static const unsigned images[] = {0x26e3c, 0x26e4c, 0x26e5c, 0x26e6c, 0x26e78, 0x26e88};
	static const uintptr_t strings[] = {0x2000ad74, 0x2000ad78, 0x2000ad7c, 0x2000ad80, 0x2000ad88, 0x2000ad84};
	title(&paused);
	button(&paused, 0, 0, 301);
	button(&paused, 1, 3, 302);
	button(&paused, 2, 4, 303);
	button(&paused, 3, 5, 304);
	button(&paused, 5, 6, 305);
	button(&paused, 4, 7, 306);
	pictures(&paused, order, images);
	captions(&paused, order, strings);
	instruments(&paused);
	q5_menu_06_refresh();
	progress(&paused);
}

static int released(Q5Message *message, int inset) {
	if (message->id == 15) {
		q5_text_foreground(Q5_U32(Q5_UI + 12));
		q5_gui_frame(80 + inset, inset, 237, 103 - inset);
		q5_text_foreground(Q5_U32(Q5_UI + 12));
		q5_gui_fill(80 + inset, inset, 237, 103 - inset);
		return 0;
	}
	return grid_release(message);
}

static void remember_tool(void) {
	if (Q5_U8(TOOLS) == 2)
		Q5_U8(Q5_UI + 0x6d) = Q5_U8(Q5_U32(ACTIVE));
}

static void confirm_stop(void) {
	q5_dialog_screen(0);
}

void q5_menu_05_event(Q5Message *message) {
	if (!released(message, 0))
		return;
	int h = message->source, from = 5;
	void (*next)(void);
	if (h == KEY(running.first, 0)) {
		q5_print_time_stop();
		if (!Q5_U8(FILE_ACTIVE))
			return;
		Q5_U8(PAUSE) = 1;
		Q5_U8(PAUSE_REQUEST) = 1;
		q5_menu_enqueue(1014);
		next = q5_menu_06;
	} else if (h == KEY(running.first, 1)) {
		next = confirm_stop;
	} else if (h == KEY(running.first, 4)) {
		next = q5_menu_03;
	} else if (h == KEY(running.first, 2)) {
		next = q5_menu_09;
	} else if (h == KEY(running.first, 3)) {
		next = q5_menu_27;
	} else if (h == KEY(running.first, 5)) {
		remember_tool();
		if (Q5_U8(PRINT_STATE) != 2) {
			Q5_U8(PAUSE_REQUEST) = 1;
			q5_menu_enqueue(1014);
		}
		from = 6;
		next = q5_menu_28;
	} else {
		return;
	}
	Q5_U8(Q5_MENU_FROM) = from;
	q5_menu_close_05();
	next();
}

void q5_menu_06_event(Q5Message *message) {
	if (!released(message, 1))
		return;
	int h = message->source;
	void (*next)(void);
	if (h == KEY(paused.first, 1)) {
		next = confirm_stop;
	} else if (h == KEY(paused.first, 0)) {
		if (Q5_U8(FILE_ACTIVE))
			return;
		Q5_U8(PAUSE) = 0;
		q5_print_time_start();
		Q5_U8(Q5_MENU_FROM) = 6;
		q5_menu_enqueue(1015);
		q5_menu_close_06();
		q5_menu_05();
		return;
	} else if (h == KEY(paused.first, 2)) {
		remember_tool();
		next = q5_menu_07;
	} else if (h == KEY(paused.first, 3)) {
		next = q5_menu_04;
	} else if (h == KEY(paused.first, 4)) {
		next = q5_menu_27;
	} else if (h == KEY(paused.first, 5)) {
		remember_tool();
		next = q5_menu_28;
	} else {
		return;
	}
	Q5_U8(Q5_MENU_FROM) = 6;
	q5_menu_close_06();
	next();
}
