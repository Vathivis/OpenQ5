#include "display_widgets.h"
#include "display_dirty.h"
#include "display_draw.h"
#include "display_menu.h"
#include "display_choices.h"
#include "display_storage.h"

static const unsigned power[] = {1, 10, 100, 1000, 10000, 100000, 1000000, 10000000, 100000000, 1000000000};

static unsigned magnitude(int value) {
	return value < 0 ? 0u - (unsigned)value : (unsigned)value;
}

unsigned q5_gui_digits(int value) {
	unsigned digits = 1;
	while (digits < 9 && magnitude(value) >= power[digits])
		++digits;
	return digits + (value < 0);
}

void q5_gui_decimal(int value, unsigned width, unsigned fraction, uint8_t **out) {
	unsigned number = magnitude(value);
	if (value < 0) {
		*(*out)++ = '-';
		--width;
	}
	if (fraction)
		--width;
	width = (uint8_t)width;
	if (width > 9)
		width = 9;
	if (number >= power[width])
		number = power[width] - 1;
	while (width) {
		if (width == fraction)
			*(*out)++ = Q5_U8(0x2000cb5c);
		unsigned divisor = power[--width];
		*(*out)++ = '0' + number / divisor;
		number %= divisor;
	}
	**out = 0;
}

void q5_gui_integer(int value, uint8_t **out) {
	q5_gui_decimal(value, q5_gui_digits(value), 0, out);
}

int q5_gui_text_width(const uint8_t *text) {
	return q5_line_width(text, q5_gui_text_length(text));
}

int q5_font_height(void) {
	uintptr_t font = Q5_U32(Q5_DRAW + 24);
	return Q5_U8(font + 20) * (int8_t)Q5_U8(font + 23);
}

int q5_gui_text_height(void) {
	return q5_font_height();
}

typedef struct {
	Q5Window window;
	uintptr_t effect;
	int16_t id;
	uint16_t flags;
	int value;
	uintptr_t font;
	uint32_t color[2], text_color[2];
	int16_t label, dx, dy, align;
	int min, max;
} Progress;

_Static_assert(__builtin_offsetof(Progress, value) == 40, "Progress value");
_Static_assert(__builtin_offsetof(Progress, min) == 72, "Progress range");

static int clamp(Progress *bar, int value) {
	if (value < bar->min)
		value = bar->min;
	return value > bar->max ? bar->max : value;
}

static int scale(Progress *bar, int value, unsigned factor) {
	int span = (unsigned)bar->max - bar->min;
	int product = ((unsigned)value - bar->min) * factor;
	if (!span)
		return 0;
	if (span == -1)
		return 0u - product;
	return product / span;
}

static int border(Progress *bar) {
	return Q5_I32(bar->effect + 20);
}

static int edge(Progress *bar, int value) {
	int width = bar->window.bounds[2] - bar->window.bounds[0] + 1;
	int inset = border(bar);
	return inset + scale(bar, clamp(bar, value), width - 2 * inset);
}

static void label_area(Progress *bar, int16_t *area) {
	uint8_t number[12], *p = number;
	const uint8_t *text = q5_gui_object(bar->label);
	if (!text) {
		q5_gui_integer(scale(bar, bar->value, 100), &p);
		*p++ = '%';
		*p = 0;
		text = number;
	}
	int width = bar->window.bounds[2] - bar->window.bounds[0] + 1;
	int height = bar->window.bounds[3] - bar->window.bounds[1] + 1;
	int w = q5_gui_text_width(text), h = q5_gui_text_height();
	int x = border(bar);
	switch (bar->align & 3) {
	case 1: x = width - w - 1 - x; break;
	case 2: x = (width - w) / 2; break;
	}
	area[0] = x + bar->dx;
	area[1] = (height - h) / 2 + bar->dy;
	area[2] = area[0] + w - 1;
	area[3] = area[1] + h - 1;
}

void q5_progress_value(int handle, int value) {
	if (!handle)
		return;
	Progress *bar = q5_gui_object(handle);
	value = clamp(bar, value);
	int old = bar->value;
	if (old == value)
		return;
	int16_t changed[4] = {edge(bar, value < old ? value : old), 0,
		edge(bar, value > old ? value : old), 4095};
	if (bar->label) {
		bar->value = value;
	} else {
		uintptr_t saved = q5_font_select(bar->font);
		int16_t label[4];
		label_area(bar, label);
		q5_rect_union(changed, changed, label);
		bar->value = value;
		label_area(bar, label);
		q5_rect_union(changed, changed, label);
		q5_font_select(saved);
	}
	q5_window_invalidate_rect(handle, changed);
}

void q5_progress_text(int handle, const uint8_t *text) {
	if (!handle)
		return;
	Progress *bar = q5_gui_object(handle);
	uintptr_t saved = q5_font_select(bar->font);
	int16_t old[4], changed[4];
	label_area(bar, old);
	if (q5_copy_label(&bar->label, text)) {
		label_area(bar, changed);
		q5_rect_union(old, old, changed);
		q5_window_invalidate_rect(handle, old);
	}
	q5_font_select(saved);
}
