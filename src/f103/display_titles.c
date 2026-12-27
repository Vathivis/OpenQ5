#include "display_titles.h"
#include "display_menu.h"
#include "display_choices.h"
#include "runtime.h"

enum {
	SEGMENT = Q5_MENU_STACK + 0x38, TITLE = Q5_MENU_STACK + 0x58, FILE_NAME = 0x20002268,
	BUTTON_STYLE = 0x200027c8, DEFAULT_EFFECT = 0x200028ac
};

static int length(const uint8_t *s) {
	int n = 0;
	while (s[n])
		++n;
	return n;
}

// The caller supplies a cleared buffer with room for a line break and terminator.
void q5_display_file_name(const uint8_t *path, int width, int split, uint8_t *out) {
	if (!path || width < 4 || !out)
		return;
	const uint8_t *base = path, *dot = 0;
	for (; *path; ++path) {
		if (*path == '/') {
			base = path + 1;
			dot = 0;
		} else if (*path == '.') {
			dot = path;
		}
	}
	int n = (dot ? dot : path) - base;
	if (!dot) {
		q5_copy_bytes(out, base, n > width ? width : n + 1);
	} else {
		int shorten = n > width - 2;
		q5_copy_bytes(out, base, shorten ? width - 4 : n + 1);
		int end = length(out);
		if (shorten) {
			out[end++] = '~';
			out[end++] = '.';
		}
		out[end++] = 'g';
		out[end] = 0;
	}
	n = length(out);
	if (split >= 0 && split < n) {
		for (int i = n; i >= split; --i)
			out[i + 1] = out[i];
		out[split] = '\n';
	}
}

static int printing(int current) {
	return current == 3 || current == 5 || current == 6;
}

static uintptr_t label_slot(unsigned page) {
	int depth = (int8_t)Q5_U8(Q5_MENU_DEPTH);
	int current = Q5_U8(Q5_MENU_STACK + depth);
	switch (page) {
	case 1: return 0x2000ab24;
	case 2: return 0x2000ad54;
	case 3: return printing(current) ? 0x2000aabc : 0x2000ae00;
	case 4: return 0x2000aaec;
	case 5: return printing(current) ? 0x2000aac4 : 0x2000ade4;
	case 6: return printing(current) ? 0x2000aac0 : 0x2000ad70;
	case 7: return 0x2000ab8c;
	case 8: return 0x2000ad14;
	case 9: {
		int previous = Q5_U8(Q5_MENU_STACK + depth - 1);
		return previous == 5 || previous == 6 ? 0x2000ab58 : 0x2000ab5c;
	}
	case 10: return 0x2000abf0;
	case 12: return 0x2000abc4;
	case 13: return 0x2000adac;
	case 16: return 0x2000ac74;
	case 17: return 0x2000adc8;
	case 21: return 0x2000aab0;
	case 22: return 0x2000ac48;
	case 23: return 0x2000aca0;
	case 24: case 27: return 0x2000ae30;
	case 28: return 0x2000aa4c;
	case 29: return 0x2000ac1c;
	case 31: return 0x2000ab48;
	case 32: return 0x2000ae20;
	case 33: return 0x2000acf0;
	case 34: return 0x2000ad8c;
	default: return 0;
	}
}

const uint8_t *q5_menu_segment(int position) {
	uint8_t *segment = (uint8_t *)SEGMENT;
	q5_clear_bytes(segment, 30);
	uintptr_t slot = label_slot(Q5_U8(Q5_MENU_STACK + position));
	if (slot) {
		const uint8_t *label = Q5_STRING(slot);
		q5_copy_bytes(segment, label, length(label) + 1);
	}
	return segment;
}

static void append(const uint8_t *text) {
	uint8_t *title = (uint8_t *)TITLE;
	int n = length(title), count = length(text);
	if (n + count < 100)
		q5_copy_bytes(title + n, text, count + 1);
}

const uint8_t *q5_menu_title(void) {
	uint8_t filename[20];
	q5_clear_bytes(filename, sizeof(filename));
	q5_display_file_name((const uint8_t *)FILE_NAME, 16, 16, filename);
	uint8_t *title = (uint8_t *)TITLE;
	q5_clear_bytes(title, 100);
	int depth = (int8_t)Q5_U8(Q5_MENU_DEPTH);
	for (int i = 0; i <= depth; ++i) {
		const uint8_t *part = q5_menu_segment(i);
		if (*part) {
			append(part);
			if (i < depth)
				append((const uint8_t *)">");
		}
	}
	if (printing(Q5_U8(Q5_MENU_STACK + depth))) {
		append((const uint8_t *)":");
		append(filename);
	}
	if (length(title) >= 29) {
		q5_clear_bytes(title, 100);
		const uint8_t *first = q5_menu_segment(0);
		if (*first) {
			append(first);
			append((const uint8_t *)">...>");
			const uint8_t *last = q5_menu_segment(depth);
			if (*last)
				append(last);
		}
	}
	return title;
}

void q5_button_default_font(uintptr_t font) {
	Q5_U32(BUTTON_STYLE + 24) = font;
}

void q5_button_default_foreground(uint32_t color, unsigned state) {
	if (state < 3)
		Q5_U32(BUTTON_STYLE + 12 + 4 * state) = color;
}

void q5_button_default_background(uint32_t color, unsigned state) {
	if (state < 3)
		Q5_U32(BUTTON_STYLE + 4 * state) = color;
}

uintptr_t q5_widget_default_effect(uintptr_t effect) {
	uintptr_t previous = Q5_U32(DEFAULT_EFFECT);
	Q5_U32(DEFAULT_EFFECT) = effect;
	return previous;
}

void q5_widget_init(uintptr_t object, int id, unsigned flags) {
	Q5_U32(object + 32) = Q5_U32(DEFAULT_EFFECT);
	Q5_U16(object + 38) = flags;
	Q5_U16(object + 36) = id;
}

void q5_menu_defaults(void) {
	const uintptr_t font = Q5_RESOURCE(0x691b4);
	q5_font_select(font);
	q5_button_default_font(font);
	q5_caption_default_font(font);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_ui_set_code(6);
	for (int i = 0; i < 2; ++i)
		q5_button_default_background(Q5_U32(Q5_UI + 4), i);
	for (int i = 0; i < 2; ++i)
		q5_button_default_foreground(Q5_U32(Q5_UI + 8), i);
	if (Q5_U8(Q5_UI + 0x92) != 1)
		q5_widget_default_effect(Q5_RESOURCE(0x72ba4));
	q5_clear_bytes((void *)0x2000cc90, 40);
	Q5_U16(0x2000ccb8) = 0;
}
