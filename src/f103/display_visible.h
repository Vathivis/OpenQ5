#ifndef OPENQ5_DISPLAY_VISIBLE_H
#define OPENQ5_DISPLAY_VISIBLE_H

#include <stdint.h>

int q5_visible_clip(void);
void q5_window_offset(const int16_t *bounds, int16_t *area);
void q5_visible_limit_bottom(int handle, int16_t *area, const int16_t *parent);
int q5_visible_skip_left(int handle, int16_t *area, const int16_t *parent);
void q5_visible_limit_right(int handle, int16_t *area, const int16_t *parent);
int q5_visible_region(void);
int q5_visible_next(void);
int q5_visible_first(const int16_t *bounds);

#endif
