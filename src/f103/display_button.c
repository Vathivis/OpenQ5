#include "display_button.h"
#include "display_assets.h"
#include "display_bitmap_record.h"
#include "display_choices.h"
#include "display_dirty.h"
#include "display_draw.h"
#include "display_effect_table.h"
#include "display_layout.h"
#include "display_lifecycle.h"
#include "display_navigation.h"
#include "display_paint.h"
#include "display_print_page.h"
#include "display_storage.h"
#include "display_widget_message.h"

enum { PRESSED = 0x100, VISIBLE = 2, EDGES = Q5_UI + 0x92, WAITING_KEY = 0x2000cdb8 };

void q5_key_store(int key) {
	if (!Q5_I32(WAITING_KEY))
		Q5_I32(WAITING_KEY) = key;
}

void q5_button_paint(uintptr_t object, int handle) {
	int pressed = (Q5_U16(object + 38) & PRESSED) != 0;
	int state = q5_window_enabled(handle) ? pressed : 2;
	q5_font_select(Q5_U32(object + 64));
	int label = Q5_HANDLE(object + 72);
	const uint8_t *text = label ? q5_gui_object(label) : 0;
	int16_t client[4], inner[4];
	q5_gui_client_rect(client);
	int inset = 0;
	if (Q5_U8(EDGES) == 1) {
		if (pressed) {
			q5_draw_foreground(0);
			q5_gui_frame(client[1], client[0], client[2], client[3]);
			inset = 1;
		} else {
			widget_effect(object)->out();
			inset = widget_effect(object)->width;
		}
	}
	q5_rect_inset(inner, client, inset);
	q5_draw_background(Q5_U32(object + 40 + state * 4));
	q5_draw_foreground(Q5_U32(object + 52 + state * 4));
	q5_gui_clip(inner);
	if (Q5_U8(object + 84))
		q5_display_clear();

	// Both pressed and disabled images fall back to the normal slot.
	if (!Q5_HANDLE(object + (state == 2 ? 78 : 76)))
		state = 0;
	const uint8_t *image = Q5_STRING(object + 80);
	if (image)
		q5_load_image(image, (void *)0x200028b8);
	q5_bitmap_paint(Q5_HANDLE(object + 74 + state * 2), 0, 0);
	int16_t caption[4];
	q5_rect_inset(caption, inner, 0);
	if (Q5_U8(EDGES) == 1 && pressed)
		q5_rect_shift(caption, 1, 1);
	q5_text_mode(2);
	q5_text_rect(text, caption, (int16_t)Q5_U16(object + 68));
	q5_gui_clip(0);
}

static void pointer(int handle, uintptr_t object, uintptr_t point) {
	if (!point) {
		q5_widget_clear_flags(handle, PRESSED);
		if (Q5_U16(object + 28) & VISIBLE)
			q5_window_notify(handle, 3);
		return;
	}
	int was_down = (Q5_U16(object + 38) & PRESSED) != 0;
	if (Q5_U8(point + 8)) {
		if (!was_down) {
			q5_widget_set_flags(handle, PRESSED);
			if (Q5_U16(object + 28) & VISIBLE)
				q5_window_notify(handle, 1);
		}
	} else if (was_down) {
		q5_widget_clear_flags(handle, PRESSED);
		if (Q5_U16(object + 28) & VISIBLE)
			q5_window_notify(handle, 2);
		q5_key_store((int16_t)Q5_U16(object + 36));
	}
}

void q5_button_event(Q5Message *message) {
	int handle = message->target;
	uintptr_t object = (uintptr_t)q5_gui_object(handle);
	if (!q5_widget_message(handle, message))
		return;
	switch (message->id) {
	case 12:
		pointer(handle, object, message->data);
		return;
	case 15:
		q5_button_paint(object, handle);
		return;
	case 11:
		// Stock frees the caption and the first two image slots.
		q5_gui_release((int16_t *)(object + 72));
		q5_gui_release((int16_t *)(object + 74));
		q5_gui_release((int16_t *)(object + 76));
		break;
	}
	q5_window_default(message);
}

void q5_caption_event(Q5Message *message) {
	int handle = message->target;
	uintptr_t object = (uintptr_t)q5_gui_object(handle);
	if (!q5_widget_message(handle, message))
		return;
	if (message->id == 15) {
		q5_draw_foreground(Q5_U32(object + 52));
		q5_font_select(Q5_U32(object + 44));
		if (!q5_window_is_transparent(handle)) {
			q5_draw_background(Q5_U32(object + 56));
			q5_display_clear();
		}
		int label = Q5_HANDLE(object + 40);
		if (label) {
			const uint8_t *text = q5_gui_object(label);
			int16_t rect[4];
			q5_text_mode(2);
			q5_window_client_rect(rect);
			q5_text_rect(text, rect, (int16_t)Q5_U16(object + 48));
		}
		return;
	}
	if (message->id == 11)
		q5_gui_release((int16_t *)(object + 40));
	q5_window_default(message);
}
