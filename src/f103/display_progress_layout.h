#ifndef OPENQ5_DISPLAY_PROGRESS_LAYOUT_H
#define OPENQ5_DISPLAY_PROGRESS_LAYOUT_H

#include "display_effect_table.h"
#include "display_widgets.h"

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

static inline int clamp(Progress *bar, int value) {
	if (value < bar->min)
		value = bar->min;
	return value > bar->max ? bar->max : value;
}

static inline int scale(Progress *bar, int value, unsigned factor) {
	int span = (unsigned)bar->max - bar->min;
	int product = ((unsigned)value - bar->min) * factor;
	if (!span)
		return 0;
	if (span == -1)
		return 0u - product;
	return product / span;
}

static inline int border(Progress *bar) {
	return display_effect(bar->effect)->width;
}

static inline int edge(Progress *bar, int value) {
	int width = bar->window.bounds[2] - bar->window.bounds[0] + 1;
	int inset = border(bar);
	return inset + scale(bar, clamp(bar, value), width - 2 * inset);
}

static inline const uint8_t *progress_label(Progress *bar, uint8_t *number) {
	if (bar->label)
		return q5_gui_object(bar->label);
	uint8_t *p = number;
	q5_gui_integer(scale(bar, bar->value, 100), &p);
	*p++ = '%';
	*p = 0;
	return number;
}

static inline void progress_position(Progress *bar, const uint8_t *text, int16_t *area) {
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

static inline void label_area(Progress *bar, int16_t *area) {
	uint8_t number[12];
	progress_position(bar, progress_label(bar, number), area);
}

#endif
