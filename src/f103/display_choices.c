#include "display_choices.h"
#include "display_choices_io.h"
#include "display_grid.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_navigation.h"
#include "display_navigation_io.h"
#include "runtime.h"
#include "sd_name_io.h"
#include "services.h"
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
#include "../independent/home_panel.h"
#endif

enum {
	CHOICE14 = 0x2000cac8, CHOICE15 = 0x2000ca7c, LANGUAGES = 0x2000bf74,
	INFO = 0x2000cd50, CHOICE18 = 0x2000c900, NETWORK = 0x2000cc5c,
	LANGUAGE = Q5_UI + 0x84, BACK_TEXT = 0x2000aaac, MENU_FONT = Q5_RESOURCE(0x691b4)
};

uintptr_t q5_font_select(uintptr_t font) {
	uintptr_t previous = Q5_U32(0x2000cb2c);
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	if (font == MENU_FONT || font == Q5_RESOURCE(0x705d0) || font == Q5_RESOURCE(0x6ed4c))
		font = openq5_home_font();
#ifdef OPENQ5_INSPECTION_PANEL
	if (font == Q5_RESOURCE(0x70bfc) || font == Q5_RESOURCE(0x6d53c))
		font = openq5_home_font();
#endif
#endif
	if (font)
		Q5_U32(0x2000cb2c) = font;
	return previous;
}

void q5_caption_default_font(uintptr_t font) {
	Q5_U32(0x20002898) = font;
}

void q5_ui_set_code(unsigned value) {
	Q5_U16(0x200027e4) = value;
}

static void begin_choice(uintptr_t window, unsigned page, unsigned event) {
	menu_push(page);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_font_select(MENU_FONT);
	q5_draw_text_at(q5_menu_title(), 0, 0);
	Q5_U16(window) = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(event), 0);
}

static void choice_colors(void) {
	int selected = Q5_U8(Q5_UI + 0x72) == 2;
	q5_button_background(grid_handle(CHOICE14, selected), 0, 0);
	q5_button_background(grid_handle(CHOICE14, !selected), 0, 0xff0000);
}

void q5_menu_14(void) {
	begin_choice(CHOICE14, 14, 0x53098);
	for (int i = 0; i < 3; ++i) {
		int cell = i == 2 ? 7 : i;
		Q5_U16(grid_slot(CHOICE14, i)) = q5_button_create(80 * (cell % 4), 105 * (cell / 4),
			79, 104, Q5_HANDLE(CHOICE14), 2, 0, 301 + cell);
	}
	q5_caption_default_font(MENU_FONT);
	choice_colors();
}

static int choose_pair(uintptr_t window, int h, uintptr_t selection) {
	if (h == grid_handle(window, 0))
		Q5_U8(selection) = 1;
	else if (h == grid_handle(window, 1))
		Q5_U8(selection) = 2;
	else
		return 0;
	return 1;
}

void q5_menu_14_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	if (message->source == grid_handle(CHOICE14, 2)) {
		q5_menu_close_14();
		q5_menu_back();
	} else if (choose_pair(CHOICE14, message->source, Q5_UI + 0x72)) {
		choice_colors();
	}
}

static void choice_images(void) {
	if (Q5_U8(Q5_UI + 0x73) == 2) {
		grid_image(CHOICE15, 1, 0x534f0, 1);
		grid_image(CHOICE15, 0, 0x53504, 1);
	} else {
		grid_image(CHOICE15, 0, 0x53514, 1);
		grid_image(CHOICE15, 1, 0x53528, 1);
	}
}

void q5_menu_15(void) {
	begin_choice(CHOICE15, 15, 0x5329c);
	grid_add(CHOICE15, 0, 0, q5_widget_id());
	grid_add(CHOICE15, 1, 1, q5_widget_id());
	grid_add(CHOICE15, 2, 7, q5_widget_id());
	q5_caption_default_font(MENU_FONT);
	grid_image(CHOICE15, 2, 0x534e0, 1);
	menu_bitmap(grid_handle(CHOICE15, 2));
	choice_images();
}

void q5_menu_15_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	if (message->source == grid_handle(CHOICE15, 2)) {
		q5_menu_close_15();
		q5_menu_back();
	} else if (choose_pair(CHOICE15, message->source, Q5_UI + 0x73)) {
		choice_images();
	}
}

static const uint8_t language_id[] = {0, 1, 2, 3, 6, 7, 10, 12};

void q5_language_buttons(void) {
	const uint8_t order[] = {1, 2, 3, 7, 5, 4, 6};
	const unsigned normal[] = {0x53bec, 0x53b84, 0x53b9c, 0x53bac, 0x53bbc, 0x53bcc, 0x53bdc};
	const unsigned active[] = {0x53b68, 0x53c04, 0x53c20, 0x53c5c, 0x53c34, 0x53c70, 0x53c48};
	unsigned selected = Q5_U8(LANGUAGE);
	for (int i = 0; i < 7; ++i) {
		int slot = order[i];
		grid_image(LANGUAGES, slot, selected == language_id[slot] ? active[i] : normal[i], 0);
	}
	if (Q5_U8(Q5_LABELS)) {
		const uint8_t index[] = {0, 1, 2, 4, 3, 6, 5};
		for (int i = 0; i < 7; ++i)
			grid_label(LANGUAGES, order[i], 0x2000ac78 + 4 * index[i]);
	}
}

void q5_menu_16(void) {
	const uint8_t order[] = {1, 2, 3, 5, 6, 4, 7};
	grid_begin(LANGUAGES, 16, 0x53538, 0);
	for (int i = 0; i < 7; ++i) {
		int id = q5_widget_id();
		if (i == 1)
			Q5_U16(grid_slot(LANGUAGES, 2)) = q5_button_create(80, 0, 79, 104, Q5_HANDLE(LANGUAGES), 2, 0, id);
		else
			grid_add(LANGUAGES, order[i], i, id);
	}
	for (int i = 0; i < 7; ++i)
		menu_bitmap(grid_handle(LANGUAGES, order[i]));
	grid_add(LANGUAGES, 0, 7, q5_widget_id());
	q5_language_buttons();
	grid_image(LANGUAGES, 0, 0x53b58, 0);
	menu_bitmap(grid_handle(LANGUAGES, 0));
	if (Q5_U8(Q5_LABELS))
		grid_label(LANGUAGES, 0, BACK_TEXT);
}

void q5_menu_16_event(Q5Message *message) {
	if (message->id == 15)
		return;
	if (message->id != 38) {
		q5_window_default(message);
		return;
	}
	if (message->data != 2)
		return;
	int h = message->source;
	if (h == grid_handle(LANGUAGES, 0)) {
		Q5_U8(Q5_MENU_FROM) = 16;
		q5_menu_close_16();
		q5_menu_back();
		return;
	}
	int selected = 0;
	for (int i = 1; i < 8; ++i) {
		if (i == 4 && h == 0) {
			selected = 5;
			break;
		}
		if (h == grid_handle(LANGUAGES, i)) {
			selected = language_id[i];
			break;
		}
	}
	if (!selected)
		return;
	Q5_U8(LANGUAGE) = selected;
	uint8_t value = Q5_U8(LANGUAGE);
	q5_nv_write(0x608, &value, 1);
	Q5_U8(0x20009a28 + 0x608) = value;
	q5_language_labels();
	q5_language_buttons();
}

void q5_menu_17(void) {
	menu_push(17);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	uint8_t *line = (uint8_t *)0x20001974;
	for (int i = 0; i < 3; ++i) {
		q5_clear_bytes(line, 201);
		q5_spi_read(line, 0x111a + 204 * i, 201);
		q5_draw_text_at(line, 40, 80 + 25 * i);
	}
	q5_clear_bytes(line, 201);
	q5_draw_text_at(q5_menu_title(), 0, 0);
	Q5_U16(INFO) = q5_window_create(240, 135, 79, 104, 2, Q5_CALLBACK(0x53c84), 0);
	q5_ui_set_code(6);
	grid_add(INFO, 0, 0, q5_widget_id());
	grid_image(INFO, 0, 0x53e58, 1);
	menu_bitmap(grid_handle(INFO, 0));
	if (Q5_U8(Q5_LABELS))
		grid_label(INFO, 0, BACK_TEXT);
}

void q5_menu_17_event(Q5Message *message) {
	if (grid_release(message) && message->source == grid_handle(INFO, 0)) {
		q5_menu_close_17();
		q5_menu_back();
	}
}

void q5_menu_18_images(void) {
	int selection = Q5_U8(Q5_UI + 0x86);
	grid_image(CHOICE18, 0, selection == 1 ? 0x54110 : 0x54150, 1);
	grid_image(CHOICE18, 2, selection == 2 ? 0x54164 : 0x54128, 1);
	grid_image(CHOICE18, 1, selection == 1 || selection == 2 ? 0x5413c : 0x5417c, 1);
	menu_bitmap(grid_handle(CHOICE18, 0));
	menu_bitmap(grid_handle(CHOICE18, 2));
	menu_bitmap(grid_handle(CHOICE18, 1));
}

void q5_menu_18(void) {
	begin_choice(CHOICE18, 18, 0x53e68);
	grid_add(CHOICE18, 0, 0, q5_widget_id());
	grid_add(CHOICE18, 2, 1, q5_widget_id());
	grid_add(CHOICE18, 1, 2, q5_widget_id());
	grid_add(CHOICE18, 3, 7, q5_widget_id());
	q5_caption_default_font(MENU_FONT);
	grid_image(CHOICE18, 3, 0x54100, 1);
	menu_bitmap(grid_handle(CHOICE18, 3));
	q5_menu_18_images();
	q5_caption_default_font(MENU_FONT);
}

void q5_menu_18_event(Q5Message *message) {
	if (grid_release(message) && message->source == grid_handle(CHOICE18, 3)) {
		q5_menu_close_18();
		q5_menu_back();
	}
}

static void erase_line(uint8_t *line, int x, int y) {
	q5_fill_bytes(line, 100, ' ');
	line[100] = 0;
	q5_draw_text_at(line, x, y);
}

void q5_network_status(void) {
	const uintptr_t data[] = {0x20009088, 0x20008878, 0x20008898};
	const int x[] = {60, 80, 70};
	const uintptr_t text = 0x2000ac48;
	uint8_t line[101];
	for (int i = 0; i < 3; ++i) {
		int y = 35 + 25 * i;
		erase_line(line, 30, y);
		q5_draw_text_at(Q5_STRING(text + 4 + 4 * i), 30, y);
		q5_format(line, (const uint8_t *)Q5_RESOURCE(0x54474), (const char *)data[i]);
		q5_draw_text_at(line, x[i], y);
	}
	erase_line(line, 30, 110);
	q5_draw_text_at(Q5_STRING(text + (Q5_U32(0x200088d8) == 1 ? 16 : 20)), 30, 110);
	erase_line(line, 160, 110);
	int status = Q5_U8(0x20009068);
	q5_draw_text_at(Q5_STRING(text + (status == 14 ? 28 : !status ? 32 : 36)), 160, 110);
}

void q5_menu_22(void) {
	menu_push(22);
	q5_display_clear();
	menu_title_bar();
	q5_network_status();
	Q5_U16(NETWORK) = q5_window_create(0, 135, 319, 104, 2, Q5_CALLBACK(0x54194), 0);
	for (int i = 0; i < 2; ++i) {
		grid_add(NETWORK, i, 2 + i, q5_widget_id());
		grid_image(NETWORK, i, i ? 0x544bc : 0x544ac, !i);
		menu_bitmap(grid_handle(NETWORK, i));
	}
	if (Q5_U8(Q5_LABELS)) {
		grid_label(NETWORK, 0, 0x2000ac60);
		grid_label(NETWORK, 1, BACK_TEXT);
	}
}

void q5_menu_22_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	if (message->source == grid_handle(NETWORK, 0)) {
		q5_menu_close_22();
		q5_menu_23();
	} else if (message->source == grid_handle(NETWORK, 1)) {
		q5_menu_close_22();
		q5_menu_back();
	}
}
