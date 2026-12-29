#include "display_dialog.h"
#include "display_dialog_io.h"

enum {
	MAIN = Q5_DIALOG + 6, STATUS = Q5_DIALOG + 8, FILE_LABEL = Q5_DIALOG + 10,
	BAR = Q5_DIALOG + 16, STRINGS = 0x2000ad34, FILE_NAME = 0x20002268,
	WRAPPED = 0x2000c964, ENCODING = 0x2000cb30
};
#define RESOURCE_TEXT(offset) ((const uint8_t *)Q5_RESOURCE(offset))
#ifdef OPENQ5_INSPECTION_PANEL
#include "../independent/inspection_resources.h"
#include "inspection_panel.h"
#define EMPTY openq5_inspection_text(0x26114)
#else
#define EMPTY RESOURCE_TEXT(0x26114)
#endif

int q5_widget_id(void) {
	for (unsigned i = 0; i < 100; ++i) {
		uintptr_t slot = 0x2000ae38 + 8 * i;
		if (!Q5_U8(slot + 4))
			return Q5_I32(slot);
	}
	return 0;
}

void q5_text_encoding_file(void) {
	Q5_U32(ENCODING) = Q5_RESOURCE(0x4b094);
}

void q5_text_encoding_default(void) {
	Q5_U32(ENCODING) = Q5_RESOURCE(0x395b8);
}

static void caption(uintptr_t slot, int x, int y, int h, int align, const uint8_t *text) {
	int id = q5_widget_id();
	Q5_U16(slot) = q5_caption_create(x, y, 320, h, Q5_HANDLE(Q5_DIALOG_WINDOW), 2, align, id, text);
}

static void colors(uintptr_t slot) {
	q5_caption_background(Q5_HANDLE(slot), Q5_U32(Q5_UI + 4));
	q5_caption_foreground(Q5_HANDLE(slot), Q5_U32(Q5_UI + 8));
}

static void button(uintptr_t slot, int x) {
	int id = q5_widget_id();
	Q5_U16(slot) = q5_button_create(x, 90, 80, 40, Q5_HANDLE(Q5_DIALOG_WINDOW), 2, 0, id);
}

static void style(int handle) {
	if (handle) {
		q5_button_background(handle, 0, 0xff0000);
		q5_button_background(handle, 1, 0xff0000);
		q5_button_foreground(handle, 0, 0xffffff);
		q5_button_foreground(handle, 1, 0xffffff);
		q5_button_align(handle, 14);
	}
}

static void info(void) {
	unsigned state = Q5_U32(0x2000906c);
	if (state == 1) {
		q5_caption_text(Q5_HANDLE(MAIN), RESOURCE_TEXT(0x266f0));
	} else if (state == 2 || state == 3) {
		uint8_t buffer[200] = {0};
		button(Q5_CONFIRM, 120);
		const uint8_t *label = RESOURCE_TEXT(0x26704);
		if (state == 3) {
			unsigned count = Q5_U32(0x20009070), total = Q5_U32(0x20009074);
			q5_format(buffer, RESOURCE_TEXT(0x26714), total, count, count ? total / count / 1024 : 0);
			label = buffer;
		}
		q5_caption_text(Q5_HANDLE(MAIN), label);
		q5_set_label(Q5_HANDLE(Q5_CONFIRM), RESOURCE_TEXT(0x26110));
	}
}

static void file_label(void) {
	q5_text_encoding_file();
	q5_caption_font(Q5_HANDLE(FILE_LABEL), 0x08077bfc);
	const uint8_t *path = (const uint8_t *)FILE_NAME;
	unsigned length = 0;
	while (path[length])
		++length;
	if (length > 32) {
		unsigned split = 32;
#ifdef OPENQ5_INSPECTION_PANEL
		// The cold font fits 53 characters on a line. Keep the end of
		// each accepted path visible, including the file extension.
		if (length > 85)
			split = 50;
#endif
		uint8_t *wrap = (uint8_t *)WRAPPED;
		for (unsigned i = 0; i < 100; ++i)
			wrap[i] = 0;
		for (unsigned i = 0; i < split; ++i)
			wrap[i] = path[i];
		wrap[split] = '\n';
		for (unsigned i = split; i <= length; ++i)
			wrap[i + 1] = path[i];
		path = wrap;
	}
	q5_caption_text(Q5_HANDLE(FILE_LABEL), path + 3);
	q5_text_encoding_default();
}

static void controls(unsigned type) {
	switch (type) {
	case 7: case 11:
		button(Q5_CANCEL, 120);
		caption(STATUS, 135, 60, 20, 0, EMPTY);
		q5_caption_foreground(Q5_HANDLE(STATUS), Q5_U32(Q5_UI + 8));
		q5_caption_background(Q5_HANDLE(STATUS), Q5_U32(Q5_UI + 4));
		break;
	case 9: case 13:
		Q5_U16(BAR) = q5_progress_create(70, 60, 180, 20, Q5_HANDLE(Q5_DIALOG_WINDOW), 2, 0, 0);
		q5_progress_color(Q5_HANDLE(BAR), 0, 0xff00);
		q5_progress_value(Q5_HANDLE(BAR), Q5_I32(BAR + 4));
		q5_progress_text(Q5_HANDLE(BAR), EMPTY);
		break;
	case 10: case 14: case 19: case 20:
		button(Q5_CONFIRM, 120);
		break;
	default:
		button(Q5_CONFIRM, 70);
		button(Q5_CANCEL, 180);
		if (type == 1) {
			caption(MAIN, 0, 0, 30, 6, EMPTY);
			caption(FILE_LABEL, 0, 45, 40, 2, EMPTY);
			colors(FILE_LABEL);
			colors(MAIN);
		}
		break;
	}
}

static void labels(unsigned type) {
	// Addresses of localized RAM string slots. The test supplies their contents.
	static const uintptr_t prompt[] = {
		0x2000ad44, 0x2000ad40, 0x2000ad50, 0, 0, 0, 0x2000aab8,
		0x2000aa84, 0x2000aa8c, 0x2000aa94, 0x2000aa9c, 0x2000aa88,
		0x2000aa90, 0x2000aa98, 0x2000aaa0, 0x2000aac8, 0x2000aacc,
		0x2000aad0, 0x2000aae0, 0x2000aae4, 0x2000aae8
	};
	if (type >= sizeof(prompt) / sizeof(*prompt) || !prompt[type])
		return;
	q5_caption_text(Q5_HANDLE(MAIN), Q5_STRING(prompt[type]));
	if (type == 1)
		file_label();
	if (type == 9 || type == 13)
		return;
	unsigned offset = type == 2 ? 20 : 4;
	if (type != 7 && type != 11)
		q5_set_label(Q5_HANDLE(Q5_CONFIRM), Q5_STRING(STRINGS + offset));
	if (type != 10 && type != 14 && type != 19 && type != 20)
		q5_set_label(Q5_HANDLE(Q5_CANCEL), Q5_STRING(STRINGS + offset + 4));
}

void q5_dialog_screen(unsigned type) {
	menu_push(21);
	Q5_U8(Q5_DIALOG) = type;
#ifdef OPENQ5_INSPECTION_PANEL
	if (type == 1)
		openq5_panel_prompt();
#endif
	Q5_U16(Q5_CONFIRM) = 0;
	Q5_U16(Q5_CANCEL) = 0;
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_menu_clear();
	q5_draw_text_at(q5_menu_title(), 0, 0);
	type = Q5_U8(Q5_DIALOG);
	if (type == 3 || type == 4) {
		q5_draw_text_at(type == 3 ? RESOURCE_TEXT(0x266b0) : RESOURCE_TEXT(0x266d0), 40, type == 3 ? 120 : 100);
	} else {
		Q5_U16(Q5_DIALOG_WINDOW) = q5_window_create(0, 30, 320, 210, 2, Q5_CALLBACK(0x25960), 0);
		caption(MAIN, 0, 0, 90, 0, type == 5 ? RESOURCE_TEXT(0x266f0) : EMPTY);
		colors(MAIN);
		q5_caption_align(Q5_HANDLE(MAIN), 14);
		if (type == 5) {
			info();
		} else {
			controls(type);
			labels(type);
			q5_button_image(Q5_HANDLE(Q5_CONFIRM), 0, 1);
			q5_button_image(Q5_HANDLE(Q5_CANCEL), 0, 1);
		}
	}
	style(Q5_HANDLE(Q5_CONFIRM));
	style(Q5_HANDLE(Q5_CANCEL));
}
