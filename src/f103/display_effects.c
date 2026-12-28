#include "display_effects.h"
#include "display_draw.h"
#include "display_layout.h"
#include "display_paint.h"
#include "display_print_page.h"
#include "display_targets.h"

void q5_bevel_out_rect(const int16_t *rect) {
	int left = rect[0], top = rect[1], right = rect[2], bottom = rect[3];
	q5_draw_foreground(0);
	q5_gui_frame(left, top, right, bottom);
	q5_draw_foreground(0xffffff);
	q5_gui_hline(top + 1, left + 1, right - 2);
	q5_gui_vline(left + 1, top + 1, bottom - 2);
	q5_draw_foreground(0x555555);
	q5_gui_hline(bottom - 1, left + 1, right - 1);
	q5_gui_vline(right - 1, top + 1, bottom - 2);
}

void q5_bevel_in_rect(const int16_t *rect) {
	int left = rect[0], top = rect[1], right = rect[2], bottom = rect[3];
	q5_draw_foreground(0);
	q5_draw_foreground(0x808080);
	q5_gui_hline(top, left, right);
	q5_gui_vline(left, top + 1, bottom);
	q5_draw_foreground(0);
	q5_gui_hline(top + 1, left + 1, right - 1);
	q5_gui_vline(left + 1, top + 2, bottom - 1);
	q5_draw_foreground(0xffffff);
	q5_gui_hline(bottom, left + 1, right);
	q5_gui_vline(right, top + 1, bottom);
	q5_draw_foreground(0xc0c0c0);
	q5_gui_hline(bottom - 1, left + 2, right - 1);
	q5_gui_vline(right - 1, top + 2, bottom - 1);
}

void q5_bevel_out(void) {
	int16_t rect[4];
	q5_window_client_rect(rect);
	q5_bevel_out_rect(rect);
}

void q5_bevel_in(void) {
	int16_t rect[4];
	q5_window_client_rect(rect);
	q5_bevel_in_rect(rect);
}

void q5_bevel_bounds(int16_t *rect) {
	q5_window_client_rect(rect);
	q5_rect_inset(rect, rect, 2);
}

// The one-pixel style restores the complete drawing context.
static void border(const int16_t *rect) {
	uint32_t saved[18];
	q5_draw_save(saved);
	q5_draw_foreground(0);
	q5_gui_frame(rect[0], rect[1], rect[2], rect[3]);
	q5_draw_restore(saved);
}

void q5_border_out_rect(const int16_t *rect) {
	border(rect);
}

void q5_border_in_rect(const int16_t *rect) {
	border(rect);
}

void q5_border_out(void) {
	int16_t rect[4];
	q5_window_client_rect(rect);
	border(rect);
}

void q5_border_in(void) {
	int16_t rect[4];
	q5_window_client_rect(rect);
	border(rect);
}

void q5_border_bounds(int16_t *rect) {
	q5_window_client_rect(rect);
	q5_rect_inset(rect, rect, 1);
}

// The four distinct paint callbacks for the zero-width style return immediately.
void q5_plain_out(void) {}
void q5_plain_in(void) {}
void q5_plain_out_rect(const int16_t *rect) { (void)rect; }
void q5_plain_in_rect(const int16_t *rect) { (void)rect; }

void q5_plain_bounds(int16_t *rect) {
	q5_window_client_rect(rect);
}
