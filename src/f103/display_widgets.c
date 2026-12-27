#include "display_widgets.h"
#include "display_widgets_io.h"
#include "display_menu.h"
#include "display_dirty.h"
#include "display_storage.h"
#include "display_titles.h"
#include "runtime.h"

static uintptr_t object(int handle) {
	return (uintptr_t)q5_gui_object(handle);
}

int q5_button_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id) {
	(void)extra;
	int h = q5_window_new(x, y, width, height, (int16_t)parent, (uint16_t)flags, Q5_CALLBACK(0x49eda), 56);
	if (h) {
		uintptr_t button = object(h);
		q5_widget_init(button, id, 16);
		q5_copy_bytes((void *)(button + 40), (const void *)0x200027c8, 32);
	}
	return h;
}

static void set_word(int handle, unsigned field, uint32_t value) {
	if (handle) {
		Q5_U32(object(handle) + field) = value;
		q5_window_invalidate(handle);
	}
}

static void set_half(int handle, unsigned field, int value) {
	if (handle) {
		Q5_U16(object(handle) + field) = value;
		q5_window_invalidate(handle);
	}
}

static void set_text(int handle, unsigned field, const uint8_t *text) {
	if (handle && q5_copy_label((int16_t *)(object(handle) + field), text))
		q5_window_invalidate(handle);
}

void q5_set_label(int handle, const uint8_t *text) {
	set_text(handle, 72, text);
}

void q5_button_font(int handle, uintptr_t font) {
	set_word(handle, 64, font);
}

void q5_button_background(int handle, unsigned state, uint32_t color) {
	if (state < 3)
		set_word(handle, 40 + 4 * state, color);
}

void q5_button_foreground(int handle, unsigned state, uint32_t color) {
	if (state < 3)
		set_word(handle, 52 + 4 * state, color);
}

void q5_button_image(int handle, uintptr_t image, int option) {
	if (handle) {
		uintptr_t button = object(handle);
		Q5_U32(button + 80) = image;
		Q5_U8(button + 84) = option;
		q5_window_invalidate(handle);
	}
}

void q5_button_set_bitmap(int handle, unsigned state, int image) {
	if (handle && state < 4) {
		int16_t *slot = (int16_t *)(object(handle) + 74 + 2 * state);
		q5_gui_release(slot);
		*slot = image;
		q5_window_invalidate(handle);
	}
}

void q5_button_bitmap(int handle, unsigned state, uintptr_t bitmap, int x, int y) {
	// Stock allocates the image record before testing either handle or state.
	q5_button_set_bitmap(handle, state, q5_gui_bitmap(bitmap, x, y));
}

void q5_button_align(int handle, int align) {
	set_half(handle, 68, align);
}

int q5_caption_create(int x, int y, int width, int height, int parent, unsigned flags, int align,
		int id, const uint8_t *text) {
	int h = q5_window_new(x, y, width, height, (int16_t)parent, (uint16_t)(flags | 1), Q5_CALLBACK(0x4a7dc), 28);
	if (h) {
		uintptr_t caption = object(h);
		q5_widget_init(caption, id, 0);
		int label = 0;
		if (text) {
			int count = q5_gui_text_length(text) + 1;
			label = q5_gui_calloc((int16_t)count);
			if (label)
				q5_copy_bytes(q5_gui_object(label), text, count);
		}
		Q5_U16(caption + 40) = label;
		Q5_U16(caption + 48) = align;
		Q5_U32(caption + 44) = Q5_U32(0x20002898);
		Q5_U32(caption + 56) = 0x0fffffff;
		Q5_U32(caption + 52) = Q5_U32(0x2000289c);
	}
	return h;
}

void q5_caption_background(int handle, uint32_t color) {
	if (!handle)
		return;
	Q5_U32(object(handle) + 56) = color;
	if (color < 0x1000000)
		q5_window_opaque(handle);
	else
		q5_window_transparent(handle);
	q5_window_invalidate(handle);
}

void q5_caption_foreground(int handle, uint32_t color) {
	set_word(handle, 52, color);
}

void q5_caption_align(int handle, int align) {
	set_half(handle, 48, align);
}

void q5_caption_text(int handle, const uint8_t *text) {
	set_text(handle, 40, text);
}

void q5_caption_font(int handle, uintptr_t font) {
	set_word(handle, 44, font);
}

void q5_widget_effect(int handle, uintptr_t effect) {
	Q5Message message = {.id = 0x300, .data = effect};
	q5_window_send(handle, &message);
}

int q5_progress_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id) {
	(void)extra;
	int h = q5_window_new(x, y, width, height, (int16_t)parent, (uint16_t)flags, Q5_CALLBACK(0x4a974), 48);
	if (h) {
		uintptr_t bar = object(h);
		q5_widget_init(bar, id, 0);
		q5_widget_effect(h, Q5_RESOURCE(0x72f48));
		Q5_U32(bar + 44) = Q5_RESOURCE(0x705d0);
		Q5_U32(bar + 48) = 0x555555;
		Q5_U32(bar + 52) = 0xaaaaaa;
		Q5_U32(bar + 56) = 0xffffff;
		Q5_U32(bar + 60) = 0;
		Q5_U16(bar + 70) = 2;
		Q5_I32(bar + 76) = 100;
		Q5_I32(bar + 72) = 0;
	}
	return h;
}

void q5_progress_font(int handle, uintptr_t font) {
	set_word(handle, 44, font);
}

void q5_progress_color(int handle, unsigned state, uint32_t color) {
	if (state < 2)
		set_word(handle, 48 + 4 * state, color);
}

void q5_progress_text_color(int handle, unsigned state, uint32_t color) {
	if (state < 2)
		set_word(handle, 56 + 4 * state, color);
}
