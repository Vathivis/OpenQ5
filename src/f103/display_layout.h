#ifndef OPENQ5_DISPLAY_LAYOUT_H
#define OPENQ5_DISPLAY_LAYOUT_H

#include "display_windows.h"

void q5_client_bounds(const Q5Window *window, int16_t *rect);
void q5_gui_client_rect(int16_t *rect);
void q5_rect_inset(int16_t *dest, const int16_t *src, int size);
const int16_t *q5_gui_clip(const int16_t *rect);
void q5_text_rect(const uint8_t *text, const int16_t *rect, unsigned align);
int q5_window_is_transparent(int handle);
void q5_window_client_rect(int16_t *rect);
int q5_text_line_end(const uint8_t **text);

#endif
