#include "display_progress_event.h"
#include "display_choices.h"
#include "display_draw.h"
#include "display_layout.h"
#include "display_lifecycle.h"
#include "display_navigation.h"
#include "display_paint.h"
#include "display_progress_layout.h"
#include "display_storage.h"
#include "display_widget_message.h"

static void paint_bar(Progress *bar) {
	int16_t client[4], inner[4];
	q5_window_client_rect(client);
	q5_rect_inset(inner, client, border(bar));
	int split = edge(bar, bar->value);

	uint8_t number[12];
	const uint8_t *text = progress_label(bar, number);
	q5_font_select(bar->font);
	int16_t label[4];
	progress_position(bar, text, label);

	// Each half draws the same label at the same origin with different colors.
	int mode = q5_text_mode(2);
	int16_t clip[4] = {inner[0], inner[1], split - 1, inner[3]};
	for (int side = 0; side < 2; ++side) {
		if (side) {
			clip[0] = split;
			clip[2] = inner[2];
		}
		q5_gui_clip(clip);
		q5_draw_background(bar->color[side]);
		q5_draw_foreground(bar->text_color[side]);
		q5_display_clear();
		q5_text_position(label[0], label[1]);
		q5_draw_text(text);
	}
	q5_gui_clip(0);
	q5_text_mode(mode);
	q5_widget_border((uintptr_t)bar, client);
}

void q5_progress_event(Q5Message *message) {
	int handle = message->target;
	if (!q5_widget_message(handle, message))
		return;
	if (message->id == 15) {
		paint_bar(q5_gui_object(handle));
		return;
	}
	if (message->id == 11) {
		Progress *bar = q5_gui_object(handle);
		q5_gui_release(&bar->label);
	}
	q5_window_default(message);
}
