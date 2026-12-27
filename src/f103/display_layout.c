#include "display_layout.h"
#include "display_menu.h"
#include "display_lifecycle.h"
#include "display_draw.h"
#include "display_visible.h"
#include "display_dirty.h"
#include "display_widgets.h"
#include "runtime.h"

int q5_window_is_transparent(int handle) {
	Q5Window *w = q5_gui_object(handle);
	return w && (w->flags & 1);
}

void q5_client_bounds(const Q5Window *w, int16_t *rect) {
	rect[1] = rect[0] = 0;
	rect[2] = w->bounds[2] - w->bounds[0];
	rect[3] = w->bounds[3] - w->bounds[1];
}

void q5_window_client_rect(int16_t *rect) {
	int h = Q5_HANDLE(Q5_GUI + 42);
	if (!h)
		h = Q5_HANDLE(Q5_DRAW + 60);
	if (h && rect)
		q5_client_bounds(q5_gui_object(h), rect);
}

void q5_gui_client_rect(int16_t *rect) {
	if (rect)
		q5_window_client_rect(rect);
}

void q5_rect_inset(int16_t *dest, const int16_t *src, int size) {
	dest[0] = src[0] + (unsigned)size;
	dest[2] = src[2] - (unsigned)size;
	dest[1] = src[1] + (unsigned)size;
	dest[3] = src[3] - (unsigned)size;
}

const int16_t *q5_gui_clip(const int16_t *rect) {
	const int16_t *previous = (const int16_t *)Q5_U32(Q5_DRAW + 56);
	Q5_U32(Q5_DRAW + 56) = (uintptr_t)rect;
	q5_visible_clip();
	return previous;
}

int q5_text_line_end(const uint8_t **text) {
	if (!**text)
		return 1;
	if (**text == '\n')
		++*text;
	return 0;
}

static int count_lines(const uint8_t *p) {
	int lines = 1, remaining = 0x7fff;
	do {
		int length = q5_line_length(p, remaining);
		remaining -= length;
		p += q5_text_bytes(p, length);
		if (q5_text_line_end(&p))
			break;
		++lines;
	} while (remaining);
	return lines;
}

static int line_y(const uint8_t *text, const int16_t *box, unsigned align, int height) {
	if (!(align & 12))
		return box[1];
	int block = height * count_lines(text);
	switch (align & 12) {
	case 4: return box[3] - block - 4;
	case 8: return box[3] - block + 1;
	default: return box[1] + (box[3] - box[1] + 1 - block) / 2;
	}
}

void q5_text_rect(const uint8_t *text, const int16_t *rect, unsigned align) {
	if (!text)
		return;
	const int16_t *old = 0;
	int16_t clip[4], box[4];
	if (rect) {
		old = q5_gui_clip(rect);
		if (old) {
			q5_rect_intersect(clip, rect, old);
			q5_gui_clip(clip);
		}
	}
	int height = q5_gui_text_height();
	if (rect)
		q5_copy_bytes(box, rect, 8);
	else
		q5_gui_client_rect(box);
	int y = line_y(text, box, align, height);
	int x = 0, remaining = 0x7fff;
	do {
		int count = q5_line_length(text, remaining);
		remaining -= count;
		int width = q5_line_width(text, count);
		switch (align & 3) {
		case 0: x = box[0]; break;
		case 1: x = box[2] - width + 1; break;
		case 2: x = box[0] + (box[2] - box[0] - width) / 2; break;
		}
		q5_text_position(x, y);
		int16_t line[4] = {x, y, x + width - 1, y + height - 1};
		q5_draw_line_text(text, count, line);
		text += q5_text_bytes(text, count);
		y += q5_text_spacing();
	} while (!q5_text_line_end(&text) && remaining);
	q5_gui_clip(old);
}
