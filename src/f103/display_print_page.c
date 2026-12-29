#include "display_print_page.h"
#include "display_menu.h"
#include "display_widgets.h"
#include "display_actions_io.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_navigation.h"
#include "display_navigation_io.h"
#include "display_windows_io.h"
#include "display_choices.h"
#include "display_print.h"
#include "runtime.h"
#include "sd_file.h"
#include "numbers.h"
#ifdef OPENQ5_SIMULATED_PANEL
#include "simulated_stop.h"
#include "sd_print_state.h"
#endif
#ifdef OPENQ5_FILE_PANEL
#include "inspection_panel.h"
#include "../independent/inspection_resources.h"
#define FORMAT(offset) openq5_inspection_text(offset)
#else
#define FORMAT(offset) ((const uint8_t *)Q5_RESOURCE(offset))
#endif

enum {
	PRINT = 0x2000c828, WINDOW = PRINT + 10, PROGRESS = PRINT + 12,
	TIMER = PRINT + 14, OPTIONS = PRINT + 16, TOOL = PRINT + 40,
	BED = PRINT + 64, FAN = PRINT + 88, FILE_STATE = 0x200090e0
};

static void timer_caption(void) {
	uint8_t text[32] = {0};
	int handle = q5_caption_create(10, 73, 230, 21, Q5_HANDLE(WINDOW), 2, 0, 352,
		FORMAT(0x2e5f0));
	Q5_U8(PRINT + 5) = 1;
	Q5_U16(TIMER) = handle;
	q5_caption_foreground(handle, Q5_U32(Q5_UI + 16));
	q5_caption_background(Q5_HANDLE(TIMER), Q5_U32(Q5_UI + 12));
	int hours = Q5_U16(PRINT), minutes = Q5_U8(PRINT + 2), seconds = (int8_t)Q5_U8(PRINT + 3);
	q5_format(text, FORMAT(0x2ea94), hours / 10, hours % 10, minutes / 10,
		minutes % 10, seconds / 10, seconds % 10, q5_float_to_double(Q5_F32(0x20001ff8)));
	q5_caption_text(Q5_HANDLE(TIMER), text);
	q5_caption_background(Q5_HANDLE(TIMER), Q5_U32(Q5_UI + 4));
}

static int status_button(int x) {
	return q5_button_create(x, 105, 78, 104, Q5_HANDLE(WINDOW), 2, 0, q5_widget_id());
}

static void style_button(uintptr_t slot) {
	q5_button_background(Q5_HANDLE(slot), 1, Q5_U32(Q5_UI + 4));
	q5_button_background(Q5_HANDLE(slot), 0, Q5_U32(Q5_UI + 4));
	q5_button_foreground(Q5_HANDLE(slot), 1, Q5_U32(Q5_UI + 8));
	q5_button_foreground(Q5_HANDLE(slot), 0, Q5_U32(Q5_UI + 8));
}

void q5_menu_03(void) {
	Q5_U8(Q5_MENU_DEPTH) = 0;
	q5_fill_backward((void *)Q5_MENU_STACK, 50, 0);
	Q5_U8(Q5_MENU_STACK) = 3;
	Q5_U8(Q5_MENU_ID) = 3;
#ifdef OPENQ5_FILE_PANEL
	openq5_panel_begin();
#endif
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_text_encoding_file();
	q5_font_select(Q5_RESOURCE(0x70bfc));
	q5_draw_text_at(q5_menu_title(), 0, 0);
	q5_font_select(Q5_RESOURCE(0x691b4));
	q5_text_encoding_default();
	int window = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(0x2e0e0), 0);
	Q5_U16(WINDOW) = window;
	int progress = q5_progress_create(10, 20, 220, 30, window, 2, 0, 0);
	Q5_U16(PROGRESS) = progress;
	q5_progress_color(progress, 0, 0xff00);
	q5_progress_text_color(Q5_HANDLE(PROGRESS), 0, 0);
	q5_progress_font(Q5_HANDLE(PROGRESS), Q5_RESOURCE(0x691b4));

	int button = q5_button_create(240, 0, 78, 104, Q5_HANDLE(WINDOW), 2, 0, 301);
	Q5_U16(OPTIONS) = button;
	if (Q5_U8(Q5_UI) != 1) {
		q5_button_background(button, 0, 0);
		q5_button_background(Q5_HANDLE(OPTIONS), 1, 0);
	}
	q5_button_image(Q5_HANDLE(OPTIONS), Q5_RESOURCE(0x2ea3c), 0);
	menu_bitmap(Q5_HANDLE(OPTIONS));
	if (Q5_U8(Q5_LABELS))
		q5_set_label(Q5_HANDLE(OPTIONS), Q5_STRING(0x2000ae04));
	timer_caption();

	Q5_U16(TOOL) = status_button(0);
#ifdef OPENQ5_SIMULATED_PANEL
	// This simulator has a single tool. Use the empty column
	// between its temperature and the bed for a separate stop.
	int stop = status_button(80);
	OPENQ5_STOP->stop_button = stop;
	for (int state = 0; state < 2; ++state) {
		q5_button_background(stop, state, 0x0000c0);
		q5_button_foreground(stop, state, 0xffffff);
	}
	q5_set_label(stop, (const uint8_t *)"STOP");
#endif
	Q5_U16(BED) = status_button(160);
	Q5_U16(FAN) = status_button(240);
	menu_bitmap(Q5_HANDLE(TOOL));
	menu_bitmap(Q5_HANDLE(BED));
	menu_bitmap(Q5_HANDLE(FAN));
	q5_button_image(Q5_HANDLE(TOOL), Q5_RESOURCE(0x2ea4c), 0);
	q5_button_image(Q5_HANDLE(BED), Q5_RESOURCE(0x2ea64), 0);
	q5_button_image(Q5_HANDLE(FAN), Q5_RESOURCE(0x2ea7c), 0);
	style_button(TOOL);
	style_button(BED);
	style_button(FAN);
	q5_print_tool_labels();
	q5_print_bed_label();
	uint8_t text[32] = {0};
	q5_fill_bytes(text, 30, ' ');
	q5_format(text, FORMAT(0x2e86c), Q5_U8(Q5_UI + 0x71));
	q5_set_label(Q5_HANDLE(FAN), text);
}

void q5_menu_03_event(Q5Message *message) {
	switch (message->id) {
	case 12: case 13:
		break;
	case 15:
		q5_text_foreground(Q5_U32(Q5_UI + 12));
		q5_gui_frame(0, 0, 238, 104);
		q5_text_foreground(Q5_U32(Q5_UI + 12));
		q5_gui_fill(0, 0, 238, 104);
		break;
	case 38:
#ifdef OPENQ5_SIMULATED_PANEL
		// A stop takes effect on button down. File cleanup still
		// belongs to the foreground after this handler returns.
		if (message->source && message->source == OPENQ5_STOP->stop_button &&
				message->data == 1 && Q5_PRINT_STATE->file.volume)
			openq5_request_stop();
		if (message->source == Q5_HANDLE(OPTIONS))
			openq5_panel_control(message->data);
#endif
#ifdef OPENQ5_FILE_PANEL
		if (message->source != Q5_HANDLE(OPTIONS) || !openq5_panel_dismiss(message->data))
			return;
#else
		if (message->data != 2 || message->source != Q5_HANDLE(OPTIONS))
			return;
#endif
		Q5_U8(Q5_MENU_FROM) = 3;
		q5_menu_close_03();
#ifndef OPENQ5_FILE_PANEL
		if (Q5_U32(FILE_STATE + 0x460) != Q5_U32(FILE_STATE + 0x45c)) {
			q5_menu_05();
			return;
		}
		q5_file_close((Q5File *)FILE_STATE);
#endif
		if (Q5_U8(Q5_UI + 0xfb) == 1) {
			Q5_U8(Q5_UI + 0xfb) = 0;
			Q5_U16(Q5_UI + 0xfc) = 0;
			Q5_U8(Q5_UI + 0xf4) = 0;
		}
		q5_menu_01();
		break;
	default:
		q5_window_default(message);
	}
}
