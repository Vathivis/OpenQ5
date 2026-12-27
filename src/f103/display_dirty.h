#ifndef OPENQ5_DISPLAY_DIRTY_H
#define OPENQ5_DISPLAY_DIRTY_H

#include <stdint.h>

int q5_rect_intersect(int16_t *out, const int16_t *a, const int16_t *b);
void q5_rect_union(int16_t *out, const int16_t *a, const int16_t *b);
int q5_draw_set_clip(const int16_t *rect);
void q5_rect_shift(int16_t *rect, int x, int y);
void q5_rect_limit(int16_t *area, const int16_t *bounds);
void q5_window_invalidate_rect(int handle, const int16_t *rect);
void q5_window_invalidate(int handle);
void q5_window_transparent(int handle);
void q5_window_opaque(int handle);
void q5_widget_set_flags(int handle, unsigned flags);
void q5_widget_clear_flags(int handle, unsigned flags);

#endif
