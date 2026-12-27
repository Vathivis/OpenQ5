#include "display_grid.h"
#include "display_grid_io.h"
#include "display_dialog.h"
#include "display_actions.h"
#include "display_navigation.h"
#include "display_navigation_io.h"
#include "sd_name_io.h"

enum {
	SETTINGS = 0x2000c038, AXES = 0x2000c7ac, CUSTOM = 0x20002518,
	OPTIONS = 0x2000bdac, TOOLS = 0x2000c0fc, BACK_TEXT = 0x2000aaac,
	TOGGLE = 0x2000a540, COMMANDS = 0x20001974, ACTIVE_COMMAND = 0x200025dc
};

static void read_command(unsigned address, int clear) {
	if (clear)
		for (int i = 0; i < 201; ++i)
			Q5_U8(COMMANDS + i) = 0;
	q5_spi_read((void *)COMMANDS, address, 201);
	Q5_U32(ACTIVE_COMMAND) = COMMANDS;
}

void q5_menu_12(void) {
	grid_begin(SETTINGS, 12, 0x48f04, 1);
	grid_add(SETTINGS, 2, 0, 301);
	if (Q5_U8(Q5_UI + 0x9b) == 1)
		grid_add(SETTINGS, 5, 4, 302);
	grid_add(SETTINGS, 4, 1, 303);
	if (Q5_U8(Q5_LABELS))
		grid_add(SETTINGS, 0, 2, 306);
	grid_add(SETTINGS, 7, 5, 307);
	grid_add(SETTINGS, 1, 3, 308);
	grid_add(SETTINGS, 6, 7, 310);
	if (Q5_U8(Q5_UI + 0x219) == 1)
		grid_add(SETTINGS, 3, 6, q5_widget_id());

	grid_image(SETTINGS, 6, 0x4948c, 0);
	if (Q5_U8(Q5_UI + 0x219) == 1)
		grid_image(SETTINGS, 3, 0x4949c, 0);
	grid_image(SETTINGS, 2, 0x494ac, 0);
	grid_image(SETTINGS, 4, 0x494b8, 0);
	grid_image(SETTINGS, 5, 0x494cc, 1);
	if (Q5_U8(Q5_LABELS))
		grid_image(SETTINGS, 0, 0x494e0, 0);
	grid_image(SETTINGS, 7, 0x494f4, 0);
	grid_image(SETTINGS, 1, 0x49504, 0);

	const uint8_t order[] = {6, 3, 2, 5, 4, 0, 1, 7};
	for (unsigned i = 0; i < sizeof(order); ++i) {
		if (order[i] == 3 && Q5_U8(Q5_UI + 0x219) != 1)
			continue;
		if (order[i] == 0 && !Q5_U8(Q5_LABELS))
			continue;
		menu_bitmap(grid_handle(SETTINGS, order[i]));
	}
	if (Q5_U8(Q5_LABELS)) {
		if (Q5_U8(Q5_UI + 0x219) == 1)
			grid_label(SETTINGS, 3, 0x2000abc8);
		grid_label(SETTINGS, 2, 0x2000abd0);
		grid_label(SETTINGS, 4, 0x2000abd8);
		grid_label(SETTINGS, 5, 0x2000abdc);
		grid_label(SETTINGS, 0, 0x2000abe0);
		grid_label(SETTINGS, 6, BACK_TEXT);
		grid_label(SETTINGS, 7, 0x2000abcc);
		grid_label(SETTINGS, 1, 0x2000abe8);
	}
}

void q5_menu_12_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	int h = message->source;
	if (h == grid_handle(SETTINGS, 6)) {
		q5_menu_close_12();
		q5_menu_back();
	} else if (h == grid_handle(SETTINGS, 1)) {
		q5_menu_close_12();
		q5_dialog_screen(15);
	} else {
		void (*open)(void);
		if (h == grid_handle(SETTINGS, 4)) {
			Q5_U8(Q5_UI + 0x1d8) = 1;
			open = q5_menu_02;
		} else if (!h) {
			open = q5_touch_setup_screen;
		} else if (h == grid_handle(SETTINGS, 3)) {
			open = q5_menu_22;
		} else if (h == grid_handle(SETTINGS, 2)) {
			open = q5_menu_08;
		} else if (h == grid_handle(SETTINGS, 5)) {
			read_command(0x854, 1);
			return;
		} else if (h == grid_handle(SETTINGS, 7)) {
			open = q5_menu_17;
		} else if (h == grid_handle(SETTINGS, 0)) {
			open = q5_menu_16;
		} else {
			return;
		}
		Q5_U8(Q5_MENU_FROM) = 12;
		q5_menu_close_12();
		open();
	}
}

void q5_menu_13(void) {
	grid_begin(AXES, 13, 0x52d54, 0);
	for (int i = 0; i < 3; ++i)
		grid_add(AXES, i, i, 301 + i);
	Q5_U16(grid_slot(AXES, 3)) = q5_button_create(240, 0, 79, 104, Q5_HANDLE(AXES), 2, 0, 304);
	grid_add(AXES, 4, 7, 308);
	for (int i = 0; i < 5; ++i)
		grid_image(AXES, i, 0x53048 + i * 16, i < 4);
	for (int i = 0; i < 5; ++i)
		menu_bitmap(grid_handle(AXES, i));
	if (Q5_U8(Q5_LABELS)) {
		for (int i = 0; i < 4; ++i)
			grid_label(AXES, i, 0x2000adb0 + 4 * i);
		grid_label(AXES, 4, BACK_TEXT);
	}
}

void q5_menu_13_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	if (message->source == grid_handle(AXES, 4)) {
		q5_menu_close_13();
		q5_menu_back();
		return;
	}
	for (int i = 0; i < 4; ++i) {
		if (message->source == grid_handle(AXES, i)) {
			q5_menu_enqueue(0x3fd + i);
			return;
		}
	}
}

// Menu 24 builds custom commands in descending order. Only four have labels.
static const int custom_id[] = {101, 102, 103, 108, 105, 106, 107};

void q5_menu_24(void) {
	grid_begin(CUSTOM, 24, 0x544cc, 0);
	grid_add(CUSTOM, 7, 7, 109);
	grid_image(CUSTOM, 7, 0x54978, 0);
	menu_bitmap(grid_handle(CUSTOM, 7));
	int count = Q5_U8(Q5_UI + 0x9a);
	if (count <= 7)
		for (int i = count - 1; i >= 0; --i)
			grid_add(CUSTOM, i, i, custom_id[i]);
	count = Q5_U8(Q5_UI + 0x9a);
	if (count <= 7) {
		for (int i = count - 1; i >= 0; --i) {
			grid_image(CUSTOM, i, 0x549e8 - 16 * i, 1);
			menu_bitmap(grid_handle(CUSTOM, i));
			if (i < 4 && Q5_U8(Q5_LABELS))
				grid_label(CUSTOM, i, 0x2000aad4 + 4 * (i < 3 ? i : 2));
		}
	}
	if (Q5_U8(Q5_LABELS))
		grid_label(CUSTOM, 7, BACK_TEXT);
}

void q5_menu_24_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	for (int i = 0; i < 7; ++i) {
		if (message->source == grid_handle(CUSTOM, i)) {
			read_command(4 + 204 * i, 1);
			return;
		}
	}
	if (message->source == grid_handle(CUSTOM, 7)) {
		Q5_U8(Q5_MENU_FROM) = 24;
		q5_menu_close_24();
		q5_menu_back();
	}
}

static void toggle_image(int refresh) {
	int on = Q5_U8(TOGGLE) == 1;
	grid_image(OPTIONS, 1, on ? 0x4cc80 : 0x4cc6c, 0);
	if (refresh)
		menu_bitmap(grid_handle(OPTIONS, 1));
	if (Q5_U8(Q5_LABELS))
		grid_label(OPTIONS, 1, on ? 0x2000acd4 : 0x2000acd8);
}

void q5_menu_27(void) {
	grid_begin(OPTIONS, 27, 0x4c4a8, 1);
	grid_add(OPTIONS, 0, 0, 301);
	int second = Q5_U8(0x20009a24) == 2 ? 8 : 9;
	Q5_U16(grid_slot(OPTIONS, 17 - second)) = 0;
	grid_add(OPTIONS, second, 1, 302);
	int toggle = Q5_U8(Q5_UI + 0x9f) == 1;
	if (toggle) {
		if (Q5_U8(Q5_UI + 0xc0) >= 5)
			Q5_U8(Q5_UI + 0xc0) = 4;
		grid_add(OPTIONS, 1, 2, 302);
	}
	int count = Q5_U8(Q5_UI + 0xc0);
	if (count <= 5 - toggle)
		for (int i = count + 1; i >= 2; --i)
			grid_add(OPTIONS, i, i, custom_id[i]);
	grid_add(OPTIONS, 7, 7, 308);

	grid_image(OPTIONS, 7, 0x4cc94, 0);
	grid_image(OPTIONS, 0, 0x4cca4, 0);
	second = Q5_U8(0x20009a24) == 2 ? 8 : 9;
	grid_image(OPTIONS, second, second == 8 ? 0x4ccb0 : 0x4ccc0, 0);
	menu_bitmap(grid_handle(OPTIONS, second));
	toggle = Q5_U8(Q5_UI + 0x9f) == 1;
	if (toggle)
		toggle_image(0);
	// The stock code also refreshes unused handles and the second button twice.
	for (int i = 2; i <= 6 - toggle; ++i)
		grid_image(OPTIONS, i, 0x4ccd0 + 20 * (i - 2), 1);
	for (int i = 2 - toggle; i <= 6 - toggle; ++i)
		menu_bitmap(grid_handle(OPTIONS, i));
	menu_bitmap(grid_handle(OPTIONS, 0));
	menu_bitmap(grid_handle(OPTIONS, 8));
	menu_bitmap(grid_handle(OPTIONS, 9));
	menu_bitmap(grid_handle(OPTIONS, 7));
	if (Q5_U8(Q5_LABELS)) {
		grid_label(OPTIONS, 0, 0x2000acd0);
		grid_label(OPTIONS, 8, 0x2000acdc);
		grid_label(OPTIONS, 9, 0x2000ace0);
		grid_label(OPTIONS, 7, BACK_TEXT);
		grid_label(OPTIONS, 2, 0x2000ace8);
		grid_label(OPTIONS, 3, 0x2000acec);
	}
}

void q5_menu_27_event(Q5Message *message) {
	if (!grid_release(message))
		return;
	int h = message->source;
	if (h == grid_handle(OPTIONS, 7)) {
		q5_menu_clear();
		q5_menu_back();
		return;
	}
	void (*open)(void);
	if (h == grid_handle(OPTIONS, 0)) {
		open = q5_menu_08;
	} else if (h == grid_handle(OPTIONS, 8)) {
		if (Q5_U8(0x2000a4bc) == 2)
			Q5_U8(Q5_UI + 0x6d) = Q5_U8(Q5_U32(0x20001748));
		open = q5_menu_09;
	} else if (h == grid_handle(OPTIONS, 9)) {
		open = q5_menu_10;
	} else if (h == grid_handle(OPTIONS, 1)) {
		Q5_U8(TOGGLE) = Q5_U8(TOGGLE) != 1;
		toggle_image(1);
		return;
	} else {
		for (int i = 0; i < 5; ++i) {
			if (h == grid_handle(OPTIONS, i + 2)) {
				read_command(0x9ec + 204 * i, 0);
				break;
			}
		}
		return;
	}
	Q5_U8(Q5_MENU_FROM) = 27;
	q5_menu_close_27();
	open();
}

void q5_menu_31(void) {
	const uint8_t order[] = {1, 0, 2, 3, 4, 5, 6, 7};
	const unsigned images[] = {0x49ae8, 0x49ad8, 0x49af8, 0x49b04, 0x49b2c, 0x49b40, 0x49b58, 0x49b68};
	const uintptr_t labels[] = {0x2000ab38, 0x2000ab28, 0x2000ab2c, 0x2000ab30,
		0x2000ab3c, 0x2000abd4, 0x2000ab4c, BACK_TEXT};
	grid_begin(TOOLS, 31, 0x49514, 0);
	for (int i = 0; i < 4; ++i)
		grid_add(TOOLS, order[i], i, q5_widget_id());
	int skip = Q5_U8(Q5_UI + 0xc1) == 2;
	for (int i = 4 + skip; i < 8; ++i) {
		int cell = i - (i == 7 ? 0 : skip);
		grid_add(TOOLS, i, cell, 301 + cell);
	}
	for (int i = 0; i < 8; ++i) {
		int slot = order[i];
		if (slot == 4 && skip)
			continue;
		int automatic = slot == 4 && Q5_U8(Q5_UI + 0xc1) == 1;
		grid_image(TOOLS, slot, automatic ? 0x49b14 : images[slot], slot == 3 || automatic);
	}
	for (int i = 0; i < 8; ++i)
		if (i != 4 || !skip)
			menu_bitmap(grid_handle(TOOLS, order[i]));
	if (Q5_U8(Q5_LABELS)) {
		for (int i = 0; i < 8; ++i) {
			int slot = order[i];
			if (slot == 4 && skip)
				continue;
			int automatic = slot == 4 && Q5_U8(Q5_UI + 0xc1) == 1;
			grid_label(TOOLS, slot, automatic ? 0x2000ab40 : labels[slot]);
		}
	}
}

void q5_menu_31_event(Q5Message *message) {
	if (message->id == 15)
		return;
	if (message->id != 38) {
		q5_window_default(message);
		return;
	}
	if (message->data != 2)
		return;
	int h = message->source;
	void (*open)(void);
	if (h == grid_handle(TOOLS, 2))
		open = q5_menu_04;
	else if (h == grid_handle(TOOLS, 1))
		open = q5_menu_09;
	else if (h == grid_handle(TOOLS, 0))
		open = q5_menu_07;
	else if (h == grid_handle(TOOLS, 3)) {
		q5_menu_enqueue(0x3fd);
		return;
	} else if (h == grid_handle(TOOLS, 4)) {
		if (!Q5_U8(Q5_UI + 0xc1))
			Q5_U8(0x2000ce89) = 1;
		open = q5_level_screen;
	} else if (h == grid_handle(TOOLS, 5)) {
		uint32_t value = Q5_U32(Q5_U32(0x20001748) + 60);
		// Floating point equality treats the two signs of zero as equal.
		uint32_t old = Q5_U32(Q5_UI + 0x68);
		if (((old | value) << 1) && (old != value || (value << 1) > 0xff000000u))
			Q5_U32(Q5_UI + 0x68) = value;
		open = q5_menu_28;
	} else if (h == grid_handle(TOOLS, 6))
		open = q5_menu_24;
	else if (h == grid_handle(TOOLS, 7))
		open = q5_menu_back;
	else
		return;
	Q5_U8(Q5_MENU_FROM) = 31;
	q5_menu_close_31();
	open();
}
